import os
import sqlite3

os.environ.setdefault("FERNET_KEY", "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg=")
os.environ.setdefault("HMAC_KEY", "test-hmac-key")

from app import credits, db  # noqa: E402
from app.enrich import email_engine  # noqa: E402
from app.enrich.names import split_name  # noqa: E402
from app.enrich.scoring import Evidence, confidence, label, order_by_cost_per_hit  # noqa: E402


def mem():
    c = sqlite3.connect(":memory:", isolation_level=None)
    c.row_factory = sqlite3.Row
    db.init(c)
    return c


def test_split_name():
    assert split_name("Dr. José García-López, PhD (he/him)") == ("jose", "garcialopez")
    assert split_name("Md Arif") == ("md", "arif")
    assert split_name("Priya") == ("priya", "")


def test_pattern_learning_concentrates_posterior():
    c = mem()
    before = email_engine.posterior(c, "acme.com")["flast"]
    for _ in range(100):
        email_engine.learn(c, "acme.com", "flast")
    after = email_engine.posterior(c, "acme.com")
    assert after["flast"] > 0.8 > before
    assert email_engine.candidates(c, "priya", "sharma", "acme.com") == [("flast", "psharma@acme.com", after["flast"])]


def test_detect_pattern():
    assert email_engine.detect_pattern("priya.sharma", "priya", "sharma") == "first.last"
    assert email_engine.detect_pattern("psharma", "priya", "sharma") == "flast"


def test_confidence_floor_and_cap():
    assert confidence([Evidence(0.5, 0)], smtp_verified_recently=True) == 0.9
    assert confidence([Evidence(0.99, 0), Evidence(0.99, 0)], catch_all=True) == 0.7
    two = confidence([Evidence(0.6, 0), Evidence(0.6, 0)])
    assert two == 0.84 and label(two) == "likely"


def test_waterfall_order():
    # a: cost 1, 50/100 hits -> ratio ~2 ; b: cost 3, 90/100 -> ~3.3 ; c: free -> 0
    stats = {"a": (1.0, 50, 100), "b": (3.0, 90, 100), "c": (0.0, 0, 0)}
    assert order_by_cost_per_hit(stats) == ["c", "a", "b"]


def test_credit_hold_release_capture():
    c = mem()
    c.execute("INSERT INTO users (email, api_key_hash) VALUES ('u@x.com', 'h')")
    user = c.execute("SELECT * FROM users").fetchone()
    credits.grant(c, user["id"], 5)
    h1 = credits.hold(c, user, 5, "r1")
    assert credits.balance(c, user["id"]) == 0
    credits.release(c, h1)
    assert credits.balance(c, user["id"]) == 5
    h2 = credits.hold(c, user, 1, "r2")
    credits.capture(c, h2)
    assert credits.balance(c, user["id"]) == 4


def test_owner_never_pays():
    c = mem()
    c.execute("INSERT INTO users (email, api_key_hash, is_owner) VALUES ('o@x.com', 'h', 1)")
    owner = c.execute("SELECT * FROM users").fetchone()
    assert credits.hold(c, owner, 5, "r") is None
    assert credits.balance(c, owner["id"]) == 0


def test_guess_domain(monkeypatch):
    from app import pipeline
    has_mail = {"google.com", "juspay.in", "hiresense.ai", "techmojo.in"}
    monkeypatch.setattr(pipeline.email_engine, "mx_hosts", lambda d: ["mx." + d] if d in has_mail else [])
    assert pipeline.guess_domain("Google") == "google.com"
    assert pipeline.guess_domain("Juspay") == "juspay.in"
    assert pipeline.guess_domain("HireSense.AI Group") == "hiresense.ai"
    assert pipeline.guess_domain("TechMojo Solutions") == "techmojo.in"
    assert pipeline.guess_domain("Nowhere Pvt Ltd") is None
