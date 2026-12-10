"""SQLite: темы дня, викторины, прохождения, параметры фабрики и журнал их изменений."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from . import learning

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (id INTEGER PRIMARY KEY CHECK (id = 1), body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS params (name TEXT PRIMARY KEY, value REAL NOT NULL);
CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, at REAL, signal TEXT, changes TEXT);
CREATE TABLE IF NOT EXISTS bans (topic_id TEXT, type TEXT, topic TEXT, PRIMARY KEY (topic_id, type));
CREATE TABLE IF NOT EXISTS quizzes (id TEXT PRIMARY KEY, at REAL, title TEXT, date TEXT, revealed INTEGER DEFAULT 0,
                                    questions TEXT, topics TEXT);
CREATE TABLE IF NOT EXISTS plays (id TEXT PRIMARY KEY, quiz_id TEXT, at REAL);
CREATE TABLE IF NOT EXISTS answers (play_id TEXT, question_id TEXT, choice INTEGER, correct INTEGER,
                                    PRIMARY KEY (play_id, question_id));
CREATE TABLE IF NOT EXISTS reactions (play_id TEXT, question_id TEXT, reaction TEXT, PRIMARY KEY (play_id, question_id));
"""


class Store:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def run(self, sql: str, *args) -> sqlite3.Cursor:
        with self.lock, self.db:
            return self.db.execute(sql, args)

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return next(iter(self.all(sql, *args)), None)

    # темы дня
    def save_topics(self, data: dict) -> None:
        self.run("INSERT OR REPLACE INTO topics VALUES (1, ?)", json.dumps(data, ensure_ascii=False))

    def topics(self) -> dict | None:
        row = self.one("SELECT body FROM topics")
        return json.loads(row["body"]) if row else None

    # параметры: в базе лежит только то, что отличается от начального
    def params(self) -> dict[str, float]:
        saved = {r["name"]: r["value"] for r in self.all("SELECT * FROM params")}
        return {k: saved.get(k, v) for k, v in learning.initial().items()}

    def learn(self, signal: str, params: dict, changes: list[dict]) -> list[dict]:
        if changes:
            with self.lock, self.db:
                for c in changes:
                    self.db.execute("INSERT OR REPLACE INTO params VALUES (?, ?)", (c["param"], params[c["param"]]))
                self.db.execute("INSERT INTO journal (at, signal, changes) VALUES (?, ?, ?)",
                                (time.time(), signal, json.dumps(changes, ensure_ascii=False)))
        return changes

    def journal(self, limit: int = 40) -> list[dict]:
        rows = self.all("SELECT * FROM journal ORDER BY id DESC LIMIT ?", limit)
        return [{"at": r["at"], "signal": r["signal"], "changes": json.loads(r["changes"])} for r in rows]

    def reset(self) -> None:
        with self.lock, self.db:
            for table in ("params", "journal", "bans"):
                self.db.execute(f"DELETE FROM {table}")

    def bans(self) -> list[dict]:
        return [dict(r) for r in self.all("SELECT * FROM bans ORDER BY topic")]

    def ban(self, question: dict) -> None:
        self.run("INSERT OR IGNORE INTO bans VALUES (?, ?, ?)", question["topic_id"], question["type"], question["topic"])

    # викторины
    def add_quiz(self, title: str, date: str, questions: list[dict], topics: list[str]) -> str:
        quiz_id = uuid.uuid4().hex[:8]
        self.run("INSERT INTO quizzes (id, at, title, date, questions, topics) VALUES (?, ?, ?, ?, ?, ?)",
                 quiz_id, time.time(), title, date, json.dumps(questions, ensure_ascii=False), json.dumps(topics))
        return quiz_id

    def quiz(self, quiz_id: str) -> dict | None:
        row = self.one("SELECT * FROM quizzes WHERE id = ?", quiz_id)
        return {**dict(row), "questions": json.loads(row["questions"]), "topics": json.loads(row["topics"])} if row else None

    def quizzes(self) -> list[dict]:
        rows = self.all("""SELECT q.id, q.at, q.title, json_array_length(q.questions) AS size,
                             (SELECT COUNT(*) FROM plays p WHERE p.quiz_id = q.id) AS plays
                           FROM quizzes q ORDER BY q.at DESC LIMIT 30""")
        return [dict(r) for r in rows]

    def save_questions(self, quiz_id: str, questions: list[dict]) -> None:
        self.run("UPDATE quizzes SET questions = ? WHERE id = ?", json.dumps(questions, ensure_ascii=False), quiz_id)

    # прохождения
    def add_play(self, quiz_id: str) -> str:
        play_id = uuid.uuid4().hex[:8]
        self.run("INSERT INTO plays VALUES (?, ?, ?)", play_id, quiz_id, time.time())
        return play_id

    def answered_before(self, question_id: str) -> bool:
        return self.one("SELECT 1 FROM answers WHERE question_id = ?", question_id) is not None
