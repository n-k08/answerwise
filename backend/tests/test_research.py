import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from research_metrics import calculate


def test_measured_metrics_and_duplicate_submission_rejection():
    rows = [{'submission_id': 's1', 'max_marks': 5, 'teacher_marks': 4, 'predicted_marks': {'multi_agent': 3}, 'ground_truth_text': 'a cat', 'ocr_text': 'a bat', 'agent_success': True, 'verification_retries': 1, 'human_intervention': True, 'ocr_needs_review': True, 'ocr_flagged': True}]
    metrics = calculate(rows)
    assert metrics['ocr']['cer'] == .2
    assert metrics['ocr']['wer'] == .5
    assert metrics['grade_metrics']['multi_agent']['normalized_mae_percentage_points'] == pytest.approx(20)
    assert metrics['agents']['success_rate'] == 1
    with pytest.raises(ValueError, match='once per submission'):
        calculate(rows * 2)
