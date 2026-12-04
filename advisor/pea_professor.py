"""NIVEAU 3 — Le Professeur : une leçon concrète par bilan, sans répétition.

Principes : déterministe (aucun LLM), tolérant aux pannes (retourne None au pire),
historique JSON versionné dans le dépôt (data/lessons_history.json).
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from engine.lesson_catalog import BY_ID, CATALOG, LEVEL_NAMES, Ctx, LessonDef
from engine.pea_planner import Plan

HISTORY_PATH = Path(os.getenv("LESSONS_HISTORY_PATH", "data/lessons_history.json"))
REVIEW_COOLDOWN_DAYS = 45
MAX_HISTORY = 500
COLOR = 0x9B59B6


@dataclass
class Lesson:
    lesson_id: str
    title: str
    level: int
    reason: str
    focus: str
    concept: str
    application: str
    pitfall: str
    taught_count: int
    total: int
    is_review: bool
    already_recorded: bool
    mode: str
    day: str


# ----------------------------------------------------------------- historique
def _empty() -> dict:
    return {"version": 1, "lessons": []}


def load_history(path: Path = HISTORY_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("lessons"), list):
            raise ValueError("structure invalide")
        data["lessons"] = [x for x in data["lessons"] if isinstance(x, dict) and x.get("id") in BY_ID]
        data.setdefault("version", 1)
        return data
    except FileNotFoundError:
        return _empty()
    except Exception:  # noqa: BLE001  fichier corrompu : sauvegarde puis repart à zéro
        try:
            shutil.copy(path, path.with_suffix(".json.bak"))
        except Exception:  # noqa: BLE001
            pass
        return _empty()


def save_history(data: dict, path: Path = HISTORY_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["lessons"] = data["lessons"][-MAX_HISTORY:]
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)  # écriture atomique


def _last_taught(history: dict) -> dict[str, str]:
    last: dict[str, str] = {}
    for x in history["lessons"]:
        last[x["id"]] = str(x.get("date", ""))
    return last


# ----------------------------------------------------------------- sélection
def _build(defn: LessonDef, ctx: Ctx, history: dict, reason: str, focus: str,
           is_review: bool, recorded: bool) -> Lesson:
    concept, application, pitfall = defn.render(ctx)
    taught = len({x["id"] for x in history["lessons"]} | {defn.id})
    return Lesson(defn.id, defn.title, defn.level, reason, focus, concept, application, pitfall,
                  taught, len(CATALOG), is_review, recorded, ctx.mode, ctx.today.isoformat())


def select_lesson(plan: Plan, mode: str, today: date | None = None,
                  history: dict | None = None) -> Optional[Lesson]:
    """Choisit la leçon du jour. Pure : n'écrit rien. Retourne None si rien à enseigner."""
    today = today or date.today()
    history = history if history is not None else load_history()
    ctx = Ctx(plan, mode, today)
    last = _last_taught(history)
    taught_ids = set(last)

    # 1) Une seule leçon par jour : le bilan hebdo réutilise celle déjà donnée aujourd'hui.
    for x in reversed(history["lessons"]):
        if x.get("date") == today.isoformat():
            defn = BY_ID[x["id"]]
            _, focus, reason = defn.trigger(ctx)
            return _build(defn, ctx, history, reason, focus, x.get("review", False), True)

    # 2) Leçons nouvelles dont les prérequis sont acquis.
    candidates = []
    for defn in CATALOG:
        if defn.id in taught_ids or not all(p in taught_ids for p in defn.prereqs):
            continue
        rel, focus, reason = defn.trigger(ctx)
        candidates.append((rel - 10 * (defn.level - 1), -CATALOG.index(defn), defn, focus, reason))
    if candidates:
        _, _, defn, focus, reason = max(candidates, key=lambda c: (c[0], c[1]))
        return _build(defn, ctx, history, reason, focus, False, False)

    # 3) Tout est vu : rappel uniquement au bilan hebdo (le coach prend le relais les autres jours).
    if mode != "weekly":
        return None
    reviews = []
    for defn in CATALOG:
        days = (today - date.fromisoformat(last[defn.id])).days if last.get(defn.id) else 999
        if days < REVIEW_COOLDOWN_DAYS:
            continue
        rel, focus, reason = defn.trigger(ctx)
        reviews.append((rel + min(days, 180) / 10, defn, focus, reason))
    if reviews:
        _, defn, focus, reason = max(reviews, key=lambda r: r[0])
        return _build(defn, ctx, history, reason, focus, True, False)
    return None


def record_lesson(lesson: Lesson, path: Path = HISTORY_PATH) -> bool:
    """Enregistre la leçon (appelé APRÈS l'envoi réussi). Retourne True si écrit."""
    if lesson.already_recorded or os.getenv("PROFESSOR_RECORD", "0") != "1":
        return False
    history = load_history(path)
    history["lessons"].append({"id": lesson.lesson_id, "date": lesson.day, "mode": lesson.mode,
                               "focus": lesson.focus, "review": lesson.is_review})
    save_history(history, path)
    return True


# ----------------------------------------------------------------- rendu Discord
def _cut(text: str, limit: int = 1024) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def to_embed(lesson: Lesson) -> dict:
    tag = "Rappel · " if lesson.is_review else ""
    focus = f" (`{lesson.focus}`)" if lesson.focus else ""
    return {
        "title": f"🎓 Le Professeur — {lesson.title}",
        "description": f"*Pourquoi aujourd'hui : {_cut(lesson.reason, 300)}*{focus}",
        "color": COLOR,
        "fields": [
            {"name": "💡 Le concept du jour", "value": _cut(lesson.concept)},
            {"name": "🔍 Application à tes chiffres", "value": _cut(lesson.application)},
            {"name": "⚠️ Le piège classique", "value": _cut(lesson.pitfall)},
        ],
        "footer": {"text": f"{tag}Leçon {lesson.taught_count}/{lesson.total} · "
                           f"Niveau {lesson.level} — {LEVEL_NAMES[lesson.level]}"},
    }


def teach(plan: Plan, mode: str, today: date | None = None) -> tuple[Optional[Lesson], Optional[dict], list[str]]:
    """Point d'entrée du pipeline. Ne lève jamais : retourne (leçon, embed, erreurs)."""
    try:
        lesson = select_lesson(plan, mode, today)
        if lesson is None:
            return None, None, []
        return lesson, to_embed(lesson), []
    except Exception as exc:  # noqa: BLE001
        return None, None, [f"[professeur] {type(exc).__name__}: {exc}"]
