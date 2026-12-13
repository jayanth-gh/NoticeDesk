import os
import re
from datetime import date
from typing import Annotated, Any
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import SessionLocal
from formatting import inr, normalize_currency
from models import ActivityLog, ChecklistItem, Client, Notice, compute_notice_status


BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
MCP_SECRET = os.getenv("MCP_SECRET", "nd_secret_demo_2026")


def transport_security() -> TransportSecuritySettings:
    configured_hosts = [host.strip() for host in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if host.strip()]
    if not configured_hosts:
        hostname = urlparse(BASE_URL).hostname or "localhost"
        configured_hosts = [hostname, f"{hostname}:*", "localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    return TransportSecuritySettings(allowed_hosts=configured_hosts, allowed_origins=["*"])


mcp = FastMCP(
    "NoticeDesk",
    stateless_http=True,
    json_response=True,
    streamable_http_path=f"/mcp/{MCP_SECRET}",
    transport_security=transport_security(),
)


def _client_url(client: Client) -> str:
    return f"{BASE_URL}/c/{client.private_link_token}"


def _case_url(notice_id: int) -> str:
    return f"{BASE_URL}/cases/{notice_id}"


def _parse_deadline(value: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("deadline must use YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("deadline must use YYYY-MM-DD.") from exc


def _notice_summary(notice: Notice) -> dict[str, Any]:
    status_data = compute_notice_status(notice.deadline, notice.checklist_items, notice.is_closed)
    return {
        "notice_id": notice.id,
        "client_name": notice.client.name,
        "notice_type": notice.notice_type,
        "period": notice.period,
        "amount": inr(notice.amount),
        "deadline": notice.deadline.isoformat(),
        **status_data,
    }


def _get_notice(db: Session, notice_id: int) -> Notice:
    notice = db.get(Notice, notice_id)
    if notice is None:
        raise ValueError(f"Notice {notice_id} does not exist.")
    return notice


@mcp.tool()
def create_notice(
    client_name: str,
    notice_type: str,
    period: str,
    issue_summary: Annotated[
        str, Field(description="Client-safe summary. Do not include internal remarks or CA instructions.")
    ],
    amount_inr: Annotated[
        int, Field(description="Plain integer amount, for example 236400, with no symbols or commas.")
    ],
    deadline: Annotated[str, Field(description="Date in YYYY-MM-DD format.")],
    client_explanation: Annotated[
        str, Field(description="Client-safe explanation; do not include internal remarks or CA instructions.")
    ],
    required_documents: Annotated[
        list[str], Field(description="Client-facing document descriptions.")
    ],
    client_phone: str = "",
    ca_notes: Annotated[
        str, Field(description="Internal CA-only notes. Never shown to the client.")
    ] = "",
) -> dict[str, Any]:
    """Create a tax or GST notice and its client document checklist.

    Always write money with the ₹ symbol, for example ₹2,36,400. Never write Rs., Rs or INR.
    amount_inr must be a plain integer such as 236400, with no symbols or commas.
    Dates must be YYYY-MM-DD.
    issue_summary and client_explanation are shown directly to the client. Keep them client-safe:
    no internal remarks, no uncertainty notes, no instructions to the CA. Put anything the CA
    should double-check (missing details, assumptions, a deadline falling on a weekend or holiday,
    an unclear notice type) ONLY in ca_notes. ca_notes is never shown to the client.
    """
    for field_name, value in (
        ("client_name", client_name),
        ("notice_type", notice_type),
        ("period", period),
        ("issue_summary", issue_summary),
    ):
        if not value.strip():
            raise ValueError(f"{field_name} must not be blank.")
    parsed_deadline = _parse_deadline(deadline)

    with SessionLocal() as db:
        client = db.query(Client).filter(func.lower(Client.name) == client_name.strip().lower()).first()
        if client is None:
            client = Client(name=client_name.strip(), phone=client_phone.strip() or None)
            db.add(client)
            db.flush()
        elif client_phone.strip() and not client.phone:
            client.phone = client_phone.strip()

        notice = Notice(
            client=client,
            notice_type=notice_type.strip(),
            period=period.strip(),
            issue_summary=normalize_currency(issue_summary.strip()),
            amount=inr(amount_inr),
            deadline=parsed_deadline,
            client_explanation=normalize_currency(client_explanation.strip()),
            explanation_approved=False,
            ca_notes=normalize_currency(ca_notes.strip()),
        )
        notice.checklist_items = []
        for description in required_documents:
            if not description.strip():
                raise ValueError("Document descriptions must not be blank.")
            notice.checklist_items.append(
                ChecklistItem(description=normalize_currency(description.strip()))
            )
        notice.activity_log.append(ActivityLog(actor="Claude (MCP)", action="Created notice via Claude MCP"))
        db.add(notice)
        db.commit()
        db.refresh(notice)
        status_data = compute_notice_status(notice.deadline, notice.checklist_items, notice.is_closed)
        return {
            "notice_id": notice.id,
            "client_name": client.name,
            "amount": inr(notice.amount),
            "computed_status": status_data["status"],
            "status_reason": status_data["status_reason"],
            "case_url": _case_url(notice.id),
            "client_url": _client_url(client),
        }


@mcp.tool()
def list_notices(only_open: bool = True) -> list[dict[str, Any]]:
    """List notices by deadline, with computed urgency and document progress."""
    with SessionLocal() as db:
        query = db.query(Notice).join(Client).order_by(Notice.deadline.asc(), Notice.id.asc())
        if only_open:
            query = query.filter(Notice.is_closed.is_(False))
        return [_notice_summary(notice) for notice in query.all()]


@mcp.tool()
def get_notice(notice_id: int) -> dict[str, Any]:
    """Get full notice details, checklist progress, and recent activity."""
    with SessionLocal() as db:
        notice = _get_notice(db, notice_id)
        return {
            **_notice_summary(notice),
            "issue_summary": normalize_currency(notice.issue_summary),
            "amount": inr(notice.amount),
            "client_explanation": normalize_currency(notice.client_explanation),
            "explanation_approved": notice.explanation_approved,
            "ca_notes": normalize_currency(notice.ca_notes),
            "is_closed": notice.is_closed,
            "client_last_opened_at": notice.client.last_opened_at.isoformat()
            if notice.client.last_opened_at
            else None,
            "client_url": _client_url(notice.client),
            "checklist_items": [
                {
                    "item_id": item.id,
                    "description": normalize_currency(item.description),
                    "status": item.status,
                    "client_note": normalize_currency(item.client_note),
                    "updated_by": item.updated_by,
                }
                for item in notice.checklist_items
            ],
            "activity_log": [
                {
                    "actor": entry.actor,
                    "action": entry.action,
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in sorted(notice.activity_log, key=lambda entry: entry.created_at, reverse=True)[:10]
            ],
        }


@mcp.tool()
def update_notice(
    notice_id: int,
    deadline: Annotated[str | None, Field(description="Date in YYYY-MM-DD format.")] = None,
    ca_notes: Annotated[
        str | None, Field(description="Internal CA-only notes. Never shown to the client.")
    ] = None,
    add_documents: Annotated[
        list[str] | None, Field(description="Client-facing document descriptions.")
    ] = None,
    update_items: Annotated[
        list[dict[str, Any]] | None, Field(description="Existing checklist item updates.")
    ] = None,
    amount_inr: Annotated[
        int | None, Field(description="Plain integer amount, for example 236400, with no symbols or commas.")
    ] = None,
) -> dict[str, Any]:
    """Update notice details or checklist items, then return its current status.

    Always write money with the ₹ symbol, for example ₹2,36,400. Never write Rs., Rs or INR.
    amount_inr must be a plain integer such as 236400, with no symbols or commas.
    Dates must be YYYY-MM-DD.
    issue_summary and client_explanation are shown directly to the client. Keep them client-safe:
    no internal remarks, no uncertainty notes, no instructions to the CA. Put anything the CA
    should double-check (missing details, assumptions, a deadline falling on a weekend or holiday,
    an unclear notice type) ONLY in ca_notes. ca_notes is never shown to the client.
    """
    parsed_deadline = None
    if deadline is not None:
        parsed_deadline = _parse_deadline(deadline)

    with SessionLocal() as db:
        notice = _get_notice(db, notice_id)
        if parsed_deadline is not None:
            notice.deadline = parsed_deadline
        if ca_notes is not None:
            notice.ca_notes = normalize_currency(ca_notes)
        if amount_inr is not None:
            notice.amount = inr(amount_inr)
        for description in add_documents or []:
            if not description.strip():
                raise ValueError("Document descriptions must not be blank.")
            notice.checklist_items.append(
                ChecklistItem(description=normalize_currency(description.strip()))
            )

        for update in update_items or []:
            item_id = update.get("item_id")
            item = next((candidate for candidate in notice.checklist_items if candidate.id == item_id), None)
            if item is None:
                raise ValueError(f"Checklist item {item_id} does not belong to notice {notice_id}.")
            if "status" in update:
                if update["status"] not in {"pending", "client_sent", "received"}:
                    raise ValueError("Checklist status must be pending, client_sent, or received.")
                item.status = update["status"]
            if "description" in update:
                description = update["description"]
                if not isinstance(description, str) or not description.strip():
                    raise ValueError("Document descriptions must not be blank.")
                item.description = normalize_currency(description.strip())
            item.updated_by = "Claude (MCP)"

        notice.activity_log.append(ActivityLog(actor="Claude (MCP)", action="Updated notice via Claude MCP"))
        db.commit()
        db.refresh(notice)
        return _notice_summary(notice)
