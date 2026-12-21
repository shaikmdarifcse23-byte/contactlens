"""Settings, read once from environment variables (or a .env file)."""
import os

from dotenv import load_dotenv

load_dotenv()


def _env(key: str, default: str | None = None) -> str | None:
    return os.getenv(key, default)


DB_PATH = _env("DB_PATH", "contactlens.db")

# The owner's key. The owner account is created on startup and never pays credits.
OWNER_API_KEY = _env("OWNER_API_KEY")
OWNER_EMAIL = _env("OWNER_EMAIL", "owner@localhost")

# Secrets for encryption at rest and keyed hashing (see README for how to generate).
FERNET_KEY = _env("FERNET_KEY")
HMAC_KEY = _env("HMAC_KEY")

# SMTP verification. Off by default: most home ISPs and clouds block outbound port 25.
SMTP_ENABLED = (_env("SMTP_ENABLED", "false") or "").lower() == "true"
VERIFIER_HELO = _env("VERIFIER_HELO", "verify.localhost")
VERIFIER_MAIL_FROM = _env("VERIFIER_MAIL_FROM", "bounce@verify.localhost")

# Licensed providers, tried in a cost-per-hit order (see enrich/providers.py).
HUNTER_API_KEY = _env("HUNTER_API_KEY")
PROVIDERS_ENABLED = [p.strip() for p in (_env("PROVIDERS_ENABLED", "hunter") or "").split(",") if p.strip()]

# Credits
COST_EMAIL = int(_env("COST_EMAIL", "1"))
COST_MOBILE = int(_env("COST_MOBILE", "5"))
SIGNUP_CREDITS = int(_env("SIGNUP_CREDITS", "25"))
DAILY_REVEAL_CAP = int(_env("DAILY_REVEAL_CAP", "50"))

# Seed one synthetic person so the mock profile page works end to end.
DEMO_SEED = (_env("DEMO_SEED", "true") or "").lower() == "true"

# Freshness windows (days)
EMAIL_FRESH_DAYS = 90
MOBILE_FRESH_DAYS = 180
RETENTION_DAYS = 365
