import hashlib
import hmac
import os
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from database import Base, engine, get_db
from formatting import client_display_text, inr, normalize_currency
from mcp_server import MCP_SECRET, mcp
from models import ActivityLog, ChecklistItem, Client, Notice, compute_notice_status
from schemas import (
    CALoginRequest,
    ChecklistItemCreate,
    ChecklistItemUpdate,
    ClientCreate,
    NoticeCreate,
    NoticeUpdate,
    PublicChecklistItemUpdate,
)


BASE_URL = os.getenv("BASE_URL", "").strip().rstrip("/")
BASE_DIR = Path(__file__).resolve().parent
CA_EMAIL = os.getenv("CA_EMAIL", "ca@noticedesk.in").strip()
CA_PASSWORD = os.getenv("CA_PASSWORD", "noticedesk2026")
SESSION_COOKIE = "noticedesk_session"
SESSION_MAX_AGE = 12 * 60 * 60
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
TEMPLATES.env.filters["inr"] = inr
TEMPLATES.env.filters["currency_text"] = normalize_currency


def _base_url_for_request(request: Request) -> str:
    configured_url = BASE_URL
    if configured_url and "localhost" not in configured_url.casefold() and "127.0.0.1" not in configured_url:
        return configured_url

    forwarded_host = request.headers.get("x-forwarded-host")
    host = (forwarded_host or request.headers.get("host") or request.url.netloc).split(",", 1)[0].strip()
    forwarded_proto = request.headers.get("x-forwarded-proto")
    scheme = (forwarded_proto or request.url.scheme).split(",", 1)[0].strip().casefold()
    if scheme not in {"http", "https"}:
        scheme = request.url.scheme
    return f"{scheme}://{host}".rstrip("/")


def _session_signature(payload: str) -> str:
    return hmac.new(CA_PASSWORD.encode(), payload.encode(), hashlib.sha256).hexdigest()


def _valid_session(cookie: str | None) -> bool:
    if not cookie or "." not in cookie:
        return False
    timestamp, signature = cookie.rsplit(".", 1)
    if not timestamp.isdecimal():
        return False
    issued_at = int(timestamp)
    now = int(time.time())
    return (
        issued_at <= now
        and now - issued_at <= SESSION_MAX_AGE
        and hmac.compare_digest(signature, _session_signature(timestamp))
    )


def _set_session_cookie(response: Response, request: Request) -> None:
    timestamp = str(int(time.time()))
    response.set_cookie(
        SESSION_COOKIE,
        f"{timestamp}.{_session_signature(timestamp)}",
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


def _status_for(notice: Notice) -> dict[str, int | str]:
    return compute_notice_status(notice.deadline, notice.checklist_items, notice.is_closed)


def _notice_summary(notice: Notice) -> dict[str, Any]:
    return {
        "id": notice.id,
        "notice_id": notice.id,
        "client_id": notice.client_id,
        "client_name": notice.client.name,
        "client_token": notice.client.private_link_token,
        "notice_type": notice.notice_type,
        "period": notice.period,
        "issue_summary": normalize_currency(notice.issue_summary),
        "amount": inr(notice.amount),
        "deadline": notice.deadline.isoformat(),
        "client_explanation": normalize_currency(notice.client_explanation),
        "explanation_approved": notice.explanation_approved,
        "ca_notes": normalize_currency(notice.ca_notes),
        "is_closed": notice.is_closed,
        "created_at": notice.created_at.isoformat(),
        **_status_for(notice),
    }


def _activity(db: Session, notice_id: int, actor: str, action: str) -> None:
    db.add(ActivityLog(notice_id=notice_id, actor=actor, action=action))


def _get_notice(db: Session, notice_id: int, with_client: bool = True) -> Notice:
    query = db.query(Notice).options(joinedload(Notice.checklist_items))
    if with_client:
        query = query.options(joinedload(Notice.client))
    notice = query.filter(Notice.id == notice_id).first()
    if notice is None:
        raise HTTPException(status_code=404, detail="Notice not found.")
    return notice


def _seed_demo_data(db: Session) -> None:
    if db.query(Client.id).first() is not None:
        return

    today = date.today()
    sample_data = [
        {
            "name": "Vijaya Agro Traders",
            "phone": None,
            "notice_type": "GST DRC-01",
            "period": "FY 2024-25 / Q3",
            "issue_summary": "Proposed tax liability mismatch between GSTR-1 and GSTR-3B.",
            "amount": "₹1,48,500",
            "days": 4,
            "explanation": "The variance relates to a credit note recorded in the next return period.",
            "approved": False,
            "notes": "Review sales register and prepare a response before the deadline.",
            "documents": [
                ("GSTR-1 and GSTR-3B for Q3", "pending"),
                ("Sales register for October–December", "pending"),
                ("Credit note supporting documents", "client_sent"),
                ("Relevant purchase invoices", "received"),
            ],
        },
        {
            "name": "Krishna Precision Components",
            "phone": None,
            "notice_type": "GST ASMT-10",
            "period": "FY 2024-25 / Annual",
            "issue_summary": "Annual return scrutiny query regarding input tax credit reconciliation.",
            "amount": "₹82,300",
            "days": 12,
            "explanation": "The reconciliation is being prepared from the purchase ledger and filed returns.",
            "approved": False,
            "notes": "Check the ITC reconciliation against the annual return.",
            "documents": [
                ("GSTR-9 and GSTR-9C working papers", "received"),
                ("Purchase ledger for FY 2024-25", "pending"),
                ("ITC reconciliation statement", "received"),
                ("Vendor credit note list", "received"),
            ],
        },
        {
            "name": "Godavari Cold Storage Pvt Ltd",
            "phone": None,
            "notice_type": "Income Tax 143(1)",
            "period": "AY 2025-26",
            "issue_summary": "Intimation proposes an adjustment to the reported tax credit.",
            "amount": "₹24,750",
            "days": 24,
            "explanation": "The proposed adjustment is being compared with the tax credit statement.",
            "approved": False,
            "notes": "All supporting documents received; review intimation and reconcile.",
            "documents": [
                ("Income tax return acknowledgement", "received"),
                ("Form 26AS and AIS", "received"),
                ("Tax payment challans", "received"),
                ("Adjustment working paper", "received"),
            ],
        },
    ]

    for data in sample_data:
        client = Client(name=data["name"], phone=data["phone"])
        notice = Notice(
            client=client,
            notice_type=data["notice_type"],
            period=data["period"],
            issue_summary=data["issue_summary"],
            amount=data["amount"],
            deadline=date.fromordinal(today.toordinal() + data["days"]),
            client_explanation=data["explanation"],
            explanation_approved=data["approved"],
            ca_notes=data["notes"],
        )
        notice.checklist_items = [
            ChecklistItem(description=description, status=item_status)
            for description, item_status in data["documents"]
        ]
        notice.activity_log.append(ActivityLog(actor="CA", action="Demo notice created"))
        db.add(notice)
    db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with Session(engine) as db:
        _seed_demo_data(db)
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="NoticeDesk", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def protect_ca_routes(request: Request, call_next):
    path = request.url.path
    public = (
        path in {"/health", "/login", "/api/login", "/logout", "/api/logout", "/openapi.json", "/docs", "/redoc"}
        or path == "/static"
        or path.startswith("/static/")
        or path.startswith("/c/")
        or path.startswith("/api/public/c/")
        or path == f"/mcp/{MCP_SECRET}"
        or path.startswith(f"/mcp/{MCP_SECRET}/")
    )
    if not public and not _valid_session(request.cookies.get(SESSION_COOKIE)):
        if path.startswith("/api/"):
            return JSONResponse(status_code=401, content={"detail": "CA login required."})
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    return await call_next(request)


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request):
    return TEMPLATES.TemplateResponse(request=request, name="login.html", context={"error": None})


async def _login_values(request: Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        return await request.json()
    body = (await request.body()).decode("utf-8")
    return {key: values[-1] for key, values in parse_qs(body).items()}


def _valid_ca_credentials(payload: CALoginRequest) -> bool:
    email_matches = hmac.compare_digest(payload.email.encode("utf-8"), CA_EMAIL.casefold().encode("utf-8"))
    password_matches = hmac.compare_digest(payload.password.encode("utf-8"), CA_PASSWORD.encode("utf-8"))
    return email_matches and password_matches


@app.post("/api/login")
async def api_login(request: Request, payload: CALoginRequest):
    if not _valid_ca_credentials(payload):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    response = JSONResponse({"authenticated": True})
    _set_session_cookie(response, request)
    return response


@app.post("/login", include_in_schema=False)
async def form_login(request: Request):
    values = await _login_values(request)
    payload = CALoginRequest(
        email=str(values.get("email", "")),
        password=str(values.get("password", "")),
    )
    if not _valid_ca_credentials(payload):
        return TEMPLATES.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Invalid email or password."},
            status_code=401,
        )
    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    _set_session_cookie(response, request)
    return response


@app.post("/logout", include_in_schema=False)
def form_logout():
    response = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.post("/api/logout")
def api_logout():
    response = JSONResponse({"authenticated": False})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard(request: Request, db: Session = Depends(get_db)):
    base_url = _base_url_for_request(request)
    notices = (
        db.query(Notice)
        .options(joinedload(Notice.client), joinedload(Notice.checklist_items))
        .order_by(Notice.deadline.asc(), Notice.id.asc())
        .all()
    )
    notice_summaries = [_notice_summary(notice) for notice in notices]
    status_order = {"RED": 0, "AMBER": 1, "GREEN": 2, "CLOSED": 3}
    notice_summaries.sort(key=lambda item: (status_order[item["status"]], item["days_left"], item["notice_id"]))
    open_notices = [item for item in notice_summaries if item["status"] != "CLOSED"]
    clients = db.query(Client).order_by(Client.name.asc()).all()
    return TEMPLATES.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "notices": notice_summaries,
            "open_notice_count": len(open_notices),
            "urgent_notice_count": sum(item["status"] == "RED" for item in open_notices),
            "pending_document_count": sum(item["pending_docs"] for item in open_notices),
            "clients": clients,
            "base_url": base_url,
            "mcp_endpoint": f"{base_url}/mcp/{MCP_SECRET}",
        },
    )


@app.get("/cases/{notice_id}", response_class=HTMLResponse, include_in_schema=False)
def case_page(request: Request, notice_id: int, db: Session = Depends(get_db)):
    notice = _get_notice(db, notice_id)
    base_url = _base_url_for_request(request)
    return TEMPLATES.TemplateResponse(
        request=request,
        name="case.html",
        context={
            "notice": _notice_summary(notice),
            "checklist_items": notice.checklist_items,
            "activity_log": sorted(notice.activity_log, key=lambda entry: entry.created_at)[-50:],
            "client_url": f"{base_url}/c/{notice.client.private_link_token}",
            "client_last_opened_at": (
                notice.client.last_opened_at.strftime("%d %b %Y, %I:%M %p")
                if notice.client.last_opened_at
                else None
            ),
        },
    )


@app.get("/clients/new", response_class=HTMLResponse, include_in_schema=False)
def new_client_page(request: Request):
    return TEMPLATES.TemplateResponse(request=request, name="client_new.html", context={})


@app.get("/notices/new", response_class=HTMLResponse, include_in_schema=False)
def new_notice_page(request: Request, db: Session = Depends(get_db)):
    clients = db.query(Client).order_by(Client.name.asc()).all()
    return TEMPLATES.TemplateResponse(request=request, name="notice_new.html", context={"clients": clients})


@app.get("/api/clients")
def list_clients(request: Request, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    clients = db.query(Client).order_by(Client.name.asc()).all()
    base_url = _base_url_for_request(request)
    return [
        {
            "id": client.id,
            "name": client.name,
            "phone": client.phone,
            "client_url": f"{base_url}/c/{client.private_link_token}",
            "created_at": client.created_at.isoformat(),
        }
        for client in clients
    ]


@app.post("/api/clients", status_code=status.HTTP_201_CREATED)
def create_client(request: Request, payload: ClientCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    client = Client(name=payload.name, phone=payload.phone.strip() if payload.phone else None)
    db.add(client)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A client with this name already exists.") from exc
    db.refresh(client)
    base_url = _base_url_for_request(request)
    return {
        "id": client.id,
        "name": client.name,
        "phone": client.phone,
        "private_link_token": client.private_link_token,
        "client_url": f"{base_url}/c/{client.private_link_token}",
    }


@app.get("/api/notices")
def list_notices(only_open: bool = False, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    query = (
        db.query(Notice)
        .options(joinedload(Notice.client), joinedload(Notice.checklist_items))
        .order_by(Notice.deadline.asc(), Notice.id.asc())
    )
    if only_open:
        query = query.filter(Notice.is_closed.is_(False))
    return [_notice_summary(notice) for notice in query.all()]


@app.get("/api/notices/{notice_id}")
def get_notice(notice_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    notice = _get_notice(db, notice_id)
    result = _notice_summary(notice)
    result["checklist_items"] = [
        {
            "id": item.id,
            "description": item.description,
            "status": item.status,
            "client_note": item.client_note,
            "updated_by": item.updated_by,
            "updated_at": item.updated_at.isoformat(),
        }
        for item in notice.checklist_items
    ]
    result["activity_log"] = [
        {"actor": entry.actor, "action": entry.action, "created_at": entry.created_at.isoformat()}
        for entry in sorted(notice.activity_log, key=lambda item: item.created_at, reverse=True)[:10]
    ]
    return result


@app.post("/api/notices", status_code=status.HTTP_201_CREATED)
def create_notice(payload: NoticeCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    client = db.get(Client, payload.client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    notice = Notice(
        client=client,
        notice_type=payload.notice_type.strip(),
        period=payload.period.strip(),
        issue_summary=normalize_currency(payload.issue_summary.strip()),
        amount=inr(payload.amount) if payload.amount and payload.amount.strip() else None,
        deadline=payload.deadline,
        client_explanation=normalize_currency(payload.client_explanation),
        ca_notes=normalize_currency(payload.ca_notes),
    )
    for description in payload.required_documents:
        if not description.strip():
            raise HTTPException(status_code=422, detail="Document descriptions must not be blank.")
        notice.checklist_items.append(ChecklistItem(description=normalize_currency(description.strip())))
    db.add(notice)
    db.flush()
    _activity(db, notice.id, "CA", "Created notice")
    db.commit()
    return _notice_summary(_get_notice(db, notice.id))


@app.patch("/api/notices/{notice_id}")
@app.put("/api/notices/{notice_id}")
def update_notice(notice_id: int, payload: NoticeUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    notice = _get_notice(db, notice_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one notice field must be provided.")
    for field, value in changes.items():
        if value is None and field != "amount":
            continue
        if field == "amount":
            value = inr(value) if value and value.strip() else None
        elif isinstance(value, str):
            value = normalize_currency(value)
        setattr(notice, field, value)
    _activity(db, notice.id, "CA", "Updated notice details")
    db.commit()
    return _notice_summary(_get_notice(db, notice.id))


@app.post("/api/notices/{notice_id}/items", status_code=status.HTTP_201_CREATED)
def add_checklist_item(
    notice_id: int, payload: ChecklistItemCreate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    notice = db.get(Notice, notice_id)
    if notice is None:
        raise HTTPException(status_code=404, detail="Notice not found.")
    description = normalize_currency(payload.description.strip())
    item = ChecklistItem(notice_id=notice_id, description=description)
    db.add(item)
    _activity(db, notice_id, "CA", f"Added document: {description}")
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "notice_id": item.notice_id,
        "description": item.description,
        "status": item.status,
        "client_note": item.client_note,
        "updated_by": item.updated_by,
    }


@app.patch("/api/checklist-items/{item_id}")
def update_checklist_item(
    item_id: int, payload: ChecklistItemUpdate, db: Session = Depends(get_db)
) -> dict[str, Any]:
    item = db.get(ChecklistItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Checklist item not found.")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one checklist field must be provided.")
    for field, value in changes.items():
        if value is not None:
            if isinstance(value, str):
                value = normalize_currency(value)
            setattr(item, field, value)
    item.updated_by = "CA"
    _activity(db, item.notice_id, "CA", f"Updated document: {item.description} ({item.status})")
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "notice_id": item.notice_id,
        "description": item.description,
        "status": item.status,
        "client_note": item.client_note,
        "updated_by": item.updated_by,
        "updated_at": item.updated_at.isoformat(),
    }


def _client_by_token(db: Session, token: str) -> Client:
    client = db.query(Client).filter(Client.private_link_token == token).first()
    if client is None:
        raise HTTPException(status_code=404, detail="Client portal not found.")
    return client


@app.get("/c/{token}", response_class=HTMLResponse, include_in_schema=False)
def client_portal(request: Request, token: str, db: Session = Depends(get_db)):
    client = _client_by_token(db, token)
    client.last_opened_at = datetime.now(timezone.utc)
    notices = (
        db.query(Notice)
        .options(joinedload(Notice.checklist_items))
        .filter(Notice.client_id == client.id)
        .order_by(Notice.deadline.asc(), Notice.id.asc())
        .all()
    )
    for notice in notices:
        _activity(db, notice.id, "Client", "Client opened portal")
    db.commit()

    return TEMPLATES.TemplateResponse(
        request=request,
        name="client.html",
        context={"client": client, "client_token": token},
    )


@app.get("/api/public/c/{token}/notices")
def get_public_notices(token: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    client = _client_by_token(db, token)
    notices = (
        db.query(Notice)
        .options(joinedload(Notice.checklist_items))
        .filter(Notice.client_id == client.id)
        .order_by(Notice.deadline.asc(), Notice.id.asc())
        .all()
    )
    return [
        {
            "id": notice.id,
            "notice_type": notice.notice_type,
            "period": notice.period,
            "issue_summary": client_display_text(notice.issue_summary),
            "amount": inr(notice.amount),
            "deadline": notice.deadline.isoformat(),
            "notice_date": notice.created_at.date().isoformat(),
            "client_explanation": (
                client_display_text(notice.client_explanation) if notice.explanation_approved else None
            ),
            "explanation_approved": notice.explanation_approved,
            **_status_for(notice),
            "checklist_items": [
                {
                    "id": item.id,
                    "description": normalize_currency(item.description),
                    "status": item.status,
                    "client_note": normalize_currency(item.client_note),
                }
                for item in notice.checklist_items
            ],
        }
        for notice in notices
    ]


@app.post("/api/public/c/{token}/items/{item_id}")
def client_update_item(
    token: str,
    item_id: int,
    payload: PublicChecklistItemUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    client = _client_by_token(db, token)
    item = db.get(ChecklistItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Checklist item not found.")
    notice = db.get(Notice, item.notice_id)
    if notice is None or notice.client_id != client.id:
        raise HTTPException(status_code=404, detail="Checklist item not found.")
    item.status = payload.status
    item.client_note = normalize_currency(payload.client_note.strip())
    item.updated_by = "Client"
    _activity(db, notice.id, "Client", f"Marked document sent: {item.description}")
    db.commit()
    db.refresh(item)
    return {"id": item.id, "status": item.status, "client_note": item.client_note}


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

mcp_asgi_app = mcp.streamable_http_app()
app.mount("/", mcp_asgi_app)
