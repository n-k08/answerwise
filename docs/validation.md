# Validation record

Updated 18 December 2026.

- Backend: 21 regression tests passed with temporary SQLite storage and injected model/HTTP adapters. Coverage includes ownership, sessions, Origin checks, file validation, key CRUD and rubric totals, stale key revisions, key locking after submissions, unsaved generated/imported drafts, cloud error handling, private API-key transport, page OCR routing, uncertainty pauses, grounded marks, approval, PDF reports and analytics.
- Frontend: production Vite build passed.
- HTTP checks: frontend root and API health returned 200; unauthenticated examination access returned 401.
- Browser and native-app automation hosts were unavailable. Rendered desktop/mobile layout and browser interactions were not visually verified.
- No live Gemini inference was run: the server API key still needs configuration. Mocked transport checks verify request structure and errors, not provider acceptance or grading accuracy.
- Docker Compose configuration passed `docker compose config --no-interpolate --quiet` after removing local AI services/dependencies. Container execution and a public deployment were not performed.

No grading accuracy or fairness benchmark is claimed. Validate transcription and scoring on teacher-annotated answer papers.
