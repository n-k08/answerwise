# Measurable evaluation protocol

No benchmark results are bundled. Software regression tests are not model quality measurements.

Use teacher-annotated, appropriately licensed data. IAM handwriting is a possible English
recognition dataset; comply with its access conditions. Do not redistribute student records
without permission. Split by writer/student and exam to avoid leakage. Select OCR thresholds
on a validation split and report once on a held-out test split. Keep ground truth fixed;
evaluate original model transcriptions before human correction.

Create a JSONL file with one question per row. Field names:

```json
{"submission_id":"anonymous-001","question":"1","max_marks":5,"teacher_marks":4,"predicted_marks":{"keyword":2,"semantic":3,"llm":4,"multi_agent":4},"ground_truth_text":"teacher transcription","ocr_text":"model transcription","ocr_needs_review":true,"ocr_flagged":true,"agent_success":true,"verification_retries":1,"human_intervention":true}
```

The values above illustrate the schema and are **not experimental observations**. Never
publish metrics computed from this example as a benchmark. Record `agent_success`,
`verification_retries` and `human_intervention` once per submission to avoid question-level
double counting; omit these fields from its other question rows. Omit unavailable predictors.
`ocr_needs_review` is the teacher's label; `ocr_flagged` is the pipeline's decision.

```powershell
python scripts/research_metrics.py path/to/annotations.jsonl --output path/to/metrics.json
```

The script calculates corpus-level CER/WER, normalized grade MAE, exact teacher agreement,
agreement within 10 percentage points, binary precision/recall/F1 (explicitly at a 50% mark
threshold), agent success, mean retries, human intervention, and low-confidence flag
precision/recall. CER/WER are case-sensitive; WER uses whitespace tokens. Empty-reference
corpora report `null` instead of misleading zero errors. Small datasets and skewed class
distributions should be reported alongside the metrics.

Compare four independently recorded predictors on the same held-out questions:

| Predictor | Required experiment |
| --- | --- |
| Keyword baseline | Freeze keyword dictionary and scoring rule before evaluation. |
| Semantic baseline | Fit similarity-to-mark mapping only on training/validation data. |
| LLM baseline | One rubric call without verifier or OCR retries. |
| Multi-agent | Full workflow; report automatic results and human-assisted results separately. |

The application implements the multi-agent inference pipeline. The metrics CLI compares
predictions supplied by experiments; it does not train or run the other baseline predictors.
Record model IDs/revisions, prompts, hardware, latencies, rubric versions, failures and sample
counts. Use two teacher annotations where possible and report inter-rater agreement.
Review false positives involving negation, irrelevant vocabulary, correct paraphrases,
partial explanations and poor handwriting. Do not infer grading fairness from semantic
similarity or OCR token confidence. Report all unavailable runs and human interventions.
