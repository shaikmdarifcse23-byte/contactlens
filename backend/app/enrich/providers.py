"""Licensed data-provider adapters and the waterfall.

To add a provider: subclass Provider, implement find_email and/or find_mobile, add it to REGISTRY,
and list its name in PROVIDERS_ENABLED. Read each provider's terms on caching and resale first.
"""
import sqlite3
from dataclasses import dataclass

import httpx

from .. import config
from .scoring import order_by_cost_per_hit


@dataclass
class ProviderHit:
    value: str
    reliability: float  # how much we trust this provider's answers, 0..1 (calibrate from feedback)
    verified: bool
    source: str


class Provider:
    name = "base"
    fields: set[str] = set()  # which fields this provider can return: work_email, mobile
    cost_per_call = 0.0  # in your currency of choice; used only for ordering

    def available(self) -> bool:
        return False

    def find_email(self, first: str, last: str, domain: str, company: str) -> ProviderHit | None:
        return None

    def find_mobile(self, first: str, last: str, domain: str, company: str, linkedin_slug: str) -> ProviderHit | None:
        return None

    def resolve_domain(self, company: str) -> str | None:
        return None


class Hunter(Provider):
    """hunter.io: email finder + company-to-domain. Emails only; no phone numbers."""
    name = "hunter"
    fields = {"work_email"}
    cost_per_call = 1.0
    base = "https://api.hunter.io/v2"

    def available(self) -> bool:
        return bool(config.HUNTER_API_KEY)

    def _get(self, path: str, params: dict) -> dict | None:
        try:
            r = httpx.get(f"{self.base}/{path}", params={**params, "api_key": config.HUNTER_API_KEY}, timeout=15)
        except httpx.HTTPError:
            return None
        return r.json().get("data") if r.status_code == 200 else None

    def find_email(self, first, last, domain, company):
        params = {"first_name": first, "last_name": last}
        params.update({"domain": domain} if domain else {"company": company})
        data = self._get("email-finder", params)
        if not data or not data.get("email"):
            return None
        status = (data.get("verification") or {}).get("status")
        return ProviderHit(data["email"].lower(), min(1.0, (data.get("score") or 50) / 100), status == "valid", self.name)

    def resolve_domain(self, company):
        data = self._get("domain-search", {"company": company, "limit": 1})
        return (data or {}).get("domain")


class PhoneProviderTemplate(Provider):
    """Fill this in with a licensed provider that returns mobile numbers under terms that allow your use."""
    name = "phone_template"
    fields = {"mobile"}

    def available(self) -> bool:
        return False


REGISTRY: dict[str, Provider] = {p.name: p for p in (Hunter(), PhoneProviderTemplate())}


def enabled() -> list[Provider]:
    return [REGISTRY[n] for n in config.PROVIDERS_ENABLED if n in REGISTRY and REGISTRY[n].available()]


def ordered(conn: sqlite3.Connection, field: str) -> list[Provider]:
    providers = [p for p in enabled() if field in p.fields]
    stats = {}
    for p in providers:
        row = conn.execute("SELECT COALESCE(SUM(hit), 0) AS h, COUNT(*) AS n FROM provider_calls WHERE provider = ? AND field = ?",
                           (p.name, field)).fetchone()
        stats[p.name] = (p.cost_per_call, int(row["h"]), int(row["n"]))
    order = order_by_cost_per_hit(stats)
    return [REGISTRY[n] for n in order]


def log_call(conn: sqlite3.Connection, provider: Provider, field: str, hit: bool) -> None:
    conn.execute("INSERT INTO provider_calls (provider, field, hit, cost) VALUES (?, ?, ?, ?)",
                 (provider.name, field, int(hit), provider.cost_per_call))


def resolve_domain(conn: sqlite3.Connection, company: str) -> str | None:
    for p in enabled():
        d = p.resolve_domain(company)
        if d:
            return d.lower()
    return None
