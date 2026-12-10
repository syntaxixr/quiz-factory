"""Адаптация фабрики: чему она учится на ответах и правках.

Всё состояние это несколько чисел. Каждое правило меняет их явно и возвращает список изменений,
который сохраняется в журнал и показывается на экране.
"""
from __future__ import annotations

from .sources import KINDS

TYPES = {
    "about": "Узнай по описанию",
    "year": "Угадай год",
    "views": "Что читали чаще",
    "photo": "Кто на фото",
}
TARGET = 0.7          # хотим, чтобы верных ответов было около 70 %
ANSWER_STEP = 0.12
LIKE, DISLIKE, REMOVED, BROKEN = 1.2, 0.8, 0.9, 0.9
WEIGHT_MIN, WEIGHT_MAX = 0.3, 3.0
START_DIFFICULTY = 0.4


def initial() -> dict[str, float]:
    return {
        **{f"difficulty.{t}": START_DIFFICULTY for t in TYPES},
        **{f"type.{t}": 1.0 for t in TYPES},
        **{f"kind.{k}": 1.0 for k in KINDS},
    }


def label(param: str) -> str:
    group, key = param.split(".")
    if group == "difficulty":
        return f"Сложность вопросов «{TYPES[key]}»"
    if group == "type":
        return f"Частота вопросов «{TYPES[key]}»"
    return f"Интерес к темам «{KINDS[key]}»"


def _set(params: dict, param: str, value: float, low: float, high: float) -> list[dict]:
    before, after = params[param], round(min(high, max(low, value)), 4)
    if before == after:
        return []
    params[param] = after
    return [{"param": param, "label": label(param), "before": before, "after": after}]


def _scale(params: dict, param: str, factor: float) -> list[dict]:
    return _set(params, param, params[param] * factor, WEIGHT_MIN, WEIGHT_MAX)


def on_answer(params: dict, qtype: str, correct: bool) -> list[dict]:
    """Верный ответ поднимает сложность на 0,036, ошибка опускает на 0,084. Равновесие ровно на 70 % верных."""
    param = f"difficulty.{qtype}"
    return _set(params, param, params[param] + ANSWER_STEP * (int(correct) - TARGET), 0.0, 1.0)


def on_reaction(params: dict, reaction: str, qtype: str, kind: str) -> list[dict]:
    if reaction == "broken":
        return _scale(params, f"type.{qtype}", BROKEN)
    factor = LIKE if reaction == "like" else DISLIKE
    return _scale(params, f"type.{qtype}", factor) + _scale(params, f"kind.{kind}", factor)


def on_removed(params: dict, qtype: str) -> list[dict]:
    return _scale(params, f"type.{qtype}", REMOVED)
