import os
from typing import Any
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ValidationError
from sqlalchemy import func

from database import SessionLocal
from models import Attempt, Question, Quiz, generate_slug
from schemas import QuestionCreate


BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")


def transport_security() -> TransportSecuritySettings:
    configured_hosts = [host.strip() for host in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if host.strip()]
    if not configured_hosts:
        hostname = urlparse(BASE_URL).hostname or "localhost"
        configured_hosts = [hostname, f"{hostname}:*", "localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    return TransportSecuritySettings(allowed_hosts=configured_hosts, allowed_origins=["*"])


mcp = FastMCP(
    "TestCraft",
    stateless_http=True,
    json_response=True,
    transport_security=transport_security(),
)


def _edit_url(quiz_id: int) -> str:
    return f"{BASE_URL}/teacher/quiz/{quiz_id}"


def _student_url(slug: str) -> str:
    return f"{BASE_URL}/t/{slug}"


def _validated_question(data: dict[str, Any]) -> QuestionCreate:
    try:
        return QuestionCreate.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Invalid question: {exc}") from exc


@mcp.tool()
def create_quiz(
    title: str,
    subject: str,
    duration_minutes: int,
    description: str = "",
    questions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a draft quiz and optionally add its questions."""
    if not title.strip() or not subject.strip():
        raise ValueError("Title and subject must not be blank.")
    if duration_minutes < 1 or duration_minutes > 1440:
        raise ValueError("duration_minutes must be between 1 and 1440.")
    parsed_questions = [_validated_question(item) for item in (questions or [])]

    with SessionLocal() as db:
        quiz = Quiz(
            slug=generate_slug(title),
            title=title.strip(),
            subject=subject.strip(),
            description=description or None,
            duration_minutes=duration_minutes,
            status="draft",
        )
        quiz.questions.extend(
            Question(
                order_index=index,
                prompt=item.prompt,
                options=item.options,
                correct_index=item.correct_index,
                explanation=item.explanation,
                marks=item.marks,
            )
            for index, item in enumerate(parsed_questions)
        )
        db.add(quiz)
        db.commit()
        db.refresh(quiz)
        return {
            "quiz_id": quiz.id,
            "slug": quiz.slug,
            "status": quiz.status,
            "edit_url": _edit_url(quiz.id),
            "student_url": _student_url(quiz.slug),
        }


@mcp.tool()
def add_question(
    quiz_id: int,
    prompt: str,
    options: list[str],
    correct_index: int,
    explanation: str = "",
    marks: int = 1,
) -> dict[str, Any]:
    """Append a multiple-choice question to an existing quiz."""
    item = _validated_question({
        "prompt": prompt,
        "options": options,
        "correct_index": correct_index,
        "explanation": explanation or None,
        "marks": marks,
    })
    with SessionLocal() as db:
        quiz = db.get(Quiz, quiz_id)
        if quiz is None:
            raise ValueError(f"Quiz {quiz_id} does not exist.")
        max_order = db.query(func.max(Question.order_index)).filter(Question.quiz_id == quiz_id).scalar()
        next_order = (max_order if max_order is not None else -1) + 1
        db.add(Question(
            quiz_id=quiz_id,
            order_index=next_order,
            prompt=item.prompt,
            options=item.options,
            correct_index=item.correct_index,
            explanation=item.explanation,
            marks=item.marks,
        ))
        db.commit()
        count = db.query(Question).filter(Question.quiz_id == quiz_id).count()
        return {"quiz_id": quiz_id, "question_count": count, "edit_url": _edit_url(quiz_id)}


@mcp.tool()
def update_quiz_status(quiz_id: int, status: str) -> dict[str, Any]:
    """Set a quiz to draft or published."""
    if status not in {"draft", "published"}:
        raise ValueError("status must be 'draft' or 'published'.")
    with SessionLocal() as db:
        quiz = db.get(Quiz, quiz_id)
        if quiz is None:
            raise ValueError(f"Quiz {quiz_id} does not exist.")
        quiz.status = status
        db.commit()
        return {
            "quiz_id": quiz.id,
            "status": quiz.status,
            "student_url": _student_url(quiz.slug),
        }


@mcp.tool()
def list_quizzes() -> list[dict[str, Any]]:
    """List quizzes with question and attempt counts."""
    with SessionLocal() as db:
        quizzes = db.query(Quiz).order_by(Quiz.created_at.desc(), Quiz.id.desc()).all()
        return [
            {
                "id": quiz.id,
                "slug": quiz.slug,
                "title": quiz.title,
                "subject": quiz.subject,
                "status": quiz.status,
                "question_count": len(quiz.questions),
                "attempt_count": len(quiz.attempts),
                "edit_url": _edit_url(quiz.id),
            }
            for quiz in quizzes
        ]


@mcp.tool()
def get_quiz_results(quiz_id: int) -> dict[str, Any]:
    """Return quiz performance, leaderboard, and accuracy by question."""
    with SessionLocal() as db:
        quiz = db.get(Quiz, quiz_id)
        if quiz is None:
            raise ValueError(f"Quiz {quiz_id} does not exist.")
        attempts = (
            db.query(Attempt)
            .filter(Attempt.quiz_id == quiz_id)
            .order_by(Attempt.score.desc(), Attempt.time_taken_seconds.asc(), Attempt.submitted_at.asc())
            .all()
        )
        average_score = sum(attempt.score for attempt in attempts) / len(attempts) if attempts else 0.0
        leaderboard = [
            {
                "rank": rank,
                "student_name": attempt.student_name,
                "score": attempt.score,
                "total_marks": attempt.total_marks,
                "percentage": round(attempt.score / attempt.total_marks * 100, 2) if attempt.total_marks else 0.0,
                "time_taken_seconds": attempt.time_taken_seconds,
                "submitted_at": attempt.submitted_at.isoformat(),
            }
            for rank, attempt in enumerate(attempts, start=1)
        ]
        accuracy = []
        for question in quiz.questions:
            correct_count = sum(
                attempt.answers.get(str(question.id)) == question.correct_index
                for attempt in attempts
            )
            accuracy.append({
                "question_id": question.id,
                "prompt": question.prompt,
                "accuracy_percentage": round(correct_count / len(attempts) * 100, 2) if attempts else 0.0,
            })
        return {
            "quiz_id": quiz.id,
            "title": quiz.title,
            "subject": quiz.subject,
            "status": quiz.status,
            "question_count": len(quiz.questions),
            "attempt_count": len(attempts),
            "average_score": round(average_score, 2),
            "leaderboard": leaderboard,
            "question_accuracy": accuracy,
        }
