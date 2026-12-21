"""Append-only credit ledger with hold / capture / release. The owner never pays."""
import sqlite3


class InsufficientCredits(Exception):
    pass


def balance(conn: sqlite3.Connection, user_id: int) -> int:
    row = conn.execute("SELECT COALESCE(SUM(delta), 0) AS b FROM credit_ledger WHERE user_id = ?", (user_id,)).fetchone()
    return int(row["b"])


def grant(conn: sqlite3.Connection, user_id: int, amount: int, kind: str = "grant", ref: str | None = None) -> None:
    conn.execute("INSERT INTO credit_ledger (user_id, delta, kind, ref) VALUES (?, ?, ?, ?)", (user_id, amount, kind, ref))


def hold(conn: sqlite3.Connection, user: sqlite3.Row, amount: int, ref: str) -> int | None:
    """Reserve credits before a paid step. Call inside db.tx(). Returns the hold row id."""
    if user["is_owner"] or amount == 0:
        return None
    if balance(conn, user["id"]) < amount:
        raise InsufficientCredits()
    cur = conn.execute("INSERT INTO credit_ledger (user_id, delta, kind, ref) VALUES (?, ?, 'hold', ?)", (user["id"], -amount, ref))
    return cur.lastrowid


def capture(conn: sqlite3.Connection, hold_id: int | None) -> None:
    if hold_id is not None:
        conn.execute("UPDATE credit_ledger SET kind = 'capture' WHERE id = ? AND kind = 'hold'", (hold_id,))


def release(conn: sqlite3.Connection, hold_id: int | None) -> None:
    """A miss costs nothing: the hold row is reversed by an equal positive row."""
    if hold_id is None:
        return
    row = conn.execute("SELECT user_id, delta, ref FROM credit_ledger WHERE id = ? AND kind = 'hold'", (hold_id,)).fetchone()
    if row:
        conn.execute("UPDATE credit_ledger SET kind = 'released' WHERE id = ?", (hold_id,))
        conn.execute("INSERT INTO credit_ledger (user_id, delta, kind, ref) VALUES (?, ?, 'release', ?)", (row["user_id"], -row["delta"], row["ref"]))
