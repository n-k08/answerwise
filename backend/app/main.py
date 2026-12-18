import hashlib
import logging
import secrets
import time
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated
from fastapi import FastAPI, Depends, HTTPException, Request, Response, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from .config import settings
from .store import store, now
from .schemas import Registration, Credentials, ExamInput, Correction, Approval, AnswerKeyInput, ImportPaperInput, ImportAnswerKeyInput, Question, Verification
from .security import current_user, hash_password, verify_password, public_user, token_hash, throttle
from .documents import save_upload
from .models import models, ModelUnavailable
from .pipeline import EvaluationPipeline
from .reports import make_report

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger('answerwise')
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='evaluation')


@asynccontextmanager
async def lifespan(app):
    # Single-worker MVP: an interrupted job is recoverable by an explicit retry.
    for sheet in store.list('sheets'):
        if sheet['status'] in {'processing', 'queued'}:
            store.save('sheets', {**sheet, 'status': 'failed', 'error': 'Processing was interrupted. Retry the evaluation.'})
    yield
    executor.shutdown(wait=True)


app = FastAPI(title='Answerwise API', version='0.1.0', lifespan=lifespan)
configured_origins = {settings.frontend_origin.rstrip('/')}
if settings.frontend_origin.rstrip('/') in {'http://localhost:5173', 'http://127.0.0.1:5173'}:
    configured_origins.update({'http://localhost:5173', 'http://127.0.0.1:5173'})
app.add_middleware(CORSMiddleware, allow_origins=sorted(configured_origins), allow_credentials=True, allow_methods=['GET', 'POST', 'PUT', 'DELETE'], allow_headers=['Content-Type'])
User = Annotated[dict, Depends(current_user)]


@app.middleware('http')
async def security_headers(request: Request, call_next):
    if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
        origin = request.headers.get('origin')
        allowed = configured_origins | {str(request.base_url).rstrip('/')}
        if origin and origin.rstrip('/') not in allowed:
            return Response('Origin not allowed', status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['Referrer-Policy'] = 'same-origin'
    response.headers['Cache-Control'] = 'no-store'
    return response


def owned(collection, id, user):
    doc = store.get(collection, id)
    if not doc or doc.get('owner_id') != user['id']:
        raise HTTPException(404, 'Record not found')
    return doc


def sheet_public(sheet, detail=True):
    hidden = {'path', 'pages'}
    if not detail:
        hidden |= {'lines', 'evaluations', 'answers', 'corrected_answers', 'history'}
    return {**{k: v for k, v in sheet.items() if k not in hidden}, 'page_count': len(sheet.get('pages', []))}


def new_session(user, response):
    token = secrets.token_urlsafe(32)
    for session in store.list('sessions', user_id=user['id']):
        if session['expires'] < time.time():
            store.delete('sessions', session['id'])
    store.save('sessions', {'token_hash': token_hash(token), 'user_id': user['id'], 'expires': time.time() + 86400})
    response.set_cookie('session', token, httponly=True, secure=settings.cookie_secure, samesite='strict', max_age=86400, path='/')
    return public_user(user)


@app.get('/api/health')
def health():
    return {'status': 'ok', 'database': settings.database_backend}


@app.post('/api/auth/register', status_code=201)
def register(body: Registration, request: Request, response: Response):
    throttle(request)
    with store.lock:
        if store.list('users', email=body.email):
            raise HTTPException(409, 'An account with this email already exists')
        user = store.save('users', {'name': body.name, 'email': body.email, 'password_hash': hash_password(body.password), 'role': 'teacher'})
    return new_session(user, response)


@app.post('/api/auth/login')
def login(body: Credentials, request: Request, response: Response):
    throttle(request)
    users = store.list('users', email=body.email)
    if not users or not verify_password(body.password, users[0]['password_hash']):
        raise HTTPException(401, 'Email or password is incorrect')
    return new_session(users[0], response)


@app.get('/api/auth/me')
def me(user: User):
    return public_user(user)


@app.post('/api/auth/logout')
def logout(request: Request, response: Response):
    for session in store.list('sessions', token_hash=token_hash(request.cookies.get('session', ''))):
        store.delete('sessions', session['id'])
    response.delete_cookie('session', path='/')
    return {'ok': True}


@app.get('/api/system')
def system(user: User):
    return {**models.status(), 'database': settings.database_backend, 'max_upload_mb': settings.max_upload_mb, 'max_pages': settings.max_pages, 'ocr_threshold': settings.ocr_confidence_threshold}


@app.post('/api/system/check')
def check_system(user: User):
    try:
        models.ask('Connection Check', {'task': 'Return verdict accept and an empty issues array.'}, Verification)
        return {'ok': True, 'message': 'Google Gemini connection verified.'}
    except (ModelUnavailable, ValueError) as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get('/api/exams')
def exams(user: User):
    records = store.list('exams', owner_id=user['id'])
    sheets = store.list('sheets', owner_id=user['id'])
    return sorted([{**e, 'submission_count': sum(s['exam_id'] == e['id'] for s in sheets)} for e in records], key=lambda e: e['created_at'], reverse=True)


@app.post('/api/exams', status_code=201)
def create_exam(body: ExamInput, user: User):
    return store.save('exams', {**body.model_dump(), 'owner_id': user['id'], 'total_marks': sum(q.max_marks for q in body.questions)})


@app.get('/api/exams/{id}')
def exam_detail(id: str, user: User):
    exam = owned('exams', id, user)
    assets = store.list('assets', exam_id=id, owner_id=user['id'])
    return {**exam, 'assets': [{k: v for k, v in a.items() if k != 'path'} for a in assets]}


@app.put('/api/exams/{id}')
def update_exam(id: str, body: ExamInput, user: User):
    with store.lock:
        exam = owned('exams', id, user)
        if store.list('sheets', exam_id=id):
            raise HTTPException(409, 'An exam with submissions cannot be edited. Create a new examination to change its rubric.')
        return store.save('exams', {**exam, **body.model_dump(), 'total_marks': sum(q.max_marks for q in body.questions)})


def ensure_key_editable(exam):
    if store.list('sheets', exam_id=exam['id']):
        raise HTTPException(409, 'The answer key is locked because submissions exist. Create a new examination to change it.')


def answer_key(exam):
    return {'entries': [{'number': q['number'], 'reference': q['reference'], 'rubric': q['rubric']} for q in exam['questions'] if q.get('reference') and q.get('rubric')], 'revision': exam['updated_at']}


@app.get('/api/exams/{id}/answer-key')
def read_answer_key(id: str, user: User):
    return answer_key(owned('exams', id, user))


@app.put('/api/exams/{id}/answer-key')
def save_answer_key(id: str, body: AnswerKeyInput, user: User):
    with store.lock:
        exam = owned('exams', id, user)
        ensure_key_editable(exam)
        if body.revision != exam['updated_at']:
            raise HTTPException(409, 'This examination changed in another session. Reload before saving.')
        entries = {entry.number: entry.model_dump(exclude={'number'}) for entry in body.entries}
        if len(entries) != len(body.entries) or not set(entries) <= {q['number'] for q in exam['questions']}:
            raise HTTPException(422, 'Provide each answer once, using existing question numbers.')
        try:
            questions = [Question.model_validate({**q, **entries.get(q['number'], {'reference': '', 'rubric': []})}).model_dump() for q in exam['questions']]
        except ValueError as exc:
            raise HTTPException(422, 'Each answer needs a reference and rubric marks equal to the question maximum.') from exc
        saved = store.save('exams', {**exam, 'questions': questions})
        return answer_key(saved)


@app.delete('/api/exams/{id}/answer-key')
def delete_answer_key(id: str, user: User):
    with store.lock:
        exam = owned('exams', id, user)
        ensure_key_editable(exam)
        saved = store.save('exams', {**exam, 'questions': [{**q, 'reference': '', 'rubric': []} for q in exam['questions']]})
        return answer_key(saved)


@app.post('/api/exams/{id}/answer-key/generate')
def generate_answer_key(id: str, user: User):
    exam = owned('exams', id, user)
    ensure_key_editable(exam)
    try:
        questions = [models.generate_answer(q, exam['subject'], exam['class_name']) for q in exam['questions']]
        return {'entries': [{'number': q['number'], 'reference': q['reference'], 'rubric': q['rubric']} for q in questions], 'revision': exam['updated_at']}
    except (ModelUnavailable, ValueError) as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post('/api/exams/{id}/answer-key/import')
def import_answer_key(id: str, body: ImportAnswerKeyInput, user: User):
    exam = owned('exams', id, user)
    ensure_key_editable(exam)
    asset = owned('assets', body.asset_id, user)
    if asset['exam_id'] != id or asset['kind'] != 'reference_answers':
        raise HTTPException(422, 'Choose an answer key attached to this examination.')
    try:
        entries = models.import_answer_key(asset['path'], exam['questions'])
        return {'entries': [{'number': q['number'], 'reference': q['reference'], 'rubric': q['rubric']} for q in entries], 'revision': exam['updated_at']}
    except (ModelUnavailable, ValueError) as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post('/api/exams/{id}/questions/import')
def import_questions(id: str, body: ImportPaperInput, user: User):
    exam = owned('exams', id, user)
    ensure_key_editable(exam)
    asset = owned('assets', body.asset_id, user)
    if asset['exam_id'] != id or asset['kind'] != 'question_paper':
        raise HTTPException(422, 'Choose a question paper attached to this examination.')
    try:
        questions = models.import_paper(asset['path'])
        draft = ExamInput.model_validate({**{k: exam[k] for k in ('title', 'subject', 'class_name')}, 'questions': questions})
        return {'questions': [q.model_dump() for q in draft.questions], 'revision': exam['updated_at']}
    except (ModelUnavailable, ValueError) as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post('/api/question-papers/import')
async def import_question_paper(user: User, file: UploadFile = File(...)):
    """Extract a question paper before an examination exists.

    The temporary upload is validated and removed after Gemini extracts the
    structured question list. The teacher can review and edit the draft in the
    examination form before saving it to the answer bank.
    """
    # Question papers are often bundled with appendices; allow the configured
    # maximum or 100 pages, whichever is larger. Student answer sheets keep
    # the stricter normal upload limit.
    path = await save_upload(file, settings.data_dir / 'tmp' / user['id'], max_pages=max(settings.max_pages, 100))
    try:
        questions = models.import_paper(str(path))
        draft = [Question.model_validate({**q, 'reference': '', 'rubric': []}).model_dump() for q in questions]
        return {'questions': draft}
    except (ModelUnavailable, ValueError) as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        path.unlink(missing_ok=True)


@app.post('/api/exams/{id}/assets', status_code=201)
async def upload_asset(id: str, user: User, file: UploadFile = File(...), kind: str = Form(...)):
    owned('exams', id, user)
    if kind not in {'question_paper', 'reference_answers', 'marking_scheme'}:
        raise HTTPException(422, 'Unknown document kind')
    path = await save_upload(file, settings.data_dir / 'uploads' / user['id'])
    doc = store.save('assets', {'owner_id': user['id'], 'exam_id': id, 'path': str(path), 'name': Path(file.filename or 'document').name, 'kind': kind})
    return {k: v for k, v in doc.items() if k != 'path'}


@app.get('/api/assets/{id}/file')
def asset_file(id: str, user: User):
    asset = owned('assets', id, user)
    return FileResponse(asset['path'], filename=asset['name'], content_disposition_type='inline')


@app.get('/api/sheets')
def sheets(user: User, exam_id: str | None = None):
    filters = {'owner_id': user['id']}
    if exam_id:
        owned('exams', exam_id, user)
        filters['exam_id'] = exam_id
    return sorted([sheet_public(s, False) for s in store.list('sheets', **filters)], key=lambda s: s['created_at'], reverse=True)


@app.post('/api/exams/{id}/sheets', status_code=201)
async def upload_sheet(id: str, user: User, files: list[UploadFile] = File(...), student_name: str = Form(''), student_id: str = Form('')):
    exam = owned('exams', id, user)
    if not all(q.get('reference') and q.get('rubric') for q in exam['questions']):
        raise HTTPException(409, 'Create and save an answer key for every question before uploading student papers.')
    if not 1 <= len(files) <= 10:
        raise HTTPException(422, 'Upload between 1 and 10 answer sheets at a time')
    if len(student_name) > 100 or len(student_id) > 100:
        raise HTTPException(422, 'Student details must be at most 100 characters')
    paths = []
    try:
        for file in files:
            paths.append(await save_upload(file, settings.data_dir / 'uploads' / user['id']))
    except Exception:
        for path in paths:
            path.unlink(missing_ok=True)
        raise
    results = []
    with store.lock:
        current = owned('exams', id, user)
        if current['updated_at'] != exam['updated_at']:
            for path in paths:
                path.unlink(missing_ok=True)
            raise HTTPException(409, 'The examination changed during upload. Reload it and upload again.')
        for file, path in zip(files, paths):
            identifier = student_id.strip() if len(files) == 1 and student_id.strip() else Path(file.filename).stem[:100]
            sheet = store.save('sheets', {'owner_id': user['id'], 'exam_id': id, 'student_name': identifier, 'student_id': student_id.strip() if len(files) == 1 else '', 'file_name': Path(file.filename).name, 'path': str(path), 'status': 'uploaded', 'evaluations': [], 'lines': [], 'pages': [], 'answers': {}, 'review_reasons': [], 'total_marks': None, 'history': []})
            results.append(sheet_public(sheet))
    return results


def process_sheet(id):
    sheet = store.get('sheets', id)
    exam = store.get('exams', sheet['exam_id'])
    run_id = secrets.token_hex(8)

    def log(agent, tool, decision):
        store.save('logs', {'owner_id': sheet['owner_id'], 'sheet_id': id, 'run_id': run_id, 'agent': agent, 'tool': tool, 'decision': decision})

    try:
        store.save('sheets', {**sheet, 'status': 'processing', 'error': None})
        pipeline = EvaluationPipeline(log=log)
        # Persist each graph update so OCR and partial evidence survive model failure.
        for update in pipeline.graph.stream({'sheet': sheet, 'exam': exam}, {'recursion_limit': 25}):
            for node, values in update.items():
                current = store.get('sheets', id)
                allowed = {k: v for k, v in values.items() if k in {'pages', 'lines', 'answers', 'evaluations', 'review_reasons'}}
                store.save('sheets', {**current, **allowed, 'current_agent': node})
                if node in {'human', 'verification'} and values.get('status'):
                    # Keep running until graph has stopped, including verifier retries.
                    final_status = values['status']
        current = store.get('sheets', id)
        complete = len(current['evaluations']) == len(exam['questions'])
        store.save('sheets', {**current, 'status': final_status, 'current_agent': None, 'total_marks': round(sum(e['marks'] for e in current['evaluations']), 3) if complete else None})
    except Exception as exc:
        logger.exception('Evaluation failed for sheet %s', id)
        current = store.get('sheets', id)
        error = str(exc) if isinstance(exc, (ModelUnavailable, ValueError)) else 'Document or model processing failed. Check backend logs and retry.'
        log('orchestrator', 'failure', {'error': error})
        store.save('sheets', {**current, 'status': 'failed', 'error': error, 'current_agent': None})


@app.post('/api/sheets/{id}/evaluate', status_code=202)
def evaluate(id: str, user: User):
    with store.lock:
        sheet = owned('sheets', id, user)
        if sheet['status'] in {'processing', 'queued', 'approved'}:
            raise HTTPException(409, 'This submission is already queued, processing, or approved')
        if sum(s['status'] in {'queued', 'processing'} for s in store.list('sheets')) >= 20:
            raise HTTPException(429, 'Evaluation queue is full. Please try again later.')
        history = sheet.get('history', [])
        if sheet.get('evaluations'):
            history = [*history, {'at': now(), 'evaluations': sheet['evaluations'], 'answers': sheet.get('answers', {})}]
        sheet = store.save('sheets', {**sheet, 'status': 'queued', 'error': None, 'evaluations': [], 'total_marks': None, 'history': history})
        executor.submit(process_sheet, id)
    return sheet_public(sheet)


@app.get('/api/sheets/{id}')
def sheet_detail(id: str, user: User):
    sheet = owned('sheets', id, user)
    return {**sheet_public(sheet), 'exam': owned('exams', sheet['exam_id'], user)}


@app.get('/api/sheets/{id}/file')
def original_file(id: str, user: User):
    sheet = owned('sheets', id, user)
    return FileResponse(sheet['path'], filename=sheet['file_name'], content_disposition_type='inline')


@app.get('/api/sheets/{id}/pages/{page}')
def page_image(id: str, page: int, user: User):
    sheet = owned('sheets', id, user)
    if not 1 <= page <= len(sheet.get('pages', [])):
        raise HTTPException(404, 'Page not found')
    return FileResponse(sheet['pages'][page - 1], media_type='image/png')


@app.put('/api/sheets/{id}/transcription')
def correct_transcription(id: str, body: Correction, user: User):
    with store.lock:
        sheet = owned('sheets', id, user)
        if sheet['status'] in {'processing', 'queued', 'approved'}:
            raise HTTPException(409, 'Wait for processing to finish; approved sheets are locked')
        exam = owned('exams', sheet['exam_id'], user)
        if set(body.answers) != {q['number'] for q in exam['questions']}:
            raise HTTPException(422, 'Supply an answer for every question; use empty text for unanswered questions')
        store.save('corrections', {'owner_id': user['id'], 'sheet_id': id, 'kind': 'transcription', 'before': sheet.get('corrected_answers', sheet.get('answers', {})), 'after': body.answers, 'note': body.note})
        # Existing marks were based on different text and must be recomputed.
        history = [*sheet.get('history', []), {'at': now(), 'evaluations': sheet.get('evaluations', []), 'answers': sheet.get('answers', {})}]
        saved = store.save('sheets', {**sheet, 'corrected_answers': body.answers, 'answers': body.answers, 'evaluations': [], 'total_marks': None, 'status': 'transcribed', 'history': history, 'error': None})
    return sheet_public(saved)


@app.post('/api/sheets/{id}/approve')
def approve(id: str, body: Approval, user: User):
    with store.lock:
        sheet = owned('sheets', id, user)
        if sheet['status'] not in {'awaiting_approval', 'needs_review'}:
            raise HTTPException(409, 'Complete evaluation before approving')
        exam = owned('exams', sheet['exam_id'], user)
        limits = {q['number']: q['max_marks'] for q in exam['questions']}
        if len(sheet['evaluations']) != len(limits):
            raise HTTPException(409, 'Confirm transcription and rerun evaluation before approving')
        marks = {m.number: m.marks for m in body.marks}
        if len(body.marks) != len(limits) or set(marks) != set(limits) or any(marks[n] > limits[n] for n in limits):
            raise HTTPException(422, 'Provide one valid mark within the maximum for each question')
        store.save('corrections', {'owner_id': user['id'], 'sheet_id': id, 'kind': 'approval', 'before': {e['number']: e['marks'] for e in sheet['evaluations']}, 'after': marks, 'note': body.note})
        saved = store.save('sheets', {**sheet, 'approved_marks': marks, 'approved_at': now(), 'approval_note': body.note, 'approved_by': user['id'], 'status': 'approved', 'total_marks': round(sum(marks.values()), 3)})
    return sheet_public(saved)


@app.get('/api/sheets/{id}/audit')
def audit(id: str, user: User):
    owned('sheets', id, user)
    return {'logs': store.list('logs', sheet_id=id, owner_id=user['id']), 'corrections': store.list('corrections', sheet_id=id, owner_id=user['id'])}


@app.get('/api/sheets/{id}/report')
def report(id: str, user: User):
    sheet = owned('sheets', id, user)
    exam = owned('exams', sheet['exam_id'], user)
    return Response(make_report(sheet, exam), media_type='application/pdf', headers={'Content-Disposition': f'attachment; filename="evaluation-{id[:8]}.pdf"'})


@app.get('/api/analytics')
def analytics(user: User, exam_id: str | None = None):
    all_sheets = store.list('sheets', owner_id=user['id'])
    all_exams = store.list('exams', owner_id=user['id'])
    if exam_id:
        owned('exams', exam_id, user)
        all_sheets = [s for s in all_sheets if s['exam_id'] == exam_id]
        all_exams = [e for e in all_exams if e['id'] == exam_id]
    approved = [s for s in all_sheets if s['status'] == 'approved']
    percentages = [100 * s['total_marks'] / next(e['total_marks'] for e in all_exams if e['id'] == s['exam_id']) for s in approved]
    performance, mistakes = [], {}
    for exam in all_exams:
        for q in exam['questions']:
            scores = [s['approved_marks'][q['number']] for s in approved if s['exam_id'] == exam['id']]
            if scores:
                performance.append({'exam': exam['title'], 'question': q['number'], 'average': round(sum(scores)/len(scores), 2), 'max_marks': q['max_marks'], 'percentage': round(100 * sum(scores)/len(scores)/q['max_marks'], 1), 'count': len(scores)})
    for sheet in approved:
        for evaluation in sheet['evaluations']:
            for concept in evaluation['missing_concepts']:
                mistakes[concept] = mistakes.get(concept, 0) + 1
    return {'exams': len(all_exams), 'submissions': len(all_sheets), 'students': len({s.get('student_id') or s['student_name'].casefold() for s in all_sheets}), 'evaluated': sum(bool(s.get('evaluations')) for s in all_sheets), 'approved': len(approved), 'pending': sum(s['status'] in {'needs_review', 'awaiting_approval'} for s in all_sheets), 'average': round(sum(percentages)/len(percentages), 1) if percentages else None, 'highest': round(max(percentages), 1) if percentages else None, 'lowest': round(min(percentages), 1) if percentages else None, 'performance': performance, 'common_missing_concepts': sorted([{'concept': k, 'count': v} for k, v in mistakes.items()], key=lambda r: r['count'], reverse=True)[:10], 'distribution': [{'range': f'{i}–{i+19}' if i < 80 else '80–100', 'count': sum(i <= p < i+20 or (i == 80 and p == 100) for p in percentages)} for i in range(0, 100, 20)]}
