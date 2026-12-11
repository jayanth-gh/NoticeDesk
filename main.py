from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
import os

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload

from database import Base, engine, get_db
from mcp_server import mcp
from models import Attempt, Question, Quiz, generate_slug
from schemas import (
    AnswerSubmission,
    QuestionCreate,
    QuestionOut,
    QuestionUpdate,
    QuizCreate,
    QuizDetailOut,
    QuizOut,
    QuizUpdate,
    PublicQuizOut,
    SubmissionResult,
)


BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def _quiz_summary(quiz: Quiz) -> dict[str, Any]:
    return {
        "id": quiz.id,
        "slug": quiz.slug,
        "title": quiz.title,
        "subject": quiz.subject,
        "description": quiz.description,
        "duration_minutes": quiz.duration_minutes,
        "status": quiz.status,
        "created_at": quiz.created_at,
        "question_count": len(quiz.questions),
        "attempt_count": len(quiz.attempts),
    }


def _get_quiz_or_404(db: Session, quiz_id: int) -> Quiz:
    quiz = (
        db.query(Quiz)
        .options(joinedload(Quiz.questions), joinedload(Quiz.attempts))
        .filter(Quiz.id == quiz_id)
        .first()
    )
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    return quiz


def _seed_demo_quiz(db: Session) -> None:
    if db.query(Quiz.id).first() is not None:
        return
    quiz = Quiz(
        slug="eamcet-physics-kinematics",
        title="EAMCET Physics: Kinematics & Laws of Motion",
        subject="Physics",
        description="A five-question practice quiz covering kinematics and Newton's laws of motion.",
        duration_minutes=10,
        status="published",
    )
    questions = [
        ("A body starts from rest and accelerates uniformly at 2 m/s². What is its speed after 5 s?",
         ["5 m/s", "10 m/s", "15 m/s", "20 m/s"], 1,
         "Use v = u + at = 0 + 2 × 5 = 10 m/s."),
        ("The slope of a velocity-time graph represents which quantity?",
         ["Displacement", "Momentum", "Acceleration", "Force"], 2,
         "The gradient of a velocity-time graph is change in velocity divided by time."),
        ("A 4 kg object experiences a net force of 12 N. What is its acceleration?",
         ["2 m/s²", "3 m/s²", "4 m/s²", "48 m/s²"], 1,
         "Newton's second law gives a = F/m = 12/4 = 3 m/s²."),
        ("Which law explains the recoil of a gun when a bullet is fired?",
         ["Newton's first law", "Newton's second law", "Newton's third law", "Law of gravitation"], 2,
         "The bullet's forward action is paired with an equal and opposite force on the gun."),
        ("A car travels 100 m in 5 s at constant speed. What is its speed?",
         ["5 m/s", "10 m/s", "20 m/s", "50 m/s"], 2,
         "Speed = distance/time = 100/5 = 20 m/s."),
    ]
    quiz.questions = [
        Question(order_index=index, prompt=prompt, options=options, correct_index=answer, explanation=explanation, marks=1)
        for index, (prompt, options, answer, explanation) in enumerate(questions)
    ]
    db.add(quiz)
    db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with Session(engine) as db:
        _seed_demo_quiz(db)
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="TestCraft", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard(request: Request):
    return TEMPLATES.TemplateResponse(request=request, name="index.html", context={"base_url": BASE_URL})


@app.get("/teacher/quiz/{quiz_id}", response_class=HTMLResponse, include_in_schema=False)
def teacher_quiz_page(request: Request, quiz_id: int, db: Session = Depends(get_db)):
    _get_quiz_or_404(db, quiz_id)
    return TEMPLATES.TemplateResponse(
        request=request,
        name="teacher_quiz.html",
        context={"quiz_id": quiz_id, "base_url": BASE_URL},
    )


@app.get("/t/{slug}", response_class=HTMLResponse, include_in_schema=False)
def student_quiz_page(request: Request, slug: str):
    return TEMPLATES.TemplateResponse(
        request=request,
        name="student_quiz.html",
        context={"slug": slug, "base_url": BASE_URL},
    )


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/quizzes", response_model=list[QuizOut])
def list_quizzes(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    quizzes = (
        db.query(Quiz)
        .options(joinedload(Quiz.questions), joinedload(Quiz.attempts))
        .order_by(Quiz.created_at.desc(), Quiz.id.desc())
        .all()
    )
    return [_quiz_summary(quiz) for quiz in quizzes]


@app.post("/api/quizzes", response_model=QuizOut, status_code=status.HTTP_201_CREATED)
def create_quiz(payload: QuizCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    quiz_data = payload.model_dump()
    quiz_data["title"] = payload.title.strip()
    quiz_data["subject"] = payload.subject.strip()
    quiz = Quiz(slug=generate_slug(payload.title), **quiz_data)
    db.add(quiz)
    db.commit()
    db.refresh(quiz)
    return _quiz_summary(quiz)


@app.get("/api/quizzes/{quiz_id}", response_model=QuizDetailOut)
def get_quiz(quiz_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    quiz = _get_quiz_or_404(db, quiz_id)
    result = _quiz_summary(quiz)
    result["questions"] = quiz.questions
    result["attempts"] = sorted(quiz.attempts, key=lambda attempt: attempt.submitted_at, reverse=True)
    return result


@app.put("/api/quizzes/{quiz_id}", response_model=QuizOut)
def update_quiz(quiz_id: int, payload: QuizUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    quiz = db.get(Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if key != "description" and value is None:
            raise HTTPException(status_code=422, detail=f"{key} cannot be null.")
        setattr(quiz, key, value)
    db.commit()
    db.refresh(quiz)
    return _quiz_summary(quiz)


@app.delete("/api/quizzes/{quiz_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_quiz(quiz_id: int, db: Session = Depends(get_db)) -> Response:
    quiz = db.get(Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    db.delete(quiz)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/quizzes/{quiz_id}/questions", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
def create_question(quiz_id: int, payload: QuestionCreate, db: Session = Depends(get_db)) -> Question:
    if db.get(Quiz, quiz_id) is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    data = payload.model_dump()
    if "order_index" not in payload.model_fields_set:
        max_order = (
            db.query(Question.order_index)
            .filter(Question.quiz_id == quiz_id)
            .order_by(Question.order_index.desc())
            .limit(1)
            .scalar()
        )
        data["order_index"] = (max_order if max_order is not None else -1) + 1
    question = Question(quiz_id=quiz_id, **data)
    db.add(question)
    db.commit()
    db.refresh(question)
    return question


@app.put("/api/questions/{question_id}", response_model=QuestionOut)
def update_question(question_id: int, payload: QuestionUpdate, db: Session = Depends(get_db)) -> Question:
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="Question not found.")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if key != "explanation" and value is None:
            raise HTTPException(status_code=422, detail=f"{key} cannot be null.")
        setattr(question, key, value)
    db.commit()
    db.refresh(question)
    return question


@app.delete("/api/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(question_id: int, db: Session = Depends(get_db)) -> Response:
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="Question not found.")
    db.delete(question)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/public/t/{slug}", response_model=PublicQuizOut)
def get_public_quiz(slug: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    quiz = (
        db.query(Quiz)
        .options(joinedload(Quiz.questions))
        .filter(Quiz.slug == slug, Quiz.status == "published")
        .first()
    )
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    return {
        "id": quiz.id,
        "slug": quiz.slug,
        "title": quiz.title,
        "subject": quiz.subject,
        "description": quiz.description,
        "duration_minutes": quiz.duration_minutes,
        "questions": [
            {
                "id": question.id,
                "order_index": question.order_index,
                "prompt": question.prompt,
                "options": question.options,
                "marks": question.marks,
            }
            for question in quiz.questions
        ],
    }


@app.post("/api/public/t/{slug}/submit", response_model=SubmissionResult, status_code=status.HTTP_201_CREATED)
def submit_quiz(slug: str, payload: AnswerSubmission, db: Session = Depends(get_db)) -> dict[str, Any]:
    quiz = (
        db.query(Quiz)
        .options(joinedload(Quiz.questions))
        .filter(Quiz.slug == slug, Quiz.status == "published")
        .first()
    )
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")

    question_ids = {str(question.id) for question in quiz.questions}
    unknown_ids = set(payload.answers) - question_ids
    if unknown_ids:
        raise HTTPException(status_code=422, detail={"unknown_question_ids": sorted(unknown_ids)})

    score = 0
    total_marks = sum(question.marks for question in quiz.questions)
    breakdown = []
    for question in quiz.questions:
        selected = payload.answers.get(str(question.id))
        is_correct = selected == question.correct_index
        marks_awarded = question.marks if is_correct else 0
        score += marks_awarded
        breakdown.append({
            "question_id": question.id,
            "prompt": question.prompt,
            "options": question.options,
            "selected_index": selected,
            "correct_index": question.correct_index,
            "is_correct": is_correct,
            "marks_awarded": marks_awarded,
            "marks_possible": question.marks,
            "explanation": question.explanation,
        })

    attempt = Attempt(
        quiz_id=quiz.id,
        student_name=payload.student_name.strip(),
        student_email=str(payload.student_email) if payload.student_email else None,
        answers=payload.answers,
        score=score,
        total_marks=total_marks,
        time_taken_seconds=payload.time_taken_seconds,
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return {
        "attempt_id": attempt.id,
        "score": score,
        "total_marks": total_marks,
        "percentage": round(score / total_marks * 100, 2) if total_marks else 0.0,
        "breakdown": breakdown,
    }


mcp_asgi_app = mcp.streamable_http_app()
app.mount("/", mcp_asgi_app)
