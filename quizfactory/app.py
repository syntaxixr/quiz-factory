from __future__ import annotations

import datetime as dt
import mimetypes
import os
import random
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import generator, learning, sources
from .store import Store

STATIC = Path(__file__).parent / "static"
# в реестре Windows .js бывает записан как text/plain, и браузер отказывается запускать модуль
mimetypes.add_type("text/javascript", ".js")


class RawTopics(BaseModel):
    date: dt.date
    views: dict[str, int]
    pages: list[dict] = Field(max_length=400)
    facts: dict[str, dict[str, list]]


class NewQuiz(BaseModel):
    topic_ids: list[str] = Field(min_length=3, max_length=12)
    count: int = Field(ge=3, le=12)


class Title(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class Answer(BaseModel):
    question_id: str
    choice: int = Field(ge=0, le=3)


class Reaction(BaseModel):
    question_id: str
    reaction: Literal["like", "dislike", "broken"]


def create_app(db_path: Path | str | None = None, rng: random.Random | None = None) -> FastAPI:
    app = FastAPI(title="Фабрика опросников")
    store = Store(db_path or os.getenv("QUIZ_DB", "data/factory.db"))
    rng = rng or random.Random()

    def stock() -> dict:
        return store.topics() or sources.load_sample()

    def quiz_or_404(quiz_id: str) -> dict:
        quiz = store.quiz(quiz_id)
        if not quiz:
            raise HTTPException(404, "Такой викторины нет")
        return quiz

    def play_or_404(play_id: str) -> dict:
        play = store.one("SELECT * FROM plays WHERE id = ?", play_id)
        if not play:
            raise HTTPException(404, "Такого прохождения нет")
        return quiz_or_404(play["quiz_id"])

    def find(quiz: dict, question_id: str) -> dict:
        question = next((q for q in quiz["questions"] if q["id"] == question_id), None)
        if not question:
            raise HTTPException(404, "Такого вопроса нет")
        return question

    def banned() -> set[tuple[str, str]]:
        return {(b["topic_id"], b["type"]) for b in store.bans()}

    def hide_answers(questions: list[dict]) -> list[dict]:
        # тема и ссылка тоже выдают ответ: в «Кто на фото» тема и есть ответ
        spoilers = ("answer", "explain", "topic", "topic_id", "url")
        return [{k: v for k, v in q.items() if k not in spoilers} for q in questions]

    @app.get("/api/topics")
    def topics():
        data, params = stock(), store.params()
        items = [{**{k: t[k] for k in ("id", "name", "kind", "description", "views", "image", "url")},
                  "interest": params[f"kind.{t['kind']}"]} for t in generator.suggest(data["topics"], params)]
        return {"date": data["date"], "source": data["source"], "checked": data["checked"], "kinds": sources.KINDS,
                "topics": items}

    @app.post("/api/topics")
    def import_topics(raw: RawTopics):
        try:
            data = sources.build_topics(raw.model_dump(mode="json"))
        except sources.SourceError as exc:
            raise HTTPException(422, str(exc)) from exc
        store.save_topics(data)
        return topics()

    @app.get("/api/quizzes")
    def quizzes():
        return store.quizzes()

    @app.post("/api/quizzes", status_code=201)
    def create_quiz(body: NewQuiz):
        data = stock()
        chosen = [t for t in data["topics"] if t["id"] in set(body.topic_ids)]
        if len(chosen) < 3:
            raise HTTPException(409, "Темы обновились. Выберите их заново")
        questions = generator.build_quiz(chosen, data["topics"], body.count, store.params(), banned(), data["date"], rng)
        if not questions:
            raise HTTPException(422, "По этим темам не хватило фактов. Добавьте другие")
        names = [t["name"] for t in chosen[:2]]
        title = f"{names[0]}, {names[1]} и ещё {len(chosen) - 2}"
        quiz_id = store.add_quiz(title, data["date"], questions, [t["id"] for t in chosen])
        return {"id": quiz_id, "asked": body.count, "made": len(questions)}

    @app.get("/api/quizzes/{quiz_id}")
    def read_quiz(quiz_id: str):
        quiz = quiz_or_404(quiz_id)
        questions = quiz["questions"] if quiz["revealed"] else hide_answers(quiz["questions"])
        return {**quiz, "questions": questions, "types": learning.TYPES}

    @app.patch("/api/quizzes/{quiz_id}")
    def rename(quiz_id: str, body: Title):
        quiz_or_404(quiz_id)
        store.run("UPDATE quizzes SET title = ? WHERE id = ?", body.title.strip(), quiz_id)
        return {"title": body.title.strip()}

    @app.post("/api/quizzes/{quiz_id}/reveal")
    def reveal(quiz_id: str):
        """Автор посмотрел ответы: викторину можно пройти, но учиться на ней фабрика больше не будет."""
        quiz_or_404(quiz_id)
        store.run("UPDATE quizzes SET revealed = 1 WHERE id = ?", quiz_id)
        return read_quiz(quiz_id)

    def replace(quiz: dict, question: dict, with_new: bool) -> None:
        index = quiz["questions"].index(question)
        if with_new:
            data = stock()
            pool = {t["id"]: t for t in data["topics"]}
            taken = banned() | {(q["topic_id"], q["type"]) for q in quiz["questions"]}
            own = [pool[i] for i in quiz["topics"] if i in pool]
            fresh = None
            for topic in rng.sample(own, len(own)):
                fresh = generator.make_question(topic, data["topics"], store.params(), taken, data["date"], rng)
                if fresh:
                    break
            if not fresh:
                raise HTTPException(422, "По этим темам других вопросов не осталось")
            quiz["questions"][index] = fresh
        else:
            if len(quiz["questions"]) <= 1:
                raise HTTPException(422, "Последний вопрос убрать нельзя")
            quiz["questions"].pop(index)
        params = store.params()
        store.learn(f"Вопрос про «{question['topic']}» убран при проверке", params,
                    learning.on_removed(params, question["type"]))
        store.save_questions(quiz["id"], quiz["questions"])

    @app.post("/api/quizzes/{quiz_id}/questions/{question_id}/replace")
    def replace_question(quiz_id: str, question_id: str):
        quiz = quiz_or_404(quiz_id)
        replace(quiz, find(quiz, question_id), with_new=True)
        return read_quiz(quiz_id)

    @app.delete("/api/quizzes/{quiz_id}/questions/{question_id}")
    def delete_question(quiz_id: str, question_id: str):
        quiz = quiz_or_404(quiz_id)
        replace(quiz, find(quiz, question_id), with_new=False)
        return read_quiz(quiz_id)

    @app.post("/api/quizzes/{quiz_id}/plays", status_code=201)
    def start_play(quiz_id: str):
        quiz = quiz_or_404(quiz_id)
        return {"id": store.add_play(quiz_id), "title": quiz["title"], "questions": hide_answers(quiz["questions"]),
                "types": learning.TYPES}

    @app.post("/api/plays/{play_id}/answers")
    def answer(play_id: str, body: Answer):
        quiz = play_or_404(play_id)
        question = find(quiz, body.question_id)
        correct = body.choice == question["answer"]
        with store.lock:
            if store.one("SELECT 1 FROM answers WHERE play_id = ? AND question_id = ?", play_id, question["id"]):
                raise HTTPException(409, "На этот вопрос уже ответили")
            skipped = "Ответы были открыты при проверке, поэтому сложность не меняем" if quiz["revealed"] \
                else "Повторный ответ на знакомый вопрос, сложность не меняем" if store.answered_before(question["id"]) \
                else None
            store.run("INSERT INTO answers VALUES (?, ?, ?, ?)", play_id, question["id"], body.choice, int(correct))
            changes = []
            if not skipped:
                params = store.params()
                word = "Верный ответ" if correct else "Ошибка"
                changes = store.learn(f"{word}: {question['topic']}", params,
                                      learning.on_answer(params, question["type"], correct))
        return {"correct": correct, "answer": question["answer"], "explain": question["explain"], "url": question["url"],
                "changes": changes, "skipped": skipped}

    @app.post("/api/plays/{play_id}/reactions")
    def react(play_id: str, body: Reaction):
        question = find(play_or_404(play_id), body.question_id)
        with store.lock:
            if not store.one("SELECT 1 FROM answers WHERE play_id = ? AND question_id = ?", play_id, question["id"]):
                raise HTTPException(409, "Сначала ответьте на вопрос")
            if store.one("SELECT 1 FROM reactions WHERE play_id = ? AND question_id = ?", play_id, question["id"]):
                raise HTTPException(409, "Оценка этого вопроса уже учтена")
            store.run("INSERT INTO reactions VALUES (?, ?, ?)", play_id, question["id"], body.reaction)
            if body.reaction == "broken":
                store.ban(question)
            params = store.params()
            word = {"like": "Нравится", "dislike": "Скучно", "broken": "Вопрос с ошибкой"}[body.reaction]
            changes = store.learn(f"{word}: {question['topic']}", params,
                                  learning.on_reaction(params, body.reaction, question["type"], question["kind"]))
        return {"changes": changes}

    @app.get("/api/plays/{play_id}")
    def result(play_id: str):
        quiz = play_or_404(play_id)
        given = {r["question_id"]: dict(r) for r in store.all("SELECT * FROM answers WHERE play_id = ?", play_id)}
        rows = [{"prompt": q["prompt"], "topic": q["topic"], "type": q["type"], "url": q["url"],
                 "right": q["options"][q["answer"]], "chosen": q["options"][given[q["id"]]["choice"]],
                 "correct": bool(given[q["id"]]["correct"])} for q in quiz["questions"] if q["id"] in given]
        return {"quiz_id": quiz["id"], "title": quiz["title"], "total": len(quiz["questions"]),
                "score": sum(r["correct"] for r in rows), "rows": rows, "topics": quiz["topics"]}

    @app.get("/api/settings")
    def settings():
        params, start = store.params(), learning.initial()
        return {"params": [{"name": k, "label": learning.label(k), "value": v, "initial": start[k]}
                           for k, v in params.items()],
                "journal": store.journal(), "bans": store.bans(), "types": learning.TYPES}

    @app.post("/api/settings/reset")
    def reset():
        store.reset()
        return settings()

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    return app
