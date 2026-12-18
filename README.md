# Answerwise

Teacher-controlled written-exam evaluation using React, FastAPI and Google Gemini. The academy interface uses white cards, a gray sidebar, black buttons and green/orange status accents.

## Setup

Python 3.10–3.12 and Node.js 20.19+ or 22+ are required. No Ollama, local AI models or GPU is needed.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` on the backend server (or its `.env`). Get a key from [Google AI Studio](https://aistudio.google.com/api-keys). Never place it in frontend code or a `VITE_` variable. One server key supports all signed-in teachers. `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`; restart after configuration changes. Requests consume Google's quota and may incur API charges.

```powershell
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

In a second terminal:

```powershell
cd frontend
npm ci
npm run dev -- --port 5173 --strictPort
```

Open **http://localhost:5173** and register a teacher. Use **Cloud AI → Test connection**. API docs: **http://localhost:8000/docs**. The Windows helper `scripts/start.ps1` starts both services in hidden processes.

## Teacher workflow

1. Create an examination with question numbers, text and maximum marks. Answers and rubrics may initially be empty.
2. Optional scanned question paper: attach it under **Examination documents**, open **Edit examination**, select the paper and **Import questions**. Review the draft before saving. Unprinted marks default to 5 for teacher review. Import accepts PDF, PNG and JPEG up to 14 MB.
3. Choose **Create answer key for this**. Review generated answers, edit text and criteria, add/remove entries, then **Save answer key**. Each rubric must total its question maximum. Keys can also be created manually without AI.
4. Open **Written exams**, select an exam and upload scanned student papers. One file per student; combine pages into one PDF. Up to 10 files/upload, 20 MB/file and 20 pages/file by default. Every question needs a saved key before uploads.
5. Open a submission and **Run evaluation**. Gemini transcribes page images, then the pipeline maps question labels, evaluates against the rubric and independently verifies marks.
6. Uncertain handwriting/mapping pauses for teacher transcription. Check against the original scan, correct answers, record a note and evaluate again.
7. Review marks and quoted evidence, adjust final marks and **Approve final marks**. Approved marks enter class insights. Each submission has a PDF report.

Generated keys remain drafts until saved. Owning teachers can create/read/update/remove entries. Exams and keys lock once submissions exist, preserving grading criteria. Create a new exam to use a different key after that point.

## Online hosting

Online inference is implemented. Accessing the same account, files and exams across devices also requires **hosting the complete frontend/backend with shared persistent storage**. Localhost does not publish the website.

```powershell
docker compose up --build -d
```

Compose includes FastAPI and nginx; Supabase provides hosted persistence and uploads remain on the backend volume. Run `supabase/schema.sql` once in the Supabase SQL Editor, then configure `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `GEMINI_API_KEY`, the exact public HTTPS origin in `PUBLIC_ORIGIN`, `COOKIE_SECURE=true` and `WEB_BIND=0.0.0.0`. Put an HTTPS reverse proxy before port 8080. The API is routed at `/api`; Supabase and FastAPI are not exposed directly. Never put the service-role key in frontend code. This checkout does not provision a live deployment.

Sessions use HttpOnly cookies and owner checks protect keys/files/reports. Browsers never receive the API key. Scans, question content and transcriptions are sent to Google when the relevant AI action runs. Confidence values are model estimates, not measured accuracy. Teachers review handwriting and final marks.

## Validation and implementation

```powershell
.venv\Scripts\python.exe -m pytest backend/tests -q
cd frontend
npm run build
```

Tests use temporary storage and injected model/HTTP adapters. They verify ownership, key CRUD, cloud errors, recognition routing, evidence checks and approval; they do not measure model accuracy. Live Gemini verification requires a configured key.

- `frontend/src/`: dashboard, examinations, written exams, answer keys, review and reports.
- `backend/app/models.py`: server-only Gemini adapter for transcription, keys, import and structured assessments.
- `backend/app/pipeline.py`: LangGraph workflow with bounded retries and independent verification.
- `backend/app/main.py`: authentication, ownership, answer-key CRUD and background queue.
- `backend/app/documents.py`: bounded PDF/image validation and rendering.
- `backend/app/store.py`: Supabase persistence, with SQLite retained for tests/local fallback.

Use one API process/worker, with at most 20 queued/running jobs. Interrupted jobs can be retried. Multiple instances need a durable distributed queue and shared rate limiting. Account recovery/email verification are not implemented. Validate grading on teacher-annotated papers.

References: [Gemini content generation](https://aistudio.google.com/api-reference/generate-content/generate-content), [structured outputs](https://aistudio.google.com/docs/structured-output), [image understanding](https://aistudio.google.com/docs/image-understanding).
