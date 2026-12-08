"""NIVEAU 3 — Conseiller : rapports Discord calmes et structurés."""
from __future__ import annotations

import os

import requests

from config import WEBHOOK_LOGS_ENV, WEBHOOK_PEA_ENV
from engine.pea_planner import FAVORABLE, INSUFFICIENT, OVERHEATED, Plan

COLORS = {FAVORABLE: 0x2ECC71, OVERHEATED: 0xE67E22, INSUFFICIENT: 0x3498DB}
TITLES = {"midday": "Point mi-séance", "close": "Bilan de clôture",
          "weekly": "Bilan hebdomadaire — préparation de l'ordre mensuel"}
DISCLAIMER = "Outil pédagogique, pas un conseil en investissement. Vérifie frais et éligibilité PEA chez ton courtier."


def eur(x: float) -> str:
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _table(evals) -> str:
    lines = [f"{'Ticker':<8} {'Prix':>8} {'Parts':>5} {'Score':>5} {'RSI':>4}"]
    for e in evals:
        rsi = f"{e.snap.rsi14:.0f}" if e.snap.rsi14 is not None else "-"
        lines.append(f"{e.snap.ticker:<8} {e.snap.price:>7.2f}€ {e.parts:>5} {e.score:>5.0f} {rsi:>4}")
    return "```\n" + "\n".join(lines) + "\n```"


def build_embeds(plan: Plan, macro: list, mode: str) -> list[dict]:
    best = plan.best
    desc = [f"**{plan.global_label}**", ""]
    if best:
        s = best.snap
        desc += [
            f"🎯 Actif suggéré : **{s.name}** (`{s.ticker}`)",
            f"💶 Prix d'une part : **{eur(s.price)}**",
            f"🧮 {plan.budget:.0f} € → **{best.parts} part(s)** = {eur(best.invested)} "
            f"(reliquat {eur(best.residual)})",
            f"🧾 Frais estimés : {eur(best.fee)} ({best.fee_pct:.2f} %)",
            f"📝 {best.note}",
        ]
        if best.hint:
            desc.append(f"ℹ️ {best.hint}")
    else:
        desc.append("Aucun actif de la liste n'est accessible avec cette enveloppe.")
    if plan.global_status == OVERHEATED:
        fb = plan.etf_fallback
        name = fb.snap.ticker if fb else "un ETF large"
        desc.append(f"\n⏳ Sans repli d'ici le **{plan.deadline:%d/%m}**, exécute quand même sur "
                    f"`{name}` : la régularité prime sur le timing.")
    else:
        desc.append(f"\n📆 Date limite d'exécution ce mois-ci : **{plan.deadline:%d/%m/%Y}**")
    for w in plan.warnings:
        desc.append(f"⚠️ {w}")

    n_rows = {"midday": 3, "close": 5, "weekly": len(plan.evaluations)}[mode]
    fields = [{"name": "Classement (score de stabilité & opportunité /100)",
               "value": _cut(_table(plan.evaluations[:n_rows]), 1024)}]

    if mode == "weekly":
        hints = [f"• `{e.snap.ticker}` : {e.hint}" for e in plan.evaluations if e.hint]
        if hints:
            fields.append({"name": "Regroupement / reliquats", "value": _cut("\n".join(hints), 1024)})
        fields.append({"name": "Checklist avant l'ordre mensuel", "value": (
            "1. Confirmer le virement de l'enveloppe sur le PEA\n"
            "2. Vérifier les frais affichés chez le courtier\n"
            "3. Passer **un seul ordre** (limite ou au marché, selon ta préférence)\n"
            "4. Noter prix, parts et frais dans ton suivi")})

    embeds = [{
        "title": f"📅 PEA {plan.month_label} — {TITLES[mode]}",
        "description": _cut("\n".join(desc), 4000),
        "color": COLORS[plan.global_status], "fields": fields,
        "footer": {"text": DISCLAIMER},
    }]

    if mode in ("close", "weekly") and macro:
        shown = macro[: 3 if mode == "close" else 5]
        lines = [f"• **{m.source}** — [{_cut(m.title, 140)}]({m.link})" if m.link
                 else f"• **{m.source}** — {_cut(m.title, 140)}" for m in shown]
        embeds.append({"title": "🌍 Contexte macro (sans bruit)",
                       "description": _cut("\n".join(lines), 4000), "color": 0x95A5A6})

    return embeds


def _post(webhook: str, payload: dict) -> None:
    resp = requests.post(webhook, json=payload, timeout=20)
    resp.raise_for_status()


def send_report(plan: Plan, macro: list, mode: str, extra_embeds: list[dict] | None = None) -> None:
    embeds = build_embeds(plan, macro, mode)
    extra_embeds = extra_embeds or []
    webhook = os.getenv(WEBHOOK_PEA_ENV, "").strip()
    if not webhook:
        if os.getenv("GITHUB_ACTIONS") == "true":
            raise RuntimeError(f"{WEBHOOK_PEA_ENV} manquant dans les Secrets GitHub")
        print(f"[dry-run] {WEBHOOK_PEA_ENV} absent. Contenu :")
        for e in embeds + extra_embeds:
            print("\n#", e["title"], "\n", e.get("description", ""))
            for f in e.get("fields", []):
                print(f"-- {f['name']}\n{f['value']}")
        return
    _post(webhook, {"username": "PEA Discipline", "embeds": embeds})
    if extra_embeds:  # message séparé : évite le plafond de 6000 caractères par message
        _post(webhook, {"username": "PEA Mentor", "embeds": extra_embeds})


def send_errors(errors: list[str]) -> None:
    if not errors:
        return
    body = "\n".join(errors)
    webhook = os.getenv(WEBHOOK_LOGS_ENV, "").strip()
    if not webhook:
        print("[logs]", body)
        return
    try:
        _post(webhook, {"username": "PEA Logs",
                        "content": _cut("⚠️ **Erreurs PEA**\n```\n" + body + "\n```", 1900)})
    except Exception as exc:  # noqa: BLE001
        print("Impossible d'envoyer les logs :", exc)