"""Identity resolution, caching, suppression and the per-field enrichment waterfall."""
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from . import config
from .enrich import email_engine, phone, providers
from .enrich.names import split_name
from .enrich.scoring import Evidence, confidence, label
from .security import decrypt, encrypt, normalize, vhash


@dataclass
class Found:
    value: str
    status: str
    confidence: float
    source: str


# ---------- identity ----------

def upsert_company(conn, linkedin_slug: str | None, name: str | None, domain: str | None) -> int | None:
    if not (linkedin_slug or name):
        return None
    key = linkedin_slug or f"name:{(name or '').lower()}"
    row = conn.execute("SELECT id, domain FROM companies WHERE linkedin_slug = ?", (key,)).fetchone()
    if row:
        if domain and domain != row["domain"]:
            conn.execute("UPDATE companies SET domain = ?, catch_all = NULL WHERE id = ?", (domain.lower(), row["id"]))
        return row["id"]
    cur = conn.execute("INSERT INTO companies (linkedin_slug, name, domain) VALUES (?, ?, ?)",
                       (key, name, domain.lower() if domain else None))
    return cur.lastrowid


def upsert_person(conn, slug: str, full_name: str, company_id: int | None) -> int:
    first, last = split_name(full_name)
    row = conn.execute("SELECT id, company_id FROM persons WHERE linkedin_slug = ?", (slug,)).fetchone()
    if row is None:
        cur = conn.execute("INSERT INTO persons (linkedin_slug, first, last, full_name, company_id) VALUES (?, ?, ?, ?, ?)",
                           (slug, first, last, full_name, company_id))
        return cur.lastrowid
    if company_id and row["company_id"] and company_id != row["company_id"]:
        # Job change: the old work email is dead. Mobiles usually survive, so they stay.
        conn.execute("UPDATE contact_points SET status = 'stale' WHERE person_id = ? AND kind = 'work_email'", (row["id"],))
    conn.execute("UPDATE persons SET first = ?, last = ?, full_name = ?, company_id = COALESCE(?, company_id), "
                 "seen_at = datetime('now') WHERE id = ?", (first, last, full_name, company_id, row["id"]))
    return row["id"]


_SUFFIX = re.compile(r"\b(pvt|private|ltd|limited|inc|llc|llp|corp|corporation|co|company|group|solutions|"
                     r"technologies|technology|tech|labs|software|services|systems|global|india|the)\b\.?", re.I)
_TLDS = ("com", "in", "io", "ai", "co")


def guess_domain(company: str) -> str | None:
    """'Google' -> google.com, 'HireSense.AI Group' -> hiresense.ai, 'Juspay' -> first of juspay.{com,in,io,ai,co}
    that receives mail. A guess: the confidence of any email built on it is lowered."""
    c = (company or "").strip().lower()
    if not c:
        return None
    m = re.search(r"\b([a-z0-9-]+\.(?:ai|io|com|in|co|tech|app|dev|org))\b", c)
    if m and email_engine.mx_hosts(m.group(1)):
        return m.group(1)
    stems = []
    for stem in (re.sub(r"[^a-z0-9]", "", _SUFFIX.sub(" ", c)), re.sub(r"[^a-z0-9]", "", c)):
        if stem and stem not in stems:
            stems.append(stem)
    for stem in stems:
        for tld in _TLDS:
            if email_engine.mx_hosts(f"{stem}.{tld}"):
                return f"{stem}.{tld}"
    return None


def company_domain(conn, person_id: int) -> tuple[str | None, str | None, int | None, str]:
    """Returns (domain, company name, company id, how) with how in: given, provider, guessed, none."""
    row = conn.execute("SELECT c.id, c.name, c.domain FROM persons p LEFT JOIN companies c ON c.id = p.company_id WHERE p.id = ?",
                       (person_id,)).fetchone()
    if not row or row["id"] is None:
        return None, None, None, "none"
    if row["domain"]:
        return row["domain"], row["name"], row["id"], "given"
    how, domain = "none", None
    if row["name"]:
        domain = providers.resolve_domain(conn, row["name"])
        how = "provider" if domain else how
        if not domain:
            domain = guess_domain(row["name"])
            how = "guessed" if domain else how
    if domain and how == "provider":
        conn.execute("UPDATE companies SET domain = ? WHERE id = ?", (domain, row["id"]))
    return domain, row["name"], row["id"], how


# ---------- suppression & cache ----------

def is_suppressed(conn, value_hash: str) -> bool:
    return conn.execute("SELECT 1 FROM suppression WHERE value_hash = ?", (value_hash,)).fetchone() is not None


def fresh(conn, person_id: int, kind: str) -> sqlite3.Row | None:
    days = config.EMAIL_FRESH_DAYS if kind == "work_email" else config.MOBILE_FRESH_DAYS
    return conn.execute(
        "SELECT * FROM contact_points WHERE person_id = ? AND kind = ? AND status NOT IN ('invalid', 'stale') "
        "AND COALESCE(last_verified, created_at) > datetime('now', ?) ORDER BY confidence DESC LIMIT 1",
        (person_id, kind, f"-{days} days")).fetchone()


def store(conn, person_id: int, kind: str, f: Found) -> int | None:
    value = normalize(kind, f.value)
    h = vhash(value)
    if is_suppressed(conn, h):
        return None
    conn.execute(
        "INSERT INTO contact_points (person_id, kind, value_enc, value_hash, status, confidence, source, last_verified) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now')) "
        "ON CONFLICT (person_id, kind, value_hash) DO UPDATE SET status = excluded.status, "
        "confidence = excluded.confidence, source = excluded.source, last_verified = excluded.last_verified",
        (person_id, kind, encrypt(value), h, f.status, f.confidence, f.source))
    return conn.execute("SELECT id FROM contact_points WHERE person_id = ? AND kind = ? AND value_hash = ?",
                        (person_id, kind, h)).fetchone()["id"]


def to_public(cp: sqlite3.Row) -> dict:
    return {"contact_point_id": cp["id"], "value": decrypt(cp["value_enc"]), "status": cp["status"],
            "confidence": cp["confidence"], "source": cp["source"], "last_verified": cp["last_verified"]}


# ---------- enrichment ----------

def enrich_email(conn, person: sqlite3.Row) -> tuple[Found | None, str]:
    """Returns (found, reason). reason explains a miss: no_company, no_domain, no_match."""
    domain, company, _, how = company_domain(conn, person["id"])
    first, last = person["first"], person["last"]
    if not company and not domain:
        return None, "no_company"
    domain_factor = 0.5 if how == "guessed" else 1.0  # a guessed domain halves our trust in the result

    own = email_engine.find(conn, first, last, domain) if domain else None
    if own and own.smtp_verified:
        return Found(own.value, "verified", confidence([], smtp_verified_recently=True), "pattern+smtp"), ""

    for p in providers.ordered(conn, "work_email"):
        hit = p.find_email(first, last, domain or "", company or "")
        providers.log_call(conn, p, "work_email", bool(hit))
        if not hit:
            continue
        ev = [Evidence(0.95 if hit.verified else hit.reliability, 0)]
        if own and own.value == hit.value:
            ev.append(Evidence(own.pattern_p * 0.6, 0))  # independent agreement raises confidence
        conf = confidence(ev, catch_all=bool(own and own.catch_all))
        if domain and hit.value.endswith("@" + domain):
            pat = email_engine.detect_pattern(hit.value.split("@")[0], first, last)
            if pat and hit.verified:
                email_engine.learn(conn, domain, pat)
        return Found(hit.value, label(conf), conf, hit.source), ""

    if own:
        conf = confidence([Evidence(own.pattern_p * 0.6 * domain_factor, 0)], catch_all=own.catch_all)
        src = "pattern" + ("+guessed_domain" if how == "guessed" else "")
        return Found(own.value, "catch_all" if own.catch_all else "guessed", conf, src), ""
    if not domain:
        return None, "no_domain"
    return None, "no_match"


def enrich_mobile(conn, person: sqlite3.Row) -> tuple[Found | None, str]:
    """Licensed providers only; phone numbers are never guessed. reason: no_phone_provider, no_match."""
    sources = providers.ordered(conn, "mobile")
    if not sources:
        return None, "no_phone_provider"
    domain, company, _, _ = company_domain(conn, person["id"])
    for p in sources:
        hit = p.find_mobile(person["first"], person["last"], domain or "", company or "", person["linkedin_slug"])
        providers.log_call(conn, p, "mobile", bool(hit))
        if not hit:
            continue
        e164 = phone.to_e164(hit.value)
        if not e164 or not phone.is_mobile(e164):
            continue
        conf = confidence([Evidence(hit.reliability, 0)])
        return Found(e164, label(conf), conf, hit.source), ""
    return None, "no_match"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
