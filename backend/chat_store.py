"""SQLite persistence for the local Nyaya AI prototype."""
import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "chat_history.sqlite3"
OWNER_COOKIE = "nyaya_owner"
SAVE_COOKIE = "nyaya_save"


def new_owner_token():
    return secrets.token_urlsafe(32)


def owner_from_token(token):
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS chats_owner_idx ON chats(owner, updated_at);
            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                question TEXT NOT NULL, resolved_question TEXT NOT NULL,
                answer TEXT NOT NULL, sources TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS turns_chat_idx ON turns(chat_id, id);
        """)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_chats(owner):
    with connect() as db:
        rows = db.execute(
            "SELECT id, title, updated_at FROM chats WHERE owner = ? "
            "ORDER BY updated_at DESC, rowid DESC", (owner,)
        ).fetchall()
        return [dict(row) for row in rows]


def get_chat(owner, chat_id):
    with connect() as db:
        chat = db.execute(
            "SELECT id, title, updated_at FROM chats WHERE id = ? AND owner = ?",
            (chat_id, owner)
        ).fetchone()
        if chat is None:
            return None
        turns = db.execute(
            "SELECT question, resolved_question, answer, sources, created_at "
            "FROM turns WHERE chat_id = ? ORDER BY id", (chat_id,)
        ).fetchall()
        history = []
        for row in reversed(turns):
            if not json.loads(row["sources"]):
                break
            history.append(row["resolved_question"])
            if len(history) == 4:
                break
        return {
            **dict(chat),
            "turns": [{**dict(row), "sources": json.loads(row["sources"])}
                      for row in turns],
            "history": list(reversed(history))
        }


def save_turn(owner, chat_id, question, resolved_question, answer, sources):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if chat_id is None:
            chat_id = uuid4().hex
            title = " ".join(question.split())[:72] or "Legal conversation"
            db.execute(
                "INSERT INTO chats (id, owner, title, updated_at) "
                "VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
                (chat_id, owner, title)
            )
        elif db.execute(
            "SELECT 1 FROM chats WHERE id = ? AND owner = ?", (chat_id, owner)
        ).fetchone() is None:
            raise LookupError("Saved conversation not found")
        db.execute(
            "INSERT INTO turns (chat_id, question, resolved_question, answer, sources) "
            "VALUES (?, ?, ?, ?, ?)",
            (chat_id, question, resolved_question, answer,
             json.dumps(sources, ensure_ascii=False))
        )
        db.execute(
            "UPDATE chats SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            "WHERE id = ? AND owner = ?", (chat_id, owner)
        )
        return chat_id


def delete_chat(owner, chat_id):
    with connect() as db:
        return db.execute("DELETE FROM chats WHERE id = ? AND owner = ?",
                          (chat_id, owner)).rowcount == 1
