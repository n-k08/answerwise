"""Measure a teacher-annotated JSONL dataset; never generate benchmark results.

python scripts/research_metrics.py annotations.jsonl --output metrics.json
Each row represents one question and must contain the fields shown in
docs/research.md. Grade metrics operate on normalized percentages.
"""
import argparse
import json
import math
from pathlib import Path


def distance(a, b):
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j-1] + (left != right)))
        previous = current
    return previous[-1]


def calculate(rows):
    if not rows:
        raise ValueError('Dataset contains no annotations')
    systems = ('keyword', 'semantic', 'llm', 'multi_agent')
    output = {'samples': len(rows), 'grade_metrics': {}}
    for name in systems:
        subset = [r for r in rows if name in r.get('predicted_marks', {})]
        if not subset:
            continue
        pairs = []
        for r in subset:
            maximum = float(r['max_marks'])
            teacher = float(r['teacher_marks'])
            predicted = float(r['predicted_marks'][name])
            if not all(math.isfinite(x) for x in (maximum, teacher, predicted)) or maximum <= 0 or not (0 <= teacher <= maximum and 0 <= predicted <= maximum):
                raise ValueError('Marks must be finite and within question limits')
            pairs.append((teacher / maximum, predicted / maximum))
        truth = [t >= .5 for t, p in pairs]
        predicted_labels = [p >= .5 for t, p in pairs]
        tp = sum(t and p for t, p in zip(truth, predicted_labels))
        fp = sum(not t and p for t, p in zip(truth, predicted_labels))
        fn = sum(t and not p for t, p in zip(truth, predicted_labels))
        precision = tp / (tp + fp) if tp + fp else 0
        recall = tp / (tp + fn) if tp + fn else 0
        output['grade_metrics'][name] = {'samples': len(subset), 'normalized_mae_percentage_points': sum(abs(t-p) for t,p in pairs)/len(pairs)*100, 'exact_mark_agreement': sum(abs(t-p)<1e-9 for t,p in pairs)/len(pairs), 'within_10_percentage_points': sum(abs(t-p)<=.100000001 for t,p in pairs)/len(pairs), 'precision': precision, 'recall': recall, 'f1': 2*precision*recall/(precision+recall) if precision+recall else 0, 'classification_threshold': '>=50% of question marks'}
    ocr = [r for r in rows if 'ocr_text' in r and 'ground_truth_text' in r]
    if ocr:
        char_count = sum(len(r['ground_truth_text']) for r in ocr)
        word_count = sum(len(r['ground_truth_text'].split()) for r in ocr)
        output['ocr'] = {'samples': len(ocr), 'cer': sum(distance(r['ground_truth_text'],r['ocr_text']) for r in ocr)/char_count if char_count else None, 'wer': sum(distance(r['ground_truth_text'].split(),r['ocr_text'].split()) for r in ocr)/word_count if word_count else None, 'normalization': 'none; case-sensitive, whitespace tokenized WER'}
    # Job-level fields must occur only once per submission; avoid counting questions twice.
    jobs = [r for r in rows if 'agent_success' in r]
    if jobs:
        if len({r['submission_id'] for r in jobs}) != len(jobs):
            raise ValueError('Job-level metrics must be annotated once per submission')
        output['agents'] = {'submissions': len(jobs), 'success_rate': sum(bool(r['agent_success']) for r in jobs)/len(jobs), 'mean_verification_retries': sum(r.get('verification_retries',0) for r in jobs)/len(jobs), 'human_intervention_rate': sum(bool(r.get('human_intervention')) for r in jobs)/len(jobs)}
    flags = [r for r in rows if 'ocr_needs_review' in r and 'ocr_flagged' in r]
    if flags:
        tp = sum(r['ocr_needs_review'] and r['ocr_flagged'] for r in flags)
        flagged = sum(bool(r['ocr_flagged']) for r in flags)
        needed = sum(bool(r['ocr_needs_review']) for r in flags)
        output['low_confidence_detection'] = {'samples': len(flags), 'precision': tp/flagged if flagged else 0, 'recall': tp/needed if needed else 0}
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = calculate([json.loads(line) for line in args.dataset.read_text(encoding='utf-8').splitlines() if line.strip()])
    rendered = json.dumps(result, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(rendered + '\n', encoding='utf-8')
    print(rendered)
