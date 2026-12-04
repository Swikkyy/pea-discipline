"""NIVEAU 3 — Le Coach : « mot du jour » (midi) et conseil du jour (bilans).

Déterministe, sans LLM. Anti-répétition : cooldown par conseil, variantes de formulation
en rotation, pénalité si même catégorie que la veille, un conseil différent à chaque envoi du jour.
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from engine.pea_planner import Plan
from engine.tip_catalog import BY_ID, CATALOG, TipCtx

HISTORY_PATH = Path(os.getenv("TIPS_HISTORY_PATH", "data/tips_history.json"))
MAX_HISTORY = 400
COLOR_MIDDAY, COLOR_EVENING = 0xF1C40F, 0x1ABC9C


@dataclass
class Tip:
    tip_id: str
    category: str
    headline: str
    body: str
    reason: str
    variant: int
    mode: str
    day: str


def load_history(path: Path = HISTORY_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("tips"), list):
            raise ValueError("structure invalide")
        data["tips"] = [x for x in data["tips"] if isinstance(x, dict) and x.get("id") in BY_ID]
        return data
    except FileNotFoundError:
        return {"version": 1, "tips": []}
    except Exception:  # noqa: BLE001
        try:
            shutil.copy(path, path.with_suffix(".json.bak"))
        except Exception:  # noqa: BLE001
            pass
        return {"version": 1, "tips": []}


def save_history(data: dict, path: Path = HISTORY_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["tips"] = data["tips"][-MAX_HISTORY:]
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def select_tip(plan: Plan, mode: str, macro: list | None = None, today: date | None = None,
               history: dict | None = None) -> Optional[Tip]:
    today = today or date.today()
    history = history if history is not None else load_history()
    ctx = TipCtx(plan, mode, today, macro or [])
    entries = history["tips"]
    iso = today.isoformat()

    last_day: dict[str, date] = {}
    uses: dict[str, int] = {}
    for x in entries:
        try:
            last_day[x["id"]] = date.fromisoformat(x["date"])
        except Exception:  # noqa: BLE001
            continue
        uses[x["id"]] = uses.get(x["id"], 0) + 1
    given_today = {x["id"] for x in entries if x.get("date") == iso}
    prev_cat = next((BY_ID[x["id"]].category for x in reversed(entries) if x.get("date") != iso), None)

    scored = []
    for idx, t in enumerate(CATALOG):
        if t.id in given_today:
            continue
        if t.id in last_day and (today - last_day[t.id]).days < t.cooldown:
            continue
        rel, reason = t.trigger(ctx)
        if rel <= 0:
            continue
        # Évergreen : plus il est ancien, plus il remonte ; les conseils de même catégorie que la veille reculent.
        age_bonus = min((today - last_day[t.id]).days, 60) / 6 if t.id in last_day else 10
        penalty = 12 if t.category == prev_cat else 0
        scored.append((rel + (age_bonus if t.id.startswith("ev_") else 0) - penalty, -idx, t, reason))
    if not scored:
        return None
    _, _, tdef, reason = max(scored, key=lambda s: (s[0], s[1]))
    variant = uses.get(tdef.id, 0)
    headline, body = tdef.render(ctx, variant)
    return Tip(tdef.id, tdef.category, headline, body, reason, variant, mode, iso)


def record_tip(tip: Tip, path: Path = HISTORY_PATH) -> bool:
    if os.getenv("PROFESSOR_RECORD", "0") != "1":
        return False
    data = load_history(path)
    data["tips"].append({"id": tip.tip_id, "date": tip.day, "mode": tip.mode,
                         "category": tip.category, "variant": tip.variant})
    save_history(data, path)
    return True


def to_embed(tip: Tip) -> dict:
    midday = tip.mode == "midday"
    return {
        "title": "☀️ Mot du jour" if midday else "🧭 Conseil du jour",
        "description": f"**{tip.headline}**\n{tip.body}",
        "color": COLOR_MIDDAY if midday else COLOR_EVENING,
        "footer": {"text": f"Basé sur : {tip.reason}"},
    }


def advise(plan: Plan, mode: str, macro: list | None = None,
           today: date | None = None) -> tuple[Optional[Tip], Optional[dict], list[str]]:
    """Ne lève jamais : retourne (conseil, embed, erreurs)."""
    try:
        tip = select_tip(plan, mode, macro, today)
        return (tip, to_embed(tip), []) if tip else (None, None, [])
    except Exception as exc:  # noqa: BLE001
        return None, None, [f"[coach] {type(exc).__name__}: {exc}"]
