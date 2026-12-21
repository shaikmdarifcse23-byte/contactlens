"""Work-email engine: domain profile -> pattern candidates -> MX / catch-all / SMTP RCPT check.

No email is ever sent: the SMTP session ends with QUIT before DATA.
"""
import secrets
import smtplib
import sqlite3
from dataclasses import dataclass

import dns.exception
import dns.resolver

from .. import config

PATTERNS = {
    "first.last": lambda f, l: f"{f}.{l}",
    "flast": lambda f, l: f"{f[0]}{l}",
    "first": lambda f, l: f,
    "firstlast": lambda f, l: f"{f}{l}",
    "f.last": lambda f, l: f"{f[0]}.{l}",
    "first_last": lambda f, l: f"{f}_{l}",
    "firstl": lambda f, l: f"{f}{l[0]}",
    "last.first": lambda f, l: f"{l}.{f}",
    "last": lambda f, l: l,
}
NEEDS_LAST = {"first.last", "flast", "firstlast", "f.last", "first_last", "firstl", "last.first", "last"}

# Dirichlet prior (alpha_k): rough global frequencies. Replace with counts from your own verified data.
GLOBAL_PRIOR = {"first.last": 8, "flast": 5, "first": 4, "firstlast": 3, "f.last": 2,
                "first_last": 1.5, "firstl": 1.5, "last.first": 1, "last": 0.5}

FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me", "rediffmail.com"}


@dataclass
class EmailResult:
    value: str
    status: str        # verified | catch_all | guessed
    pattern_p: float   # posterior probability of the pattern used
    smtp_verified: bool
    catch_all: bool


def posterior(conn: sqlite3.Connection, domain: str) -> dict[str, float]:
    """P(k | d) = (n_dk + alpha_k) / (N_d + sum alpha)."""
    counts = {r["pattern"]: r["n"] for r in conn.execute("SELECT pattern, n FROM domain_patterns WHERE domain = ?", (domain,))}
    total = sum(counts.values()) + sum(GLOBAL_PRIOR.values())
    return {k: (counts.get(k, 0) + a) / total for k, a in GLOBAL_PRIOR.items()}


def learn(conn: sqlite3.Connection, domain: str, pattern: str) -> None:
    conn.execute(
        "INSERT INTO domain_patterns (domain, pattern, n) VALUES (?, ?, 1) "
        "ON CONFLICT (domain, pattern) DO UPDATE SET n = n + 1", (domain, pattern))


def detect_pattern(local: str, first: str, last: str) -> str | None:
    for name, fn in PATTERNS.items():
        if (name in NEEDS_LAST and not last) or not first:
            continue
        if fn(first, last) == local:
            return name
    return None


def candidates(conn: sqlite3.Connection, first: str, last: str, domain: str, k: int = 5) -> list[tuple[str, str, float]]:
    """Top-k (pattern, address, p). If one pattern already dominates (p >= 0.8), return only it."""
    post = posterior(conn, domain)
    usable = [(p, name) for name, p in post.items() if first and (last or name not in NEEDS_LAST)]
    usable.sort(reverse=True)
    if usable and usable[0][0] >= 0.8:
        usable = usable[:1]
    out = []
    for p, name in usable[:k]:
        out.append((name, f"{PATTERNS[name](first, last)}@{domain}", p))
    return out


def mx_hosts(domain: str) -> list[str]:
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=3)
    except (dns.exception.DNSException, OSError):
        return []
    hosts = sorted(((r.preference, str(r.exchange).rstrip(".")) for r in answers))
    return [h for _, h in hosts if h]  # a null MX ('.') means the domain takes no mail


def smtp_rcpt(mx: str, addresses: list[str]) -> dict[str, int]:
    """RCPT TO each address; returns address -> SMTP code. Empty dict if the server can't be reached."""
    codes: dict[str, int] = {}
    try:
        with smtplib.SMTP(mx, 25, timeout=10) as s:
            s.ehlo(config.VERIFIER_HELO)
            code, _ = s.mail(config.VERIFIER_MAIL_FROM)
            if code >= 400:
                return {}
            for addr in addresses:
                code, _ = s.rcpt(addr)
                codes[addr] = code
                if code == 250:
                    break  # stop at the first hit: fewer probes, less chance of being blocked
    except (OSError, smtplib.SMTPException):
        return {}
    return codes


def catch_all(conn: sqlite3.Connection, domain: str, mx: str) -> bool | None:
    row = conn.execute(
        "SELECT catch_all FROM companies WHERE domain = ? AND catch_all IS NOT NULL "
        "AND catch_all_checked_at > datetime('now', '-30 days') LIMIT 1", (domain,)).fetchone()
    if row:
        return bool(row["catch_all"])
    probe = f"zz{secrets.token_hex(8)}@{domain}"
    codes = smtp_rcpt(mx, [probe])
    if not codes:
        return None
    result = codes[probe] == 250
    conn.execute("UPDATE companies SET catch_all = ?, catch_all_checked_at = datetime('now') WHERE domain = ?", (int(result), domain))
    return result


def find(conn: sqlite3.Connection, first: str, last: str, domain: str) -> EmailResult | None:
    domain = domain.lower().strip()
    if not first or not domain or domain in FREE_MAIL:
        return None
    mxs = mx_hosts(domain)
    if not mxs:
        return None  # domain takes no mail
    cands = candidates(conn, first, last, domain)
    if not cands:
        return None

    if config.SMTP_ENABLED:
        is_ca = catch_all(conn, domain, mxs[0])
        if is_ca is False:
            codes = smtp_rcpt(mxs[0], [addr for _, addr, _ in cands])
            for name, addr, p in cands:
                if codes.get(addr) == 250:
                    learn(conn, domain, name)
                    return EmailResult(addr, "verified", p, True, False)
            if codes:
                return None  # server answered and rejected every candidate
        if is_ca:
            name, addr, p = cands[0]
            return EmailResult(addr, "catch_all", p, False, True)

    # No SMTP signal (disabled, blocked or greylisted): best pattern guess, clearly labelled.
    name, addr, p = cands[0]
    return EmailResult(addr, "guessed", p, False, False)
