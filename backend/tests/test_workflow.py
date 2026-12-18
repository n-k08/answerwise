from io import BytesIO
import pytest
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from app.main import app, store
from app.pipeline import EvaluationPipeline, map_answers, validate_assessment
from app.schemas import ExamInput


EXAM = {'title': 'OOP assessment', 'subject': 'Computer science', 'class_name': 'Semester III', 'questions': [{'number': '1', 'text': 'Explain encapsulation.', 'reference': 'Encapsulation combines data and methods inside a class.', 'max_marks': 5, 'rubric': [{'description': 'Combines data and methods', 'marks': 3}, {'description': 'Inside one class', 'marks': 2}]}]}


def client_for(email):
    client = TestClient(app)
    response = client.post('/api/auth/register', json={'email': email, 'password': 'a-strong-password', 'name': 'Test Teacher'})
    assert response.status_code == 201, response.text
    assert 'httponly' in response.headers['set-cookie'].lower()
    assert 'password_hash' not in response.json()
    return client


def image_bytes():
    data = BytesIO()
    image = Image.new('RGB', (900, 300), 'white')
    ImageDraw.Draw(image).text((30, 50), 'Q1. Combines data and methods in a class.', fill='black')
    image.save(data, format='PNG')
    return data.getvalue()


def test_api_ownership_correction_approval_report_and_analytics():
    owner = client_for('owner@example.com')
    stranger = client_for('stranger@example.com')
    exam = owner.post('/api/exams', json=EXAM).json()
    assert stranger.get(f"/api/exams/{exam['id']}").status_code == 404
    uploaded = owner.post(f"/api/exams/{exam['id']}/sheets", files=[('files', ('student.png', image_bytes(), 'image/png'))], data={'student_name': 'Student One', 'student_id': 'S1'})
    assert uploaded.status_code == 201, uploaded.text
    sheet = uploaded.json()[0]
    sid = sheet['id']
    assert 'path' not in sheet
    assert stranger.get(f'/api/sheets/{sid}/file').status_code == 404
    assert stranger.put(f'/api/sheets/{sid}/transcription', json={'answers': {'1': 'test'}, 'note': 'Verified'}).status_code == 404
    assert owner.put(f"/api/exams/{exam['id']}", json=EXAM).status_code == 409
    corrected = owner.put(f'/api/sheets/{sid}/transcription', json={'answers': {'1': 'Combines data and methods in a class.'}, 'note': 'Checked original handwriting'})
    assert corrected.status_code == 200
    assert corrected.json()['status'] == 'transcribed'
    approval = {'marks': [{'number': '1', 'marks': 5}], 'note': 'Reviewed every criterion'}
    assert owner.post(f'/api/sheets/{sid}/approve', json=approval).status_code == 409
    # Fixture simulates model output only in this test, never in application code.
    doc = store.get('sheets', sid)
    evaluation = {'number': '1', 'max_marks': 5, 'marks': 5, 'criteria': [{'index': 0, 'marks': 3, 'evidence': 'data and methods', 'reason': 'Demonstrates both'}, {'index': 1, 'marks': 2, 'evidence': 'in a class', 'reason': 'Correct grouping'}], 'feedback': 'Correct.', 'correct_concepts': ['Encapsulation'], 'missing_concepts': [], 'incorrect_statements': [], 'confidence': .9}
    store.save('sheets', {**doc, 'status': 'awaiting_approval', 'evaluations': [evaluation], 'answers': doc['corrected_answers']})
    assert owner.post(f'/api/sheets/{sid}/approve', json={**approval, 'marks': [{'number': '1', 'marks': 6}]}).status_code == 422
    assert owner.post(f'/api/sheets/{sid}/approve', json=approval).status_code == 200
    assert owner.post(f'/api/sheets/{sid}/evaluate').status_code == 409
    assert owner.get('/api/analytics').json()['average'] == 100
    report = owner.get(f'/api/sheets/{sid}/report')
    assert report.content.startswith(b'%PDF')
    assert len(owner.get(f'/api/sheets/{sid}/audit').json()['corrections']) == 2
    owner.post('/api/auth/logout')
    assert owner.get('/api/exams').status_code == 401


def test_upload_validation_and_csrf():
    client = client_for('validation@example.com')
    assert client.post('/api/exams', json=EXAM, headers={'Origin': 'https://attacker.invalid'}).status_code == 403
    exam = client.post('/api/exams', json=EXAM).json()
    url = f"/api/exams/{exam['id']}/sheets"
    assert client.post(url, files=[('files', ('bad.exe', b'bad', 'image/png'))]).status_code == 415
    assert client.post(url, files=[('files', ('fake.png', b'not an image', 'image/png'))]).status_code == 422
    assert client.get('/api/sheets').json() == []


def test_rubric_validation_and_mapping():
    bad = {**EXAM, 'questions': [{**EXAM['questions'][0], 'max_marks': 7}]}
    with pytest.raises(ValueError):
        ExamInput.model_validate(bad)
    mapped = map_answers.invoke({'text': 'Q1(a). data\ncontinued\n2. methods\nnext page', 'numbers': ['1(a)', '2', '3']})
    assert mapped['answers'] == {'1(a)': 'data\ncontinued', '2': 'methods\nnext page', '3': ''}
    assert not mapped['unmapped']
    assert map_answers.invoke({'text': 'unlabeled answer', 'numbers': ['1']})['unmapped']


def test_positive_marks_require_grounded_evidence():
    assessment = {'criteria': [{'index': 0, 'marks': 3, 'evidence': 'fabricated phrase'}, {'index': 1, 'marks': 2, 'evidence': 'class'}]}
    with pytest.raises(ValueError, match='exact quotation'):
        validate_assessment(assessment, EXAM['questions'][0], 'data and methods in a class')
    assessment['criteria'][0]['evidence'] = 'data and methods'
    assert validate_assessment(assessment, EXAM['questions'][0], 'data and methods in a class') == 5


class TestModels:
    __test__ = False
    def __init__(self, verdict='accept'):
        self.verdict = verdict
        self.evaluation_calls = 0

    def similarity(self, *args):
        return .91

    def recognize(self, image):
        return {'text': 'unclear', 'confidence': .1, 'truncated': False}

    def ask(self, role, payload, schema):
        if schema.__name__ == 'Understanding':
            return {'concepts': ['grouping'], 'relevant_summary': 'Encapsulation', 'ambiguities': []}
        if schema.__name__ == 'Verification':
            return {'verdict': self.verdict, 'issues': [] if self.verdict == 'accept' else ['Check conceptual correctness']}
        self.evaluation_calls += 1
        return {'criteria': [{'index': 0, 'marks': 3, 'evidence': 'data and methods', 'reason': 'Demonstrated'}, {'index': 1, 'marks': 2, 'evidence': 'class', 'reason': 'Demonstrated'}], 'correct_concepts': ['grouping'], 'missing_concepts': [], 'incorrect_statements': [], 'feedback': 'Correct explanation', 'confidence': .9}


def test_graph_verifies_and_stops_bounded_retries(tmp_path):
    page = tmp_path / 'page.png'; page.write_bytes(image_bytes())
    sheet = {'id': 'fixture', 'path': str(page), 'pages': [str(page)], 'corrected_answers': {'1': 'data and methods in a class'}}
    adapter = TestModels(verdict='retry')
    state = EvaluationPipeline(adapter).run(sheet, EXAM)
    assert state['status'] == 'needs_review'
    assert adapter.evaluation_calls == 2
    state = EvaluationPipeline(TestModels()).run(sheet, EXAM)
    assert state['status'] == 'awaiting_approval'
    assert state['evaluations'][0]['marks'] == 5


def test_uncertain_ocr_never_reaches_grading(tmp_path):
    page = tmp_path / 'page.png'; page.write_bytes(image_bytes())
    adapter = TestModels()
    state = EvaluationPipeline(adapter).run({'id': 'unclear', 'path': str(page), 'pages': [str(page)]}, EXAM)
    assert state['status'] == 'needs_review'
    assert state['attempt'] == 2
    assert adapter.evaluation_calls == 0
    assert state['evaluations'] == []


def test_teacher_confirmed_blank_submission_receives_visible_zero(tmp_path):
    page = tmp_path / 'page.png'; page.write_bytes(image_bytes())
    adapter = TestModels()
    state = EvaluationPipeline(adapter).run({'id': 'blank', 'path': str(page), 'pages': [str(page)], 'corrected_answers': {'1': ''}}, EXAM)
    assert state['status'] == 'awaiting_approval'
    assert state['evaluations'][0]['marks'] == 0
    assert adapter.evaluation_calls == 0


def test_evaluation_job_persists_graph_outputs_and_model_failure(monkeypatch):
    import app.main as application
    from app.models import ModelUnavailable
    client = client_for('job@example.com')
    exam = client.post('/api/exams', json=EXAM).json()
    sheet = client.post(f"/api/exams/{exam['id']}/sheets", files=[('files', ('job.png', image_bytes(), 'image/png'))]).json()[0]
    sid = sheet['id']
    client.put(f'/api/sheets/{sid}/transcription', json={'answers': {'1': 'data and methods in a class'}, 'note': 'Teacher checked scan'})
    monkeypatch.setattr(application.executor, 'submit', lambda fn, *args: fn(*args))
    monkeypatch.setattr(application, 'EvaluationPipeline', lambda **kwargs: EvaluationPipeline(TestModels(), **kwargs))
    assert client.post(f'/api/sheets/{sid}/evaluate').status_code == 202
    result = client.get(f'/api/sheets/{sid}').json()
    assert result['status'] == 'awaiting_approval'
    assert result['total_marks'] == 5
    assert result['page_count'] == 1
    assert len(client.get(f'/api/sheets/{sid}/audit').json()['logs']) >= 6

    class BrokenModels(TestModels):
        def similarity(self, *args):
            raise ModelUnavailable('Model intentionally unavailable in test')

    monkeypatch.setattr(application, 'EvaluationPipeline', lambda **kwargs: EvaluationPipeline(BrokenModels(), **kwargs))
    assert client.post(f'/api/sheets/{sid}/evaluate').status_code == 202
    result = client.get(f'/api/sheets/{sid}').json()
    assert result['status'] == 'failed'
    assert result['evaluations'] == []
    assert result['total_marks'] is None
    assert 'unavailable' in result['error']
    assert any(h['evaluations'] and h['evaluations'][0]['marks'] == 5 for h in result['history'])
