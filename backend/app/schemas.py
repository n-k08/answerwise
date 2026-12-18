import re
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class Credentials(StrictModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=10, max_length=128)

    @field_validator('email')
    @classmethod
    def valid_email(cls, value):
        value = value.lower()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
            raise ValueError('Enter a valid email address')
        return value


class Registration(Credentials):
    name: str = Field(min_length=2, max_length=100)


class Criterion(StrictModel):
    description: str = Field(min_length=3, max_length=1000)
    marks: float = Field(gt=0, le=100)


class Question(StrictModel):
    number: str = Field(pattern=r'^\d{1,3}(?:[a-z]|\([a-z]\))?$', max_length=8)
    text: str = Field(min_length=3, max_length=3000)
    reference: str = Field(default='', max_length=6000)
    max_marks: float = Field(gt=0, le=100)
    rubric: list[Criterion] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def rubric_total(self):
        if bool(self.reference) != bool(self.rubric):
            raise ValueError('Supply both a reference answer and rubric, or leave both empty for a draft question')
        if self.reference and len(self.reference) < 3:
            raise ValueError('Reference answer must have at least 3 characters')
        if self.rubric and abs(sum(r.marks for r in self.rubric) - self.max_marks) > .001:
            raise ValueError('Rubric marks must sum to the question maximum')
        return self


class ExamInput(StrictModel):
    title: str = Field(min_length=3, max_length=150)
    subject: str = Field(min_length=2, max_length=100)
    class_name: str = Field(min_length=1, max_length=100)
    questions: list[Question] = Field(min_length=1, max_length=50)

    @model_validator(mode='after')
    def unique_numbers(self):
        if len({q.number for q in self.questions}) != len(self.questions):
            raise ValueError('Question numbers must be unique')
        return self


class Correction(StrictModel):
    answers: dict[str, str]
    note: str = Field(min_length=3, max_length=2000)

    @field_validator('answers')
    @classmethod
    def answer_limits(cls, value):
        if len(value) > 50 or any(len(v) > 15000 for v in value.values()):
            raise ValueError('Too many answers or answer too long')
        return value


class ReviewMark(StrictModel):
    number: str
    marks: float = Field(ge=0)


class Approval(StrictModel):
    marks: list[ReviewMark]
    note: str = Field(min_length=3, max_length=2000)


class RubricScore(StrictModel):
    index: int = Field(ge=0)
    marks: float = Field(ge=0)
    evidence: str = Field(max_length=3000)
    reason: str = Field(min_length=1, max_length=2000)


class Assessment(StrictModel):
    criteria: list[RubricScore] = Field(max_length=20)
    correct_concepts: list[str] = Field(max_length=20)
    missing_concepts: list[str] = Field(max_length=20)
    incorrect_statements: list[str] = Field(max_length=20)
    feedback: str = Field(max_length=2000)
    confidence: float = Field(ge=0, le=1)


class Verification(StrictModel):
    verdict: Literal['accept', 'retry', 'human']
    issues: list[str] = Field(max_length=10)


class Understanding(StrictModel):
    concepts: list[str] = Field(max_length=12)
    relevant_summary: str = Field(max_length=2000)
    ambiguities: list[str] = Field(max_length=10)


class RecognizedLine(StrictModel):
    text: str = Field(max_length=15000)
    confidence: float = Field(ge=0, le=1)
    truncated: bool


class PageTranscription(StrictModel):
    lines: list[RecognizedLine] = Field(max_length=300)


class KeyAnswer(StrictModel):
    number: str
    reference: str = Field(min_length=3, max_length=6000)
    rubric: list[Criterion] = Field(min_length=1, max_length=20)


class AnswerKeyInput(StrictModel):
    entries: list[KeyAnswer] = Field(max_length=50)
    revision: str


class GeneratedAnswer(StrictModel):
    reference: str = Field(min_length=3, max_length=6000)
    rubric: list[Criterion] = Field(min_length=1, max_length=20)


class ImportedQuestion(StrictModel):
    number: str = Field(pattern=r'^\d{1,3}(?:[a-z]|\([a-z]\))?$')
    text: str = Field(min_length=3, max_length=3000)
    max_marks: float = Field(gt=0, le=100)


class QuestionPaper(StrictModel):
    questions: list[ImportedQuestion] = Field(min_length=1, max_length=50)


class ImportedKeyAnswer(StrictModel):
    number: str = Field(pattern=r'^\d{1,3}(?:[a-z]|\([a-z]\))?$')
    reference: str = Field(min_length=3, max_length=6000)
    rubric: list[Criterion] = Field(min_length=1, max_length=20)


class AnswerKeyPaper(StrictModel):
    entries: list[ImportedKeyAnswer] = Field(min_length=1, max_length=50)


class ImportPaperInput(StrictModel):
    asset_id: str


class ImportAnswerKeyInput(StrictModel):
    asset_id: str
