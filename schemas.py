from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class QuestionFields(BaseModel):
    prompt: str = Field(min_length=1, max_length=5000)
    options: list[str]
    correct_index: int = Field(ge=0, le=3)
    explanation: str | None = Field(default=None, max_length=10000)
    marks: int = Field(default=1, ge=1)

    @field_validator("options")
    @classmethod
    def validate_options(cls, options: list[str]) -> list[str]:
        if len(options) != 4 or any(not option.strip() for option in options):
            raise ValueError("Exactly four non-empty options are required.")
        return options

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, prompt: str) -> str:
        if not prompt.strip():
            raise ValueError("Prompt must not be blank.")
        return prompt


class QuestionCreate(QuestionFields):
    order_index: int = Field(default=0, ge=0)


class QuestionUpdate(BaseModel):
    prompt: str | None = Field(default=None, min_length=1, max_length=5000)
    options: list[str] | None = None
    correct_index: int | None = Field(default=None, ge=0, le=3)
    explanation: str | None = Field(default=None, max_length=10000)
    marks: int | None = Field(default=None, ge=1)
    order_index: int | None = Field(default=None, ge=0)

    @field_validator("options")
    @classmethod
    def validate_options(cls, options: list[str] | None) -> list[str] | None:
        if options is not None and (len(options) != 4 or any(not option.strip() for option in options)):
            raise ValueError("Exactly four non-empty options are required.")
        return options

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, prompt: str | None) -> str | None:
        if prompt is not None and not prompt.strip():
            raise ValueError("Prompt must not be blank.")
        return prompt


class QuizCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="General", min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=20000)
    duration_minutes: int = Field(default=15, ge=1, le=1440)
    status: Literal["draft", "published"] = "draft"

    @field_validator("title", "subject")
    @classmethod
    def validate_nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This value must not be blank.")
        return value


class QuizUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    subject: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=20000)
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    status: Literal["draft", "published"] | None = None

    @field_validator("title", "subject")
    @classmethod
    def validate_nonblank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("This value must not be blank.")
        return value


class AnswerSubmission(BaseModel):
    student_name: str = Field(min_length=1, max_length=200)
    student_email: EmailStr | None = None
    answers: dict[str, int]
    time_taken_seconds: int = Field(default=0, ge=0, le=604800)

    @field_validator("student_name")
    @classmethod
    def validate_student_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Student name must not be blank.")
        return name

    @field_validator("answers")
    @classmethod
    def validate_answer_indices(cls, answers: dict[str, int]) -> dict[str, int]:
        if any(index < 0 or index > 3 for index in answers.values()):
            raise ValueError("Answer indices must be between 0 and 3.")
        if any(not question_id.isdecimal() for question_id in answers):
            raise ValueError("Answer keys must be question IDs.")
        return answers


class QuestionOut(QuestionFields):
    model_config = ConfigDict(from_attributes=True)
    id: int
    quiz_id: int
    order_index: int


class AttemptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    quiz_id: int
    student_name: str
    student_email: str | None
    answers: dict[str, int]
    score: int
    total_marks: int
    time_taken_seconds: int
    submitted_at: datetime


class QuizOut(BaseModel):
    id: int
    slug: str
    title: str
    subject: str
    description: str | None
    duration_minutes: int
    status: str
    created_at: datetime
    question_count: int
    attempt_count: int


class QuizDetailOut(QuizOut):
    questions: list[QuestionOut]
    attempts: list[AttemptOut]


class PublicQuestionOut(BaseModel):
    id: int
    order_index: int
    prompt: str
    options: list[str]
    marks: int


class PublicQuizOut(BaseModel):
    id: int
    slug: str
    title: str
    subject: str
    description: str | None
    duration_minutes: int
    questions: list[PublicQuestionOut]


class QuestionBreakdown(BaseModel):
    question_id: int
    prompt: str
    options: list[str]
    selected_index: int | None
    correct_index: int
    is_correct: bool
    marks_awarded: int
    marks_possible: int
    explanation: str | None


class SubmissionResult(BaseModel):
    attempt_id: int
    score: int
    total_marks: int
    percentage: float
    breakdown: list[QuestionBreakdown]
