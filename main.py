"""Orchestrateur PEA Discipline : N1 collecte → N2 planification → N3 rapport."""
from __future__ import annotations

import os
import sys
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

from config import TIMEZONE


def resolve_mode(now: datetime) -> str | None:
    forced = os.getenv("REPORT_MODE", "auto").strip().lower()
    if forced in ("midday", "close", "weekly"):
        return forced
    if now.weekday() >= 5:
        return None

    cron = os.getenv("SCHEDULE_CRON", "").strip()
    if cron:
        # Exécution planifiée : le créneau est déduit de l'heure UTC du cron qui a déclenché le run.
        # Tolère les retards de GitHub (jusqu'à 3 h) et écarte le cron « de l'autre saison ».
        try:
            parts = cron.split()
            cron_min, cron_hour = int(parts[0]), int(parts[1])
        except (ValueError, IndexError):
            return None
        offset = int(now.utcoffset().total_seconds() // 3600)  # 1 en hiver, 2 en été
        paris_hour = cron_hour + offset
        late = (now.hour * 60 + now.minute) - (paris_hour * 60 + cron_min)
        if not -10 <= late <= 180:
            return None
        if paris_hour == 14:
            return "midday"
        if paris_hour == 18:
            return "weekly" if now.weekday() == 4 else "close"
        return None

    # Lancement manuel en mode auto : fenêtres horaires.
    minutes = now.hour * 60 + now.minute
    if 14 * 60 <= minutes <= 16 * 60 + 30:
        return "midday"
    if 18 * 60 <= minutes <= 21 * 60:
        return "weekly" if now.weekday() == 4 else "close"
    return None


def main() -> int:
    from advisor.pea_coach import advise, record_tip
    from advisor.pea_professor import record_lesson, teach
    from advisor.pea_reporter import send_errors, send_report
    from collectors.macro_digest import collect_macro
    from collectors.pea_market_collector import collect_market
    from engine.pea_planner import build_plan

    now = datetime.now(ZoneInfo(TIMEZONE))
    mode = resolve_mode(now)
    if mode is None:
        print(f"Hors créneau ({now:%a %H:%M} Paris) — rien à faire.")
        return 0

    errors: list[str] = []
    try:
        snapshots, market_errors = collect_market()
        errors += market_errors
        if not snapshots:
            raise RuntimeError("Aucune donnée de marché récupérée.")

        macro = []
        if mode != "midday":
            macro, macro_errors = collect_macro(5)
            errors += macro_errors

        plan = build_plan(snapshots, today=now.date())

        # Professeur + Coach : jamais bloquants.
        #  - 14h30       : mot du jour
        #  - bilan soir  : leçon ; si aucune leçon à donner -> conseil du jour
        #  - vendredi    : leçon + conseil de la semaine
        lesson = tip = None
        extra: list[dict] = []
        if mode != "midday":
            lesson, lesson_embed, prof_errors = teach(plan, mode, today=now.date())
            errors += prof_errors
            if lesson_embed:
                extra.append(lesson_embed)
        if mode == "midday" or mode == "weekly" or lesson is None:
            tip, tip_embed, coach_errors = advise(plan, mode, macro, today=now.date())
            errors += coach_errors
            if tip_embed:
                extra.append(tip_embed)

        send_report(plan, macro, mode, extra_embeds=extra)
        print(f"OK — mode={mode}, {len(snapshots)} actifs, {len(macro)} actus, "
              f"leçon={lesson.lesson_id if lesson else '-'}, conseil={tip.tip_id if tip else '-'}")

        # Les historiques ne sont écrits qu'après un envoi réussi.
        for label, obj, fn in (("professeur", lesson, record_lesson), ("coach", tip, record_tip)):
            if obj:
                try:
                    fn(obj)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"[{label}] historique non enregistré : {exc}")
        send_errors(errors)
        return 0
    except Exception as exc:  # noqa: BLE001
        errors.append(f"[fatal] {type(exc).__name__}: {exc}\n{traceback.format_exc()[-1200:]}")
        send_errors(errors)
        return 1


if __name__ == "__main__":
    sys.exit(main())
