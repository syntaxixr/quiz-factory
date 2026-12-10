import datetime as dt
import random

import pytest
from fastapi.testclient import TestClient

from quizfactory import generator, learning, sources
from quizfactory.app import create_app

SAMPLE = sources.load_sample()
POOL = SAMPLE["topics"]


def build(seed=1, count=10, params=None, banned=frozenset()):
    return generator.build_quiz(POOL[:14], POOL, count, params or learning.initial(), set(banned), SAMPLE["date"],
                                random.Random(seed))


@pytest.mark.parametrize("difficulty", [0.0, 0.4, 1.0])
def test_questions_are_fair(difficulty):
    params = {k: difficulty if k.startswith("difficulty") else v for k, v in learning.initial().items()}
    by_id = {t["id"]: t for t in POOL}
    for seed in range(60):
        for q in build(seed, params=params):
            topic = by_id[q["topic_id"]]
            assert len(q["options"]) == 4 == len(set(q["options"]))
            right = q["options"][q["answer"]]
            assert right == (str(topic["year"]) if q["type"] == "year" else topic["name"])
            if q["type"] == "about":  # название не должно остаться в подсказке
                for word in generator.WORD.findall(topic["name"]):
                    assert len(word) < 3 or word.lower() not in generator.WORD.findall(q["text"].lower())
                assert "(" not in q["text"] and ")" not in q["text"]
            if q["type"] == "year":
                assert max(map(int, q["options"])) <= int(SAMPLE["date"][:4])
            if q["type"] == "views":
                views = {t["name"]: t["views"] for t in POOL}
                assert views[right] == max(views[o] for o in q["options"])


def test_difficulty_changes_the_question():
    def gap(difficulty):
        q = generator.make_year(next(t for t in POOL if t["year"] == 1953), POOL, difficulty, random.Random(1), "2026-12-09")
        return int(q["options"][1]) - int(q["options"][0])
    assert (gap(0.0), gap(1.0)) == (12, 1)


def test_weights_change_the_mix():
    def photos(weight):
        params = {**learning.initial(), "type.photo": weight}
        return sum(q["type"] == "photo" for s in range(60) for q in build(s, 8, params))
    assert photos(3.0) > 1.5 * photos(0.3)


def test_difficulty_settles_at_target():
    params = learning.initial()
    for i in range(1000):
        learning.on_answer(params, "year", i % 10 < 7)
    assert params["difficulty.year"] == pytest.approx(learning.START_DIFFICULTY, abs=0.15)
    for _ in range(100):
        learning.on_reaction(params, "like", "year", "music")
    assert params["type.year"] == learning.WEIGHT_MAX


def page(title, extract, description="", qid="Q1"):
    return {"title": title, "extract": extract + " x" * 80, "description": description,
            "pageprops": {"wikibase_item": qid}}


def day(text):
    return [[f"{text}T00:00:00Z", 11]]


def test_filter_drops_bad_topics():
    today, human = dt.date(2026, 12, 10), {"P31": ["Q5"]}
    ok = sources.build_topic(page("Иванова, Анна Петровна", "Анна Иванова (род. 1 мая 1980) — певица.", "певица"),
                             {**human, "P569": day("1980-05-01")}, 10, today)
    assert (ok["name"], ok["kind"], ok["year"]) == ("Анна Иванова", "music", 1980)
    # год из Wikidata не подтверждён текстом статьи, значит вопроса про год не будет
    unsure = sources.build_topic(page("Сидоров, Иван", "Иван Сидоров (род. 1971) — певец.", "певец"),
                                 {**human, "P569": day("1972-05-01")}, 1, today)
    assert unsure["year"] is None
    assert sources.build_topic(page("Способы самоубийства", "Статья — обзор."), {}, 1, today) is None
    assert sources.build_topic(page("Петров, Пётр", "Пётр — актёр."), {**human, "P570": day("2026-12-06")}, 1, today) is None
    assert sources.build_topic(page("Фильм", "Фильм — кино.", "фильм"), {"P577": day("2027-03-01")}, 1, today) is None


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path / "t.db", random.Random(7))) as client:
        yield client


def new_quiz(api, count=5):
    ids = [t["id"] for t in api.get("/api/topics").json()["topics"][:8]]
    return api.post("/api/quizzes", json={"topic_ids": ids, "count": count}).json()["id"]


def values(api):
    return {p["name"]: p["value"] for p in api.get("/api/settings").json()["params"]}


def test_play_teaches_once_and_reset_works(api):
    quiz = new_quiz(api)
    assert "answer" not in api.get(f"/api/quizzes/{quiz}").json()["questions"][0]
    play = api.post(f"/api/quizzes/{quiz}/plays").json()
    question = play["questions"][0]
    assert not {"answer", "explain", "topic", "topic_id", "url"} & set(question)
    body = {"question_id": question["id"], "choice": 0}
    first = api.post(f"/api/plays/{play['id']}/answers", json=body).json()
    assert len(first["changes"]) == 1
    assert api.post(f"/api/plays/{play['id']}/answers", json=body).status_code == 409
    again = api.post(f"/api/quizzes/{quiz}/plays").json()
    repeat = api.post(f"/api/plays/{again['id']}/answers", json=body).json()
    assert repeat["changes"] == [] and repeat["skipped"]
    assert values(api) != learning.initial()
    api.post("/api/settings/reset")
    assert values(api) == learning.initial() and api.get("/api/settings").json()["journal"] == []


def test_revealed_quiz_does_not_teach(api):
    quiz = new_quiz(api)
    shown = api.post(f"/api/quizzes/{quiz}/reveal").json()["questions"][0]
    play = api.post(f"/api/quizzes/{quiz}/plays").json()["id"]
    r = api.post(f"/api/plays/{play}/answers", json={"question_id": shown["id"], "choice": shown["answer"]}).json()
    assert r["correct"] and r["changes"] == [] and values(api) == learning.initial()


def test_broken_question_is_banned(api):
    quiz = new_quiz(api)
    play = api.post(f"/api/quizzes/{quiz}/plays").json()
    first = play["questions"][0]["id"]
    url = f"/api/plays/{play['id']}/reactions"
    assert api.post(url, json={"question_id": first, "reaction": "like"}).status_code == 409
    api.post(f"/api/plays/{play['id']}/answers", json={"question_id": first, "choice": 0})
    q = api.post(f"/api/quizzes/{quiz}/reveal").json()["questions"][0]
    assert api.post(url, json={"question_id": q["id"], "reaction": "broken"}).json()["changes"]
    assert api.post(url, json={"question_id": q["id"], "reaction": "like"}).status_code == 409
    bans = api.get("/api/settings").json()["bans"]
    assert [(b["topic_id"], b["type"]) for b in bans] == [(q["topic_id"], q["type"])]
    for seed in range(40):
        assert all((x["topic_id"], x["type"]) != (q["topic_id"], q["type"])
                   for x in build(seed, banned={(q["topic_id"], q["type"])}))


def test_interest_moves_topics_up(api):
    params = {**learning.initial(), "kind.sport": 3.0}
    place = lambda p: [t["kind"] for t in generator.suggest(POOL, p)].index("sport")
    assert place(params) < place(learning.initial())


def test_editing_and_bad_input(api):
    quiz = new_quiz(api, 4)
    before = api.get(f"/api/quizzes/{quiz}").json()["questions"]
    after = api.post(f"/api/quizzes/{quiz}/questions/{before[1]['id']}/replace").json()["questions"]
    assert len(after) == 4 and after[1]["id"] != before[1]["id"]
    assert len(api.delete(f"/api/quizzes/{quiz}/questions/{after[0]['id']}").json()["questions"]) == 3
    assert api.post("/api/quizzes", json={"topic_ids": ["Q1"], "count": 5}).status_code == 422
    assert api.post("/api/topics", json={"date": "2026-12-09", "views": {}, "pages": [], "facts": {}}).status_code == 422
    assert api.get("/api/topics").json()["source"] == "sample"
    assert api.get("/api/quizzes/nope").status_code == 404


def test_scripts_have_js_type(api):
    assert api.get("/static/app.js").headers["content-type"].startswith("text/javascript")
