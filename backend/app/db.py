"""SQLite storage. Swap for Postgres when you deploy for many users."""
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, api_key_hash TEXT UNIQUE NOT NULL,
  is_owner INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS credit_ledger (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), delta INTEGER NOT NULL,
  kind TEXT NOT NULL, ref TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS companies (
  id INTEGER PRIMARY KEY, linkedin_slug TEXT UNIQUE, name TEXT, domain TEXT,
  catch_all INTEGER, catch_all_checked_at TEXT);
CREATE TABLE IF NOT EXISTS domain_patterns (
  domain TEXT NOT NULL, pattern TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (domain, pattern));
CREATE TABLE IF NOT EXISTS persons (
  id INTEGER PRIMARY KEY, linkedin_slug TEXT UNIQUE NOT NULL, first TEXT, last TEXT,
  full_name TEXT, company_id INTEGER REFERENCES companies(id), seen_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS contact_points (
  id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES persons(id), kind TEXT NOT NULL,
  value_enc BLOB NOT NULL, value_hash TEXT NOT NULL, status TEXT NOT NULL, confidence REAL NOT NULL,
  source TEXT NOT NULL, last_verified TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (person_id, kind, value_hash));
CREATE INDEX IF NOT EXISTS cp_hash ON contact_points (value_hash);
CREATE TABLE IF NOT EXISTS reveals (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, person_id INTEGER NOT NULL,
  contact_point_id INTEGER, field TEXT NOT NULL, credits INTEGER NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS idempotency (
  user_id INTEGER NOT NULL, key TEXT NOT NULL, response TEXT NOT NULL, PRIMARY KEY (user_id, key));
CREATE TABLE IF NOT EXISTS lookups (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, person_id INTEGER NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS provider_calls (
  id INTEGER PRIMARY KEY, provider TEXT NOT NULL, field TEXT NOT NULL, hit INTEGER NOT NULL,
  cost REAL NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS suppression (
  value_hash TEXT PRIMARY KEY, kind TEXT NOT NULL, reason TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS optout_tokens (
  token TEXT PRIMARY KEY, value_hash TEXT NOT NULL, kind TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, contact_point_id INTEGER NOT NULL,
  kind TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


@contextmanager
def tx(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE takes the write lock up front, so credit checks can't race."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
