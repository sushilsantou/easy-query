"""FastAPI app: chat + lead API for the widget, admin API for the owner's dashboard, static pages."""

from __future__ import annotations

import logging
import secrets
import time
from collections import defaultdict, deque

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from .config import DEFAULT_ADMIN_PASSWORD, ROOT, Settings, load_business
from .db import LEAD_STATUSES, Database
from .knowledge import KnowledgeBase
from .responder import Responder

log = logging.getLogger("easy-query")
STATIC = ROOT / "static"
PUBLIC_BUSINESS_KEYS = ("name", "tagline", "assistant_name", "greeting", "quick_replies", "brand",
                        "contact", "lead_interests")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    conversation_id: str | None = Field(default=None, max_length=64)

    @field_validator("message")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message is empty")
        return v.strip()


class LeadIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    interest: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=1000)
    conversation_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def reachable(self) -> "LeadIn":
        self.email = (self.email or "").strip() or None
        self.phone = (self.phone or "").strip() or None
        if not self.email and not self.phone:
            raise ValueError("Please give an email or a phone number so the team can reach you.")
        if self.email and ("@" not in self.email or "." not in self.email.split("@")[-1]):
            raise ValueError("That email address doesn't look right.")
        return self


class StatusIn(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def known(cls, v: str) -> str:
        if v not in LEAD_STATUSES:
            raise ValueError(f"status must be one of {', '.join(LEAD_STATUSES)}")
        return v


class RateLimiter:
    """Per-IP sliding window, so one visitor can't burn the Gemini free-tier quota."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now, q = time.monotonic(), self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(429, "You're sending messages quickly. Please wait a moment and try again.")
        q.append(now)


def create_app(settings: Settings | None = None, responder: Responder | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    business = load_business(settings.business_dir)
    if responder is None:
        kb = KnowledgeBase.from_dir(settings.business_dir / "knowledge", business.get("search_stopwords"))
        responder = Responder(business, kb, settings.gemini_api_key, settings.gemini_model)
    db = Database(settings.db_path)
    limiter = RateLimiter(settings.chat_rate_per_min)

    if settings.admin_password == DEFAULT_ADMIN_PASSWORD:
        log.warning("ADMIN_PASSWORD is the demo default; set your own before deploying.")
    log.warning("Assistant mode: %s", "Gemini (%s)" % settings.gemini_model if responder.mode == "ai"
                else "offline (no GEMINI_API_KEY: answers come straight from the knowledge base)")

    app = FastAPI(title="easy-query", version="0.1.0")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=["GET", "POST", "PATCH"], allow_headers=["*"])

    def require_admin(x_admin_key: str = Header(default="")) -> None:
        if not secrets.compare_digest(x_admin_key, settings.admin_password):
            raise HTTPException(401, "Wrong admin password.")

    # --- public: used by the chat widget -----------------------------------
    @app.get("/api/config")
    def public_config() -> dict:
        return {**{k: business.get(k) for k in PUBLIC_BUSINESS_KEYS}, "mode": responder.mode,
                # Lets the login page show the demo password hint only while it is still the default.
                "demo_admin": settings.admin_password == DEFAULT_ADMIN_PASSWORD}

    @app.post("/api/chat")
    def chat(body: ChatIn, request: Request) -> dict:
        limiter.check(request.client.host if request.client else "unknown")
        cid = db.ensure_conversation(body.conversation_id)
        history = db.history(cid)
        db.add_message(cid, "user", body.message)
        reply = responder.reply(body.message, history)
        db.add_message(cid, "assistant", reply.answer, answered=reply.answered, mode=reply.mode)
        return {"conversation_id": cid, **reply.__dict__}

    @app.post("/api/leads", status_code=201)
    def create_lead(body: LeadIn) -> dict:
        lead_id = db.add_lead(conversation_id=body.conversation_id, name=body.name.strip(), email=body.email,
                              phone=body.phone, interest=body.interest, note=body.note)
        first = body.name.strip().split()[0]
        return {"id": lead_id, "message": f"Thanks {first}! The {business['name']} team will be in touch soon."}

    # --- admin: the owner's dashboard --------------------------------------
    @app.get("/api/admin/overview", dependencies=[Depends(require_admin)])
    def overview() -> dict:
        return {
            "business": business["name"],
            "mode": responder.mode,
            "stats": db.stats(),
            "leads": db.leads(),
            "unanswered": db.unanswered(),
            "conversations": db.recent_conversations(),
        }

    @app.get("/api/admin/conversations/{cid}", dependencies=[Depends(require_admin)])
    def conversation(cid: str) -> dict:
        msgs = db.history(cid)
        if not msgs:
            raise HTTPException(404, "No such conversation.")
        return {"id": cid, "messages": msgs}

    @app.patch("/api/admin/leads/{lead_id}", dependencies=[Depends(require_admin)])
    def update_lead(lead_id: int, body: StatusIn) -> dict:
        if not db.set_lead_status(lead_id, body.status):
            raise HTTPException(404, "No such lead.")
        return {"id": lead_id, "status": body.status}

    # --- pages --------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")

    @app.get("/admin", include_in_schema=False)
    def admin() -> FileResponse:
        return FileResponse(STATIC / "admin.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.state.db = db
    return app
