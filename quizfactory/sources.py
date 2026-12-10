"""Популярные темы: топ просмотров русской Википедии за вчера + факты из Wikidata.

Сами запросы делает страница в браузере (static/wiki.js): API Викимедиа открыт для браузерных приложений,
а серверным клиентам без контакта владельца отвечает 403. Сюда приходят сырые ответы, здесь их фильтруем и проверяем.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

SAMPLE_FILE = Path(__file__).parent / "sample" / "topics.json"
MIN_TOPICS = 12

# В топ Википедии попадает всё подряд. Для викторины это не темы.
UNSAFE = re.compile(
    r"самоуб|суицид|порно|эротич|секс|половой|проститу|наркот|даркнет|террор|теракт|экстремис|убий|маньяк|"
    r"насил|казн|геноцид|нацист|холокост|войн|вторжен|военн|вооруж|боев|катастроф|крушен|пыт[ко]|"
    r"политич|политик|партийн|президент|премьер-министр|диктатор|революцион|депутат|губернатор|"
    r"государственный деят|государственная деят|военачальник|генерал|преступ|онлайн-казино|букмекер|торрент|пират|"
    r"гибел|погиб|ракет|федеральное бюро|правительственн|\bсталин|\bгитлер|imgsrc", re.I)
DISPUTED = re.compile(r"оккупир|аннекс|непризнанн|частично признанн|спорн|контролируе|запорож|донецк|луганск|херсон|\bкрым", re.I)
NOT_TOPIC = re.compile(r"^(список|смерти в|умершие)|\(значения\)|^\d{4} год|^[IVXLC]+ век", re.I)
SKIP_INSTANCES = {"Q4167410", "Q13406463", "Q14795564", "Q577", "Q3186692", "Q4167836"}

KINDS = {
    "screen": "Кино и сериалы",
    "actors": "Актёры и режиссёры",
    "music": "Музыка",
    "sport": "Спорт",
    "games": "Игры",
    "places": "Места",
    "people": "Другие люди",
    "other": "Всё остальное",
}
KIND_RULES = {
    "person": [
        ("music", r"музык|пев[еи]ц|певица|рэп|композитор|гитарист|автор песен|диджей"),
        ("actors", r"акт[её]р|актриса|режисс|сценарист|телеведущ|комик|юморист|блогер|модель"),
        ("sport", r"спортс|футбол|хокке|теннис|шахмат|фигурист|бо[ек]с|боец|гонщик|тренер|баскет|биатлон|легкоатлет"),
    ],
    "thing": [
        ("games", r"компьютерная игра|видеоигр|серия игр|игра в жанре|шутер"),
        ("screen", r"фильм|сериал|мультф|аниме|телепередач|телешоу|ситком|кинокомикс|медиафраншиз"),
        ("music", r"групп[аы]$|музыкальн|рок-групп|альбом|песня|сингл"),
        ("sport", r"чемпионат|футбольн|хоккейн|спортив|турнир|матч|кубок"),
        ("places", r"город|страна|государство|столица|остров|река|озеро|пос[её]лок|село|область|край|республика"),
    ],
}


class SourceError(RuntimeError):
    pass


def display_title(title: str, is_person: bool) -> str:
    """«Макаревич, Андрей Вадимович» → «Андрей Макаревич», «Сталин (сериал)» → «Сталин»."""
    title = re.sub(r"\s*\([^)]*\)$", "", title.replace("_", " ")).strip()
    if is_person and ", " in title:
        last, first = title.split(", ", 1)
        return f"{first.split()[0]} {last}"
    return title


def classify(description: str, extract: str, is_person: bool) -> str:
    text = description or extract[:160]
    hits = [(m.start(), kind) for kind, pattern in KIND_RULES["person" if is_person else "thing"]
            if (m := re.search(pattern, text, re.I))]
    if hits:
        return min(hits)[1]  # «актриса, певица» это актриса: важнее то, что названо первым
    return "people" if is_person else "other"


def _time(values: list) -> list[dt.date | int]:
    """Пары [время, точность]: date при точности до дня, int при точности до года. Грубее года и до н. э. не берём."""
    out: list[dt.date | int] = []
    for time, precision in values:
        if time.startswith("-"):
            continue
        year, month, day = (int(x) for x in time[:10].split("-"))
        if precision >= 11:
            out.append(dt.date(year, month, day))
        elif precision >= 9:
            out.append(year)
    return out


def _year(value: dt.date | int) -> int:
    return value if isinstance(value, int) else value.year


def build_topic(page: dict, facts: dict, views: int, today: dt.date) -> dict | None:
    """Собирает тему или возвращает None, если она не годится для викторины."""
    title = page["title"]
    extract = re.sub(r"\s+", " ", (page.get("extract") or "").replace("́", "")).strip()
    description = page.get("description") or ""
    if len(extract) < 120 or NOT_TOPIC.search(title) or "disambiguation" in page.get("pageprops", {}):
        return None
    if description.startswith(("список", "статья-список", "будущий")) or DISPUTED.search(f"{title} {extract}"):
        return None
    if UNSAFE.search(f"{title} {description} {extract[:400]}"):
        return None
    instances = set(facts.get("P31", []))
    if instances & SKIP_INSTANCES:
        return None
    is_person = "Q5" in instances
    died = _time(facts.get("P570", []))
    if any(_year(d) >= today.year - 1 for d in died):
        return None  # про недавно умерших не шутим и не спрашиваем

    kind = classify(description, extract, is_person)
    prop = "P569" if is_person else "P577" if kind in ("screen", "games") else None
    dates = _time(facts.get(prop, [])) if prop else []
    if any(_year(d) > today.year or (isinstance(d, dt.date) and d > today) for d in dates[:1]):
        return None  # ещё не вышло, факты поменяются
    years = sorted({_year(d) for d in dates})
    # Год берём, только если Wikidata и текст статьи сходятся.
    year = next((y for y in years[:1] if re.search(rf"\b{y}\b", extract)), None)
    genders = facts.get("P21", [])
    return {
        "id": page["pageprops"]["wikibase_item"],
        "title": title,
        "name": display_title(title, is_person),
        "kind": kind,
        "person": is_person,
        "gender": "f" if "Q6581072" in genders else "m" if "Q6581097" in genders else None,
        "description": description,
        "extract": extract[:900],
        "year": year,
        "views": views,
        "image": (page.get("thumbnail") or {}).get("source"),
        "url": "https://ru.wikipedia.org/wiki/" + title.replace(" ", "_"),
    }


def build_topics(raw: dict, today: dt.date | None = None) -> dict:
    """raw: {"date", "views": {заголовок: просмотры}, "pages": [...], "facts": {Q-id: {свойство: [...]}}}."""
    today = today or dt.date.today()
    topics: dict[str, dict] = {}
    try:
        day = dt.date.fromisoformat(raw["date"])
        for page in raw["pages"]:
            qid = page.get("pageprops", {}).get("wikibase_item")
            if not qid:
                continue
            topic = build_topic(page, raw["facts"].get(qid, {}), int(raw["views"].get(page["title"], 0)), today)
            if topic:
                topics.setdefault(qid, topic)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise SourceError("ответ Википедии не удалось разобрать") from exc
    if len(topics) < MIN_TOPICS:
        raise SourceError("после фильтра осталось слишком мало тем")
    ordered = sorted(topics.values(), key=lambda t: -t["views"])
    return {"date": day.isoformat(), "source": "live", "checked": len(raw["pages"]), "topics": ordered}


def load_sample() -> dict:
    return {**json.loads(SAMPLE_FILE.read_text(encoding="utf-8")), "source": "sample"}
