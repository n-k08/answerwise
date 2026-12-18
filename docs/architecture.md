# Architecture and decision boundaries

The application covers authenticated teacher accounts, examinations, editable AI-generated answer keys, private scanned-paper uploads, cloud recognition, rubric assessment, independent verification, teacher approval and PDF reports.

```mermaid
flowchart TD
    A[Create examination] --> B[Enter or import questions]
    B --> C[Generate and edit draft answer key]
    C --> D[Save validated answer key]
    D --> E[Upload student scans]
    E --> F[Render PDF or image pages]
    F --> G{Teacher-confirmed text?}
    G -->|yes| J[Map question labels]
    G -->|no| H[Gemini page transcription]
    H --> I{Uncertain or truncated?}
    I -->|first attempt| H
    I -->|still uncertain| R[Teacher transcription review]
    I -->|clear| J
    J -->|unmapped content| R
    J --> K[Gemini understanding and rubric assessment]
    K --> L[Validate evidence and criterion limits]
    L --> M[Independent Gemini verification]
    M -->|fixable, one retry| K
    M -->|ambiguous| R
    M -->|accepted| N[Await teacher approval]
    N --> O[Final marks and class insights]
```

## Cloud service

`CloudModels` uses Google's Gemini REST API with JSON Schema output and Pydantic validation. One server-side API key serves all signed-in teachers. The key is sent in an HTTP header to the fixed Google API endpoint, never in URLs or frontend responses. Model IDs are configurable. Missing credentials, provider errors, quota limits and incomplete responses produce actionable failures, never substituted marks.

No Ollama, TrOCR, embedding weights or GPU is used. Similarity is absent; rubric assessment uses the answer's meaning and quoted evidence. Scans and question/answer text are sent to Google when teachers invoke AI features.

## Answer keys

Exams may start with empty answers and rubrics. Question paper import extracts an editable draft; missing printed marks default to 5. Generation creates per-question reference answers and rubric criteria, returned as a draft without changing stored keys. Teachers save the complete or partial key through authenticated CRUD endpoints. Key entries must refer to existing question numbers; reference text and criteria must be present together, and rubric marks must equal each question maximum.

Keys use optimistic revision checks to reject stale saves. Uploads require every question to have a key and recheck the exam revision after document validation. Once submissions exist, exams and keys lock. A teacher uses a new examination for changed grading criteria.

## Recognition and assessment

PyMuPDF renders PDFs at bounded resolution; Pillow handles image validation and EXIF rotation. Gemini transcribes full-page images in reading order, preserving question labels. Low estimated legibility or truncation triggers a contrast-enhanced retry, then a teacher pause. Retry disagreement reduces confidence. Confidence is an uncalibrated self-estimate, not token probability or measured accuracy. The previous transcription is retained alongside retry output.

Explicit labels such as Q1, 1(a) and 2b map answers. Unmapped content pauses grading. Missing answers receive a visible zero proposal. Teacher-confirmed answers bypass recognition. Positive rubric allocations require a verbatim substring from the student answer. Missing/duplicate criteria, invented quotations and excessive marks fail validation. Verification may request one reassessment or human review.

`EvaluationPipeline` compiles a LangGraph StateGraph with shared pages, lines, answers, assessments, retry counts and review reasons. Graph tools render documents and map answers. Intermediate outputs and run decisions persist after each node.

## Data, authentication and approval

SQLite provides local development persistence; MongoDB supports server storage. Users own examinations, assets, sheets, logs and corrections. Uploaded source files and rendered pages are served only through authenticated owner checks. Opaque sessions use HttpOnly cookies and expire after 24 hours. Passwords are salted PBKDF2 hashes.

Teacher transcription changes invalidate old marks; reruns archive previous assessments. Final approval requires a valid mark for every question and a review note. Approved submissions lock and alone contribute to class summaries. PDF reports label provisional results.

## Hosting and limits

Cross-device use requires a shared deployed API/frontend, persistent database and uploads, and HTTPS. Compose provides nginx, FastAPI and MongoDB. Set the server key, exact public origin and secure cookies; retain upload/database volumes. Only nginx is exposed.

The in-process queue supports one API process and one evaluation worker, with at most 20 queued/running jobs. A multi-instance service needs a durable distributed queue and shared rate limiting. Interrupted jobs fail visibly and can be retried. Actual recognition and grading quality require validation against teacher-annotated papers.
