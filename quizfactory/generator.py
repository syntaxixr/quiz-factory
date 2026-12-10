"""Сборка вопросов из тем. Без языковой модели: каждый факт взят из статьи и его можно открыть по ссылке."""
from __future__ import annotations

import random
import re
import uuid

MASK = "■■■■"
WORD = re.compile(r"[А-Яа-яЁёA-Za-z0-9-]+")


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def mask_title(text: str, topic: dict) -> str:
    """Убирает из подсказки слова названия во всех падежах: сравниваем по началу слова."""
    for word in set(WORD.findall(topic["title"] + " " + topic["name"])):
        if len(word) >= 5:
            text = re.sub(rf"\b{re.escape(word[:max(4, len(word) - 2)])}[\w-]*", MASK, text, flags=re.I)
        elif len(word) >= 3 and not word.isdigit():
            text = re.sub(rf"\b{re.escape(word)}\w{{0,2}}\b", MASK, text, flags=re.I)
    return re.sub(rf"{MASK}(?:[\s.«»]+{MASK})+", MASK, text)


def cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" .,;:(—") + "…"


def strip_brackets(text: str) -> str:
    while (shorter := re.sub(r"\s*\([^()]*\)", "", text)) != text:
        text = shorter
    return text.split(" (")[0]  # текст статьи обрезан, последняя скобка могла не закрыться


def human_date(iso: str) -> str:
    months = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    return f"{int(iso[8:10])} {months[int(iso[5:7]) - 1]} {iso[:4]}"


def clue(topic: dict, limit: int) -> str | None:
    """Текст статьи после первого тире: до него стоят имя, даты и варианты написания."""
    head, dash, tail = strip_brackets(topic["extract"]).partition(" — ")
    if not dash or len(head) > 160 or len(tail) < 60:
        return None
    text = cut(mask_title(tail, topic), limit)
    return text[0].upper() + text[1:] if text.count(MASK) <= 3 else None


def _too_close(text: str, other: dict) -> bool:
    """Подсказка почти целиком подходит и к другой теме: такой вариант сделал бы вопрос нечестным."""
    words = {w.lower()[:6] for w in WORD.findall(text) if len(w) > 3}
    there = {w.lower()[:6] for w in WORD.findall(other["extract"] + " " + other["description"])}
    return bool(words) and len(words & there) / len(words) >= 0.65


def distractors(topic: dict, pool: list[dict], difficulty: float, rng: random.Random, text: str = "") -> list[dict]:
    """Три неверных варианта. Чем выше сложность, тем больше они похожи на правильный."""
    others, names = [], {topic["name"].lower()}
    for other in pool:
        if other["person"] == topic["person"] and other["name"].lower() not in names and not _too_close(text, other):
            names.add(other["name"].lower())
            others.append(other)

    def likeness(other: dict) -> float:
        same_age = topic["year"] and other["year"] and abs(topic["year"] - other["year"]) <= 15
        return 2 * (other["kind"] == topic["kind"]) + 3 * (other["gender"] == topic["gender"]) + bool(same_age) \
            + rng.random() * 0.5

    others.sort(key=likeness, reverse=True)
    window = others[:round(lerp(20, 5, difficulty))]
    return rng.sample(window, 3) if len(window) >= 3 else []


def _question(qtype: str, topic: dict, prompt: str, options: list[str], answer: str, rng: random.Random, **extra) -> dict:
    rng.shuffle(options)
    return {
        "id": uuid.uuid4().hex[:10], "type": qtype, "topic_id": topic["id"], "topic": topic["name"],
        "kind": topic["kind"], "prompt": prompt, "text": "", "image": None, "options": options,
        "answer": options.index(answer), "explain": "", "url": topic["url"], "setup": "", **extra,
    }


def make_about(topic, pool, difficulty, rng, date):
    limit = round(lerp(300, 120, difficulty))
    text = clue(topic, limit)
    wrong = distractors(topic, pool, difficulty, rng, text) if text else []
    if not wrong:
        return None
    return _question("about", topic, "О ком речь?" if topic["person"] else "О чём речь?",
                     [topic["name"], *(w["name"] for w in wrong)], topic["name"], rng,
                     text=text, explain=cut(topic["extract"], 220), setup=f"подсказка до {limit} знаков")


def make_year(topic, pool, difficulty, rng, date):
    year = topic["year"]
    if not year:
        return None
    step = max(1, round(lerp(12, 1, difficulty)))
    shift = rng.randint(0, 3)  # верный год не должен всегда стоять в середине ряда
    latest = int(date[:4])
    while year + (3 - shift) * step > latest:
        shift += 1
        if shift > 3:
            return None
    options = [str(year + (i - shift) * step) for i in range(4)]
    if topic["person"]:
        verb = {"f": "В каком году родилась", "m": "В каком году родился"}.get(topic["gender"])
        prompt = f"{verb} {topic['name']}?" if verb else f"Год рождения: {topic['name']}"
    else:
        prompt = f"Год премьеры: «{topic['name']}»" if topic["kind"] == "screen" else f"Год выхода: «{topic['name']}»"
    question = _question("year", topic, prompt, options, str(year), rng, explain=cut(topic["extract"], 220),
                         setup=f"шаг между годами {step}")
    question["options"] = sorted(options)
    question["answer"] = question["options"].index(str(year))
    return question


def make_views(topic, pool, difficulty, rng, date):
    ratio = lerp(2.5, 1.15, difficulty)
    less, names = [], {topic["name"].lower()}
    for other in sorted(pool, key=lambda t: -t["views"]):
        if 0 < other["views"] <= topic["views"] / ratio and other["name"].lower() not in names:
            names.add(other["name"].lower())
            less.append(other)
    if len(less) < 6:
        return None
    wrong = rng.sample(less[:max(6, round(lerp(len(less), 6, difficulty)))], 3)
    ranked = sorted([topic, *wrong], key=lambda t: -t["views"])
    counts = ", ".join(f"{t['name']} {t['views']:,}".replace(",", " ") for t in ranked)
    return _question("views", topic, "Какую из этих статей в тот день открывали чаще?",
                     [t["name"] for t in ranked], topic["name"], rng, explain=f"Просмотры за {human_date(date)}: {counts}.",
                     setup=f"отрыв победителя минимум в {ratio:.1f} раза".replace(".", ","))


def make_photo(topic, pool, difficulty, rng, date):
    if not (topic["person"] and topic["image"]):
        return None
    wrong = distractors(topic, pool, difficulty, rng)
    if not wrong:
        return None
    return _question("photo", topic, "Кто на фото?", [topic["name"], *(w["name"] for w in wrong)], topic["name"], rng,
                     image=topic["image"], explain=cut(topic["extract"], 220),
                     setup="похожие варианты" if difficulty >= 0.6 else "варианты вразброс")


MAKERS = {"about": make_about, "year": make_year, "views": make_views, "photo": make_photo}


def make_question(topic: dict, pool: list[dict], params: dict, banned: set, date: str, rng: random.Random,
                  used: dict[str, int] | None = None) -> dict | None:
    """Тип вопроса выбирается по весам. Уже использованный в этой викторине тип становится вдвое реже."""
    used = used or {}
    types = [t for t in MAKERS if (topic["id"], t) not in banned]
    while types:
        weights = [params[f"type.{t}"] * 0.5 ** used.get(t, 0) for t in types]
        qtype = rng.choices(types, weights)[0]
        question = MAKERS[qtype](topic, pool, params[f"difficulty.{qtype}"], rng, date)
        if question:
            return question
        types.remove(qtype)
    return None


def build_quiz(topics: list[dict], pool: list[dict], count: int, params: dict, banned: set, date: str,
               rng: random.Random) -> list[dict]:
    """По кругу идём по выбранным темам. Одна тема не даёт два вопроса одного типа."""
    questions: list[dict] = []
    used: dict[str, int] = {}
    taken = set(banned)
    queue = rng.sample(topics, len(topics))
    while queue and len(questions) < count:
        rest = []
        for topic in queue:
            if len(questions) == count:
                break
            question = make_question(topic, pool, params, taken, date, rng, used)
            if question:
                questions.append(question)
                taken.add((topic["id"], question["type"]))
                used[question["type"]] = used.get(question["type"], 0) + 1
                rest.append(topic)
        queue = rest
    return questions


def suggest(topics: list[dict], params: dict) -> list[dict]:
    """Порядок тем на складе: просмотры, умноженные на выученный интерес к рубрике."""
    return sorted(topics, key=lambda t: -t["views"] * params[f"kind.{t['kind']}"])
