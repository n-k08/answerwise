"""LangGraph workflow with shared state, actual tool invocations and bounded routing.

OCR uncertainty pauses before evaluation. The independent verifier can request one
new assessment, then routes unresolved cases to human review. Every result is draft.
"""
import re
from typing import TypedDict
from difflib import SequenceMatcher
from pathlib import Path
from langgraph.graph import StateGraph, END
from langchain_core.tools import tool
from .config import settings
from .documents import render_pages, segment_page
from .models import models
from .schemas import Assessment, Understanding, Verification


class State(TypedDict, total=False):
    sheet: dict
    exam: dict
    pages: list[str]
    lines: list[dict]
    answers: dict[str, str]
    attempt: int
    evaluation_attempt: int
    current: str
    understandings: dict
    evaluations: list[dict]
    review_reasons: list[str]
    status: str
    retry: bool


@tool
def render_document(path: str, folder: str) -> list[str]:
    """Rasterize a validated uploaded document for handwriting review."""
    return render_pages(path, folder)


@tool
def map_answers(text: str, numbers: list[str]) -> dict:
    """Map explicit question labels and continuation lines; expose ambiguous text."""
    answers = {number: '' for number in numbers}
    current, unmapped = None, []
    # Require Q/Question or punctuation to avoid treating ordinary numbers as labels.
    pattern = re.compile(r'^\s*(?:(?:Q(?:uestion)?\.?\s*)(\d{1,3}(?:\s*\([a-z]\)|[a-z])?)\s*[:.)-]?|([0-9]{1,3}(?:\s*\([a-z]\)|[a-z])?)\s*[:.)-])\s*(.*)$', re.I)
    for line in text.splitlines():
        if not line.strip():
            continue
        match = pattern.match(line)
        if match:
            label = re.sub(r'\s', '', match[1] or match[2]).lower()
            normalized = label.replace('(', '').replace(')', '')
            current = next((n for n in numbers if n.replace('(', '').replace(')', '').lower() == normalized), None)
            line = match[3]
        if current is None:
            unmapped.append(line)
        else:
            answers[current] = (answers[current] + '\n' + line).strip()
    return {'answers': answers, 'unmapped': unmapped}


def validate_assessment(assessment, question, answer):
    """Reject out-of-range marks, omitted criteria, and fabricated positive evidence."""
    scores = assessment['criteria']
    if sorted(s['index'] for s in scores) != list(range(len(question['rubric']))):
        raise ValueError('Assessment must contain every rubric criterion exactly once')
    for score in scores:
        if score['marks'] > question['rubric'][score['index']]['marks']:
            raise ValueError('Criterion marks exceed the rubric limit')
        if score['marks'] > 0 and (not score['evidence'].strip() or score['evidence'].strip().casefold() not in answer.casefold()):
            raise ValueError('Positive marks require an exact quotation from the student answer')
    return round(sum(s['marks'] for s in scores), 3)


class EvaluationPipeline:
    def __init__(self, adapter=models, log=None):
        self.models = adapter
        self.log = log or (lambda *args: None)
        graph = StateGraph(State)
        for name in ('document', 'recognition', 'mapping', 'understanding', 'evaluation', 'grading', 'verification', 'human'):
            graph.add_node(name, getattr(self, name))
        graph.set_entry_point('document')
        graph.add_conditional_edges('document', lambda s: 'mapping' if s['sheet'].get('corrected_answers') is not None else 'recognition')
        graph.add_conditional_edges('recognition', self.ocr_route)
        graph.add_conditional_edges('mapping', lambda s: 'human' if s.get('review_reasons') else 'understanding')
        graph.add_edge('understanding', 'evaluation')
        graph.add_edge('evaluation', 'grading')
        graph.add_edge('grading', 'verification')
        graph.add_conditional_edges('verification', self.verify_route)
        graph.add_edge('human', END)
        self.graph = graph.compile()

    def document(self, state):
        sheet = state['sheet']
        pages = sheet.get('pages') or render_document.invoke({'path': sheet['path'], 'folder': str(Path(sheet['path']).parent / sheet['id'])})
        self.log('document', 'render_document', {'pages': len(pages), 'decision': 'use_teacher_transcription' if sheet.get('corrected_answers') is not None else 'recognize'})
        return {'pages': pages, 'attempt': 0, 'evaluation_attempt': 0, 'evaluations': [], 'understandings': {}, 'review_reasons': []}

    def recognition(self, state):
        enhanced = state['attempt'] > 0
        lines = []
        for page_index, path in enumerate(state['pages']):
            if hasattr(self.models, 'recognize_page'):
                recognized = self.models.recognize_page(path, enhanced)
                if len(lines) + len(recognized) > settings.max_lines:
                    raise ValueError('Document exceeds the line limit. Split the submission into smaller documents.')
                for result in recognized:
                    if enhanced and len(state.get('lines', [])) > len(lines):
                        previous = state['lines'][len(lines)]
                        agreement = SequenceMatcher(None, previous['text'], result['text']).ratio()
                        result = {**result, 'confidence': min(result['confidence'], agreement),
                                  'original_text': previous['text'], 'original_confidence': previous['confidence']}
                    lines.append({**result, 'page': page_index + 1, 'box': None})
                continue
            for image, box in segment_page(path, enhanced):
                if len(lines) >= settings.max_lines:
                    raise ValueError('Document exceeds the line limit. Split the submission into smaller documents.')
                result = self.models.recognize(image)
                # Disagreement across preprocessing attempts reduces confidence.
                if enhanced and len(state.get('lines', [])) > len(lines):
                    previous = state['lines'][len(lines)]
                    agreement = SequenceMatcher(None, previous['text'], result['text']).ratio()
                    result['confidence'] = min(result['confidence'], agreement)
                    result['original_text'] = previous['text']
                    result['original_confidence'] = previous['confidence']
                lines.append({**result, 'page': page_index + 1, 'box': box})
        uncertain = not lines or any(l['confidence'] < settings.ocr_confidence_threshold or l['truncated'] for l in lines)
        self.log('recognition', 'cloud_handwriting_transcription', {'attempt': state['attempt'] + 1, 'lines': len(lines), 'uncertain': uncertain, 'variant': 'enhanced' if enhanced else 'standard'})
        return {'lines': lines, 'attempt': state['attempt'] + 1, 'review_reasons': ['Confirm the transcription: one or more lines are uncertain, truncated, or unreadable.'] if uncertain else []}

    def ocr_route(self, state):
        if state['review_reasons']:
            return 'recognition' if state['attempt'] < 2 else 'human'
        return 'mapping'

    def mapping(self, state):
        if state['sheet'].get('corrected_answers') is not None:
            answers = state['sheet']['corrected_answers']
            unmapped = []
        else:
            result = map_answers.invoke({'text': '\n'.join(l['text'] for l in state['lines']), 'numbers': [q['number'] for q in state['exam']['questions']]})
            answers, unmapped = result['answers'], result['unmapped']
        self.log('mapping', 'map_answers', {'mapped': [n for n, a in answers.items() if a], 'unmapped_lines': len(unmapped)})
        confirmed = state['sheet'].get('corrected_answers') is not None
        return {'answers': answers, 'review_reasons': ['Some text has no recognized question label. Confirm question mapping.'] if unmapped or (not any(answers.values()) and not confirmed) else []}

    def understanding(self, state):
        understandings = {}
        for q in state['exam']['questions']:
            answer = state['answers'].get(q['number'], '')
            if not answer:
                continue
            similarity = self.models.similarity(answer, q['reference'])
            result = self.models.ask('Answer Understanding Agent', {'question': q, 'student_answer': answer, 'task': 'Identify demonstrated concepts, factual ambiguities and relevant meaning. Do not award marks.'}, Understanding)
            understandings[q['number']] = {**result, 'similarity': similarity}
        self.log('understanding', 'Gemini understanding', {'questions_analyzed': len(understandings)})
        return {'understandings': understandings}

    def evaluation(self, state):
        evaluations = []
        issues = []
        for q in state['exam']['questions']:
            answer = state['answers'].get(q['number'], '')
            if not answer:
                result = {'criteria': [{'index': i, 'marks': 0, 'evidence': '', 'reason': 'No answer supplied'} for i, _ in enumerate(q['rubric'])], 'correct_concepts': [], 'missing_concepts': [r['description'] for r in q['rubric']], 'incorrect_statements': [], 'feedback': 'No response mapped to this question. Confirm before approving.', 'confidence': 1.0}
            else:
                try:
                    result = self.models.ask('Evaluation Agent', {
                        'question': q, 'student_answer': answer, 'understanding': state['understandings'].get(q['number']),
                        'previous_verification_issues': state.get('review_reasons', []),
                        'task': 'Score each rubric criterion using zero-based indices. Partial marks are permitted. Every positive mark requires a verbatim substring as evidence from the student answer. Never exceed criterion maximums. Explain missing concepts and factual errors.'
                    }, Assessment)
                    validate_assessment(result, q, answer)
                except ValueError as exc:
                    issues.append(f"Question {q['number']}: invalid model assessment ({exc})")
                    continue
            evaluations.append({**result, 'number': q['number'], 'max_marks': q['max_marks'], 'similarity': state['understandings'].get(q['number'], {}).get('similarity')})
        self.log('evaluation', 'Gemini rubric assessment', {'attempt': state['evaluation_attempt'] + 1, 'assessed': len(evaluations), 'invalid': issues})
        return {'evaluations': evaluations, 'evaluation_attempt': state['evaluation_attempt'] + 1, 'review_reasons': issues}

    def grading(self, state):
        evaluations = [{**e, 'marks': round(sum(c['marks'] for c in e['criteria']), 3)} for e in state['evaluations']]
        self.log('grading', 'validated_rubric_sum', {'total': sum(e['marks'] for e in evaluations)})
        return {'evaluations': evaluations}

    def verification(self, state):
        issues = list(state.get('review_reasons', []))
        needs_human = False
        for number, understanding in state.get('understandings', {}).items():
            if understanding.get('ambiguities'):
                issues.extend(f'Question {number}: {issue}' for issue in dict.fromkeys(understanding['ambiguities']))
                needs_human = True
        for result in state['evaluations']:
            answer = state['answers'].get(result['number'], '')
            if not answer:
                continue
            q = next(q for q in state['exam']['questions'] if q['number'] == result['number'])
            try:
                verify = self.models.ask('Independent Verification Agent', {
                    'question': q, 'student_answer': answer, 'proposed_evaluation': result,
                    'task': 'Independently check factual correctness, quoted evidence, fair rubric allocation, contradictions and hallucinations. Choose accept, retry for fixable grading errors, or human for ambiguous content.'
                }, Verification)
            except ValueError:
                verify = {'verdict': 'retry', 'issues': ['Verifier returned invalid structured output']}
            if verify['verdict'] != 'accept':
                issues.extend(verify['issues'] or [f"Verifier flagged question {q['number']}"])
            needs_human |= verify['verdict'] == 'human'
            if result['confidence'] < .65:
                issues.append(f"Question {q['number']}: evaluation confidence below review threshold")
                needs_human = True
        self.log('verification', 'independent_Gemini_review', {'issues': issues, 'decision': 'human' if needs_human else 'retry' if issues else 'await_teacher_approval'})
        return {'review_reasons': issues, 'retry': bool(issues) and not needs_human and state['evaluation_attempt'] < 2, 'status': 'needs_review' if issues else 'awaiting_approval'}

    def verify_route(self, state):
        return 'evaluation' if state['retry'] else 'human' if state['review_reasons'] else END

    def human(self, state):
        self.log('orchestrator', 'request_teacher_review', {'reasons': state['review_reasons']})
        return {'status': 'needs_review'}

    def run(self, sheet, exam):
        return self.graph.invoke({'sheet': sheet, 'exam': exam}, {'recursion_limit': 25})

