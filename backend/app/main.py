"""ContactLens API (study build)."""
import json
import logging
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import config, credits, db, pipeline
from .security import encrypt, hash_api_key, new_api_key, normalize, vhash

log = logging.getLogger("contactlens")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="ContactLens (study build)")
conn = db.connect()
db.init(conn)

FIELD_COST = {"work_email": config.COST_EMAIL, "mobile": config.COST_MOBILE}
MOCK_DIR = Path(__file__).resolve().parents[2] / "mock"


# ---------- startup ----------

def _ensure_owner():
    if not config.OWNER_API_KEY:
        log.warning("OWNER_API_KEY is not set; no owner account created.")
        return
    h = hash_api_key(config.OWNER_API_KEY)
    conn.execute("INSERT INTO users (email, api_key_hash, is_owner) VALUES (?, ?, 1) "
                 "ON CONFLICT (email) DO UPDATE SET api_key_hash = excluded.api_key_hash, is_owner = 1",
                 (config.OWNER_EMAIL, h))


def _seed_demo():
    """One synthetic person, so the mock profile page shows a full reveal without any provider keys."""
    if not config.DEMO_SEED:
        return
    with db.tx(conn):
        cid = pipeline.upsert_company(conn, "example-corp", "Example Corp", "example.com")
        pid = pipeline.upsert_person(conn, "priya-sharma-demo", "Priya Sharma", cid)
        for kind, value, status, conf in (("work_email", "priya.sharma@example.com", "verified", 0.95),
                                          ("mobile", "+919800000001", "likely", 0.8)):
            v = normalize(kind, value)
            if pipeline.is_suppressed(conn, vhash(v)):
                continue
            conn.execute("INSERT OR IGNORE INTO contact_points (person_id, kind, value_enc, value_hash, status, confidence, "
                         "source, last_verified) VALUES (?, ?, ?, ?, ?, ?, 'demo_seed', datetime('now'))",
                         (pid, kind, encrypt(v), vhash(v), status, conf))


def _retention():
    conn.execute("DELETE FROM contact_points WHERE COALESCE(last_verified, created_at) < datetime('now', ?) "
                 "AND id NOT IN (SELECT contact_point_id FROM reveals WHERE contact_point_id IS NOT NULL "
                 "AND created_at > datetime('now', ?))",
                 (f"-{config.RETENTION_DAYS} days", f"-{config.RETENTION_DAYS} days"))


_ensure_owner()
_seed_demo()
_retention()


# ---------- auth ----------

def current_user(authorization: str = Header(default="")):
    key = authorization.removeprefix("Bearer ").strip()
    if not key:
        raise HTTPException(401, "Missing API key")
    user = conn.execute("SELECT * FROM users WHERE api_key_hash = ?", (hash_api_key(key),)).fetchone()
    if not user:
        raise HTTPException(401, "Invalid API key")
    return user


def owner_only(user=Depends(current_user)):
    if not user["is_owner"]:
        raise HTTPException(403, "Owner only")
    return user


# ---------- models ----------

class LookupIn(BaseModel):
    linkedin_slug: str = Field(min_length=1, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    company_name: str | None = None
    company_linkedin_slug: str | None = None
    company_domain: str | None = None


class RevealIn(BaseModel):
    person_id: int
    fields: list[str] = ["work_email"]


class FeedbackIn(BaseModel):
    contact_point_id: int
    kind: str  # bounce | wrong_number | correct


class NewUserIn(BaseModel):
    email: str
    credits: int = config.SIGNUP_CREDITS


class GrantIn(BaseModel):
    email: str
    amount: int


class OptOutIn(BaseModel):
    value: str
    kind: str = "work_email"  # work_email | mobile


# ---------- endpoints ----------

@app.get("/health")
def health():
    enabled = pipeline.providers.enabled()
    return {"ok": True, "smtp_enabled": config.SMTP_ENABLED,
            "email_providers": [p.name for p in enabled if "work_email" in p.fields],
            "phone_providers": [p.name for p in enabled if "mobile" in p.fields]}


@app.get("/v1/me")
def me(user=Depends(current_user)):
    return {"email": user["email"], "is_owner": bool(user["is_owner"]),
            "credits": "unlimited" if user["is_owner"] else credits.balance(conn, user["id"])}


@app.post("/v1/admin/users")
def create_user(body: NewUserIn, _=Depends(owner_only)):
    key = new_api_key()
    with db.tx(conn):
        cur = conn.execute("INSERT INTO users (email, api_key_hash) VALUES (?, ?)", (body.email.lower(), hash_api_key(key)))
        credits.grant(conn, cur.lastrowid, body.credits, "signup")
    return {"email": body.email.lower(), "api_key": key, "credits": body.credits, "note": "Shown once. Store it now."}


@app.post("/v1/admin/credits")
def grant_credits(body: GrantIn, _=Depends(owner_only)):
    user = conn.execute("SELECT id FROM users WHERE email = ?", (body.email.lower(),)).fetchone()
    if not user:
        raise HTTPException(404, "No such user")
    credits.grant(conn, user["id"], body.amount, "admin_grant")
    return {"email": body.email.lower(), "balance": credits.balance(conn, user["id"])}


@app.post("/v1/lookup")
def lookup(body: LookupIn, user=Depends(current_user)):
    with db.tx(conn):
        cid = pipeline.upsert_company(conn, body.company_linkedin_slug, body.company_name, body.company_domain)
        pid = pipeline.upsert_person(conn, body.linkedin_slug, body.full_name, cid)
        conn.execute("INSERT INTO lookups (user_id, person_id) VALUES (?, ?)", (user["id"], pid))
    fields = {}
    for f, cost in FIELD_COST.items():
        cp = pipeline.fresh(conn, pid, f)
        mine = conn.execute("SELECT 1 FROM reveals WHERE user_id = ? AND person_id = ? AND field = ? AND contact_point_id IS NOT NULL",
                            (user["id"], pid, f)).fetchone()
        fields[f] = {"on_file": bool(cp), "hint": cp["status"] if cp else "will search",
                     "cost": 0 if (mine or user["is_owner"]) else cost, "already_revealed": bool(mine)}
    return {"person_id": pid, "fields": fields,
            "credits": "unlimited" if user["is_owner"] else credits.balance(conn, user["id"])}


@app.post("/v1/reveal")
def reveal(body: RevealIn, user=Depends(current_user), idempotency_key: str = Header(default="")):
    if idempotency_key:
        prev = conn.execute("SELECT response FROM idempotency WHERE user_id = ? AND key = ?", (user["id"], idempotency_key)).fetchone()
        if prev:
            return json.loads(prev["response"])

    person = conn.execute("SELECT * FROM persons WHERE id = ?", (body.person_id,)).fetchone()
    if not person:
        raise HTTPException(404, "Unknown person; call /v1/lookup first")

    if not user["is_owner"]:
        today = conn.execute("SELECT COUNT(*) AS n FROM reveals WHERE user_id = ? AND created_at > datetime('now', 'start of day')",
                             (user["id"],)).fetchone()["n"]
        if today >= config.DAILY_REVEAL_CAP:
            raise HTTPException(429, "Daily reveal cap reached")

    out = {}
    for field in body.fields:
        if field not in FIELD_COST:
            out[field] = {"error": "unknown_field"}
            continue
        out[field] = _reveal_field(user, person, field)

    out["credits"] = "unlimited" if user["is_owner"] else credits.balance(conn, user["id"])
    if idempotency_key:
        conn.execute("INSERT OR IGNORE INTO idempotency (user_id, key, response) VALUES (?, ?, ?)",
                     (user["id"], idempotency_key, json.dumps(out)))
    return out


def _reveal_field(user, person, field: str) -> dict:
    pid = person["id"]
    # Free re-reveal of something this user already paid for.
    prev = conn.execute("SELECT cp.* FROM reveals r JOIN contact_points cp ON cp.id = r.contact_point_id "
                        "WHERE r.user_id = ? AND r.person_id = ? AND r.field = ? AND cp.status NOT IN ('invalid','stale') "
                        "ORDER BY r.id DESC LIMIT 1", (user["id"], pid, field)).fetchone()
    if prev:
        if pipeline.is_suppressed(conn, prev["value_hash"]):
            return {"error": "suppressed"}
        return {**pipeline.to_public(prev), "charged": 0}

    cost = FIELD_COST[field]
    ref = secrets.token_hex(8)
    try:
        with db.tx(conn):
            hold_id = credits.hold(conn, user, cost, ref)
    except credits.InsufficientCredits:
        return {"error": "insufficient_credits", "cost": cost}

    # Network calls happen outside the write lock.
    cp = pipeline.fresh(conn, pid, field)
    reason = ""
    if cp is None:
        found, reason = pipeline.enrich_email(conn, person) if field == "work_email" else pipeline.enrich_mobile(conn, person)
        cp_id = pipeline.store(conn, pid, field, found) if found else None
        cp = conn.execute("SELECT * FROM contact_points WHERE id = ?", (cp_id,)).fetchone() if cp_id else None

    with db.tx(conn):
        if cp is None or pipeline.is_suppressed(conn, cp["value_hash"]):
            credits.release(conn, hold_id)
            conn.execute("INSERT INTO reveals (user_id, person_id, field, credits) VALUES (?, ?, ?, 0)", (user["id"], pid, field))
            if cp is not None:
                return {"error": "suppressed", "charged": 0}
            return {"error": "not_found", "reason": reason or "no_match", "charged": 0}
        credits.capture(conn, hold_id)
        charged = 0 if hold_id is None else cost
        conn.execute("INSERT INTO reveals (user_id, person_id, contact_point_id, field, credits) VALUES (?, ?, ?, ?, ?)",
                     (user["id"], pid, cp["id"], field, charged))
    return {**pipeline.to_public(cp), "charged": charged}


@app.post("/v1/feedback", status_code=204)
def feedback(body: FeedbackIn, user=Depends(current_user)):
    if body.kind not in ("bounce", "wrong_number", "correct"):
        raise HTTPException(400, "kind must be bounce, wrong_number or correct")
    with db.tx(conn):
        conn.execute("INSERT INTO feedback (user_id, contact_point_id, kind) VALUES (?, ?, ?)", (user["id"], body.contact_point_id, body.kind))
        if body.kind in ("bounce", "wrong_number"):
            conn.execute("UPDATE contact_points SET status = 'invalid' WHERE id = ?", (body.contact_point_id,))


@app.post("/v1/optout", status_code=202)
def optout(body: OptOutIn):
    """Public. In production, email or text the confirmation link to the address itself.
    In this study build the link is written to the server log."""
    kind = "work_email" if body.kind != "mobile" else "mobile"
    value = normalize(kind, body.value)
    if kind == "mobile":
        value = pipeline.phone.to_e164(value) or value
    token = secrets.token_urlsafe(24)
    conn.execute("INSERT INTO optout_tokens (token, value_hash, kind) VALUES (?, ?, ?)", (token, vhash(value), kind))
    log.info("Opt-out confirmation link: /v1/optout/confirm?token=%s", token)
    return {"status": "Check your inbox or phone for a confirmation link."}


@app.get("/v1/optout/confirm")
def optout_confirm(token: str):
    row = conn.execute("SELECT * FROM optout_tokens WHERE token = ? AND created_at > datetime('now', '-1 day')", (token,)).fetchone()
    if not row:
        raise HTTPException(404, "Link expired or invalid")
    with db.tx(conn):
        conn.execute("INSERT OR IGNORE INTO suppression (value_hash, kind, reason) VALUES (?, ?, 'opt_out')", (row["value_hash"], row["kind"]))
        conn.execute("DELETE FROM contact_points WHERE value_hash = ?", (row["value_hash"],))
        conn.execute("DELETE FROM optout_tokens WHERE token = ?", (token,))
    return {"status": "Removed. This value will not be stored or shown again."}


@app.get("/mock/in/{slug}", response_class=HTMLResponse)
def mock_profile(slug: str):
    """A LinkedIn-like page with synthetic data, for developing the extension without touching LinkedIn."""
    return (MOCK_DIR / "profile.html").read_text()
