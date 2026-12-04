"""NIVEAU 2 — Catalogue des conseils / mots du jour (déterministe, sans LLM).

Un conseil = un déclencheur (pertinence 0-100 d'après les données réelles du jour)
+ un rendu avec plusieurs variantes de formulation (rotation pour éviter le mot à mot répété).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Optional

from engine.pea_planner import FAVORABLE, INSUFFICIENT, OVERHEATED, Evaluation, Plan


def _eur(x: float) -> str:
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


@dataclass
class TipCtx:
    plan: Plan
    mode: str
    today: date
    macro: list

    @property
    def best(self) -> Optional[Evaluation]:
        return self.plan.best

    @property
    def evals(self) -> list[Evaluation]:
        return self.plan.evaluations

    @property
    def budget(self) -> float:
        return self.plan.budget

    def days_left(self) -> int:
        d, n = self.today, 0
        while d <= self.plan.deadline:
            n += d.weekday() < 5
            d += timedelta(days=1)
        return n


Trigger = Callable[[TipCtx], tuple[float, str]]       # (pertinence, raison)
Render = Callable[[TipCtx, int], tuple[str, str]]     # (titre court, texte)


@dataclass(frozen=True)
class TipDef:
    id: str
    category: str       # "calendrier" | "marché" | "frais" | "discipline" | "contexte"
    cooldown: int       # jours avant de pouvoir le reproposer
    trigger: Trigger
    render: Render


def _v(v: int, options: list[str]) -> str:
    return options[v % len(options)]


# ------------------------------------------------------------------ calendrier
def t_deadline(c: TipCtx):
    n = c.days_left()
    if c.best and n <= 5:
        return (95 if n <= 2 else 88), f"{n} jour(s) ouvré(s) avant la date limite"
    return 0, ""


def r_deadline(c: TipCtx, v: int):
    b, n = c.best, c.days_left()
    return "Prépare ton ordre du mois", _v(v, [
        f"Il reste {n} jour(s) ouvré(s) avant le {c.plan.deadline:%d/%m}. Ordre prévu : {b.parts} part(s) de {b.snap.ticker} ≈ {_eur(b.invested)}, frais ≈ {_eur(b.fee)}.",
        f"Date limite le {c.plan.deadline:%d/%m} ({n} jour(s) ouvré(s)). Si tu achètes : {b.snap.ticker}, {b.parts} part(s), un seul ordre.",
        f"Fin de mois proche ({n} jour(s) ouvré(s)). Vérifie le virement, puis exécute {b.parts} part(s) de {b.snap.ticker} en une fois.",
    ])


def t_month_start(c: TipCtx):
    return (70, "début de mois") if c.today.day <= 7 else (0, "")


def r_month_start(c: TipCtx, v: int):
    return "Nouveau mois, nouvelle enveloppe", _v(v, [
        f"Vérifie que {c.budget:.0f} € sont virés sur le PEA. Rien ne presse : tu as jusqu'au {c.plan.deadline:%d/%m} pour exécuter.",
        f"Le mois démarre : enveloppe de {c.budget:.0f} €, un seul ordre prévu avant le {c.plan.deadline:%d/%m}. Inutile de te précipiter.",
    ])


def t_friday(c: TipCtx):
    return (80, "vendredi, avant le week-end") if c.mode == "weekly" else (0, "")


def r_friday(c: TipCtx, v: int):
    return "Avant le week-end", _v(v, [
        "Relis ton plan maintenant. Aucun ordre ne doit se décider sur une news du week-end.",
        "Fin de semaine : note ce que tu comptes faire, puis ferme l'appli. Le plan décide, pas l'humeur.",
        "Vendredi soir : si tu as un doute, écris-le plutôt que d'agir. Tu relis lundi à froid.",
    ])


def t_mid_month(c: TipCtx):
    return (40, "milieu de mois") if 12 <= c.today.day <= 20 else (0, "")


def r_mid_month(c: TipCtx, v: int):
    return "Milieu de mois : rien d'obligatoire", _v(v, [
        f"Tu n'as aucun ordre à passer aujourd'hui. L'exécution est prévue avant le {c.plan.deadline:%d/%m}.",
        "Pas d'urgence : un DCA se joue sur un seul ordre par mois, pas sur la surveillance quotidienne.",
    ])


# ------------------------------------------------------------------ marché
def t_overheat(c: TipCtx):
    if c.plan.global_status == OVERHEATED and c.best:
        return 85, "marché en surchauffe"
    return 0, ""


def r_overheat(c: TipCtx, v: int):
    b = c.best
    return "Surchauffe : patience encadrée", _v(v, [
        f"{b.snap.ticker} : {b.note}. Tu peux attendre un léger repli, mais pas au-delà du {c.plan.deadline:%d/%m}.",
        f"Signal de prudence sur {b.snap.ticker} ({b.note}). Si rien ne bouge d'ici le {c.plan.deadline:%d/%m}, exécute quand même.",
    ])


def t_favorable(c: TipCtx):
    if c.plan.global_status == FAVORABLE and c.best and c.days_left() > 5:
        return 60, "fenêtre favorable"
    return 0, ""


def r_favorable(c: TipCtx, v: int):
    b = c.best
    return "Fenêtre favorable", _v(v, [
        f"{b.snap.ticker} : {b.note}. Rien ne t'oblige à attendre : {b.parts} part(s) en un seul ordre suffisent.",
        f"Aucun signal de surchauffe sur {b.snap.ticker}. Tu peux exécuter dès que tu le souhaites, sans fractionner.",
    ])


def t_big_move(c: TipCtx):
    movers = [e for e in c.evals if e.snap.change_1d is not None and abs(e.snap.change_1d) >= 2.5]
    if movers:
        e = max(movers, key=lambda x: abs(x.snap.change_1d))
        return 70, f"{e.snap.ticker} {e.snap.change_1d:+.1f} % aujourd'hui".replace(".", ",")
    return 0, ""


def r_big_move(c: TipCtx, v: int):
    e = max((e for e in c.evals if e.snap.change_1d is not None), key=lambda x: abs(x.snap.change_1d))
    chg = f"{e.snap.change_1d:+.1f} %".replace(".", ",")
    return "Gros mouvement du jour : respire", _v(v, [
        f"{e.snap.ticker} varie de {chg} aujourd'hui. Un jour ne change pas ton plan mensuel : regarde le RSI et la tendance, pas la couleur.",
        f"{e.snap.ticker} : {chg}. Ce genre de séance arrive régulièrement. Ton ordre reste unique et planifié.",
    ])


def t_low_rsi(c: TipCtx):
    low = [e for e in c.evals if e.snap.rsi14 is not None and e.snap.rsi14 <= 35 and e.parts >= 1]
    if low:
        e = min(low, key=lambda x: x.snap.rsi14)
        return 72, f"RSI {e.snap.rsi14:.0f} sur {e.snap.ticker}"
    return 0, ""


def r_low_rsi(c: TipCtx, v: int):
    e = min((e for e in c.evals if e.snap.rsi14 is not None and e.parts >= 1), key=lambda x: x.snap.rsi14)
    return "Repli marqué ≠ aubaine automatique", _v(v, [
        f"{e.snap.ticker} a un RSI de {e.snap.rsi14:.0f} : il a reculé. Vérifie qu'il reste dans sa tendance de fond (MM200) avant de t'y intéresser.",
        f"RSI {e.snap.rsi14:.0f} sur {e.snap.ticker}. Un repli peut être une opportunité ou le début d'une baisse durable : privilégie les ETF larges.",
    ])


def t_below_mm200(c: TipCtx):
    below = [e for e in c.evals if e.snap.mm200 and e.snap.price < e.snap.mm200]
    if below:
        e = min(below, key=lambda x: x.snap.price / x.snap.mm200)
        return 62, f"{e.snap.ticker} sous sa MM200"
    return 0, ""


def r_below_mm200(c: TipCtx, v: int):
    e = min((e for e in c.evals if e.snap.mm200 and e.snap.price < e.snap.mm200), key=lambda x: x.snap.price / x.snap.mm200)
    gap = f"{(e.snap.price / e.snap.mm200 - 1) * 100:.1f} %".replace(".", ",")
    return "Sous la tendance de fond", _v(v, [
        f"{e.snap.ticker} est {gap} sous sa MM200. Le moteur le pénalise : inutile de le « récupérer » par réflexe.",
        f"{e.snap.ticker} évolue sous sa MM200 ({gap}). Pour un petit budget, mieux vaut rester sur un ETF large en tendance saine.",
    ])


def t_calm(c: TipCtx):
    quiet = all(e.snap.change_1d is None or abs(e.snap.change_1d) < 1.5 for e in c.evals)
    if quiet and c.plan.global_status == FAVORABLE:
        return 50, "journée sans signal"
    return 0, ""


def r_calm(c: TipCtx, v: int):
    return "Journée sans signal", _v(v, [
        "Rien à faire aujourd'hui, et c'est exactement le but d'un DCA : peu de décisions, beaucoup de régularité.",
        "Marché calme, plan inchangé. Un bon investisseur régulier s'ennuie souvent : c'est bon signe.",
    ])


# ------------------------------------------------------------------ frais / budget
def t_fee_high(c: TipCtx):
    b = c.best
    return (75, f"frais ≈ {b.fee_pct:.2f} %".replace(".", ",")) if b and b.fee_pct >= 0.9 else (0, "")


def r_fee_high(c: TipCtx, v: int):
    b = c.best
    pct = f"{b.fee_pct:.2f} %".replace(".", ",")
    return "Les frais pèsent sur un petit ordre", _v(v, [
        f"Ton ordre coûte ≈ {_eur(b.fee)} ({pct}). Ne multiplie pas les ordres : chaque minimum de frais s'ajoute.",
        f"{pct} de frais sur {_eur(b.invested)}. Si le tarif de ton courtier est négociable ou dégressif, c'est le moment de comparer.",
    ])


def t_residual(c: TipCtx):
    b = c.best
    return (58, f"reliquat de {_eur(b.residual)}") if b and b.residual >= 0.08 * c.budget else (0, "")


def r_residual(c: TipCtx, v: int):
    b = c.best
    return "Le reliquat n'est pas perdu", _v(v, [
        f"{_eur(b.residual)} ne servent pas ce mois-ci. Ils restent sur ton PEA : enveloppe du prochain mois ≈ {_eur(c.budget + b.residual)}.",
        f"Reliquat de {_eur(b.residual)} : ne force pas une part de plus. Il s'ajoutera naturellement à ton prochain versement.",
    ])


def t_grouping(c: TipCtx):
    ins = [e for e in c.evals if e.status == INSUFFICIENT and "Regrouper" in e.hint]
    return (50, f"{ins[0].snap.ticker} hors budget mensuel") if ins else (0, "")


def r_grouping(c: TipCtx, v: int):
    e = next(e for e in c.evals if e.status == INSUFFICIENT and "Regrouper" in e.hint)
    return "Part plus chère que l'enveloppe", _v(v, [
        f"{e.snap.ticker} coûte {_eur(e.snap.price)} la part. {e.hint}",
        f"Pour {e.snap.ticker} ({_eur(e.snap.price)}), regrouper les mois est possible. {e.hint}",
    ])


def t_stock_best(c: TipCtx):
    b = c.best
    return (70, f"{b.snap.ticker} est une action seule") if b and b.snap.kind == "ACTION" else (0, "")


def r_stock_best(c: TipCtx, v: int):
    b = c.best
    return "Action individuelle : reste mesuré", _v(v, [
        f"{b.snap.ticker} passe devant aujourd'hui, mais une seule société concentre le risque. Garde un cœur d'ETF larges.",
        f"Suggestion du jour : {b.snap.ticker}. Une ligne d'action doit rester minoritaire face à tes ETF.",
    ])


def t_close_scores(c: TipCtx):
    if len(c.evals) >= 2 and c.evals[0].score - c.evals[1].score < 4:
        return 48, "scores très proches"
    return 0, ""


def r_close_scores(c: TipCtx, v: int):
    a, b = c.evals[0], c.evals[1]
    return "Deux actifs au coude à coude", _v(v, [
        f"{a.snap.ticker} ({a.score:.0f}) et {b.snap.ticker} ({b.score:.0f}) sont presque à égalité. Prends le plus simple et le moins cher à acheter.",
        f"Écart de {a.score - b.score:.0f} pt(s) entre {a.snap.ticker} et {b.snap.ticker} : pas de vainqueur net, ne perds pas de temps à arbitrer.",
    ])


# ------------------------------------------------------------------ contexte macro
def t_macro(c: TipCtx):
    inst = [m for m in (c.macro or []) if getattr(m, "source", "") in ("BCE", "Fed")]
    return (65, f"actu {inst[0].source} du jour") if inst else (0, "")


def r_macro(c: TipCtx, v: int):
    m = next(m for m in c.macro if m.source in ("BCE", "Fed"))
    t = m.title if len(m.title) <= 110 else m.title[:109] + "…"
    return "Taux et banques centrales : bruit ou signal ?", _v(v, [
        f"« {t} » ({m.source}). Une décision de taux bouge le court terme ; elle ne change pas ton ordre mensuel.",
        f"Actualité {m.source} : {t}. Garde le cap : ton plan ne dépend pas d'une réunion de banque centrale.",
    ])


# ------------------------------------------------------------------ évergreen (jours sans signal)
def _ev(id_: str, headline: str, variants: list[str], cooldown: int = 30) -> TipDef:
    def trig(c: TipCtx):
        return 20, "rappel de méthode"

    def rend(c: TipCtx, v: int):
        b = c.best
        fee12 = f"{12 * b.fee:.0f}" if b else "12"
        txt = _v(v, variants).format(
            budget=f"{c.budget:.0f}", yearly=f"{c.budget * 12:.0f}",
            deadline=f"{c.plan.deadline:%d/%m}", ticker=b.snap.ticker if b else "ton ETF",
            fee12=fee12)
        return headline, txt
    return TipDef(id_, "discipline", cooldown, trig, rend)


EVERGREEN = [
    _ev("ev_un_ordre", "Un ordre, une date", [
        "Fixe-toi une date d'exécution avant le {deadline} et tiens-la. Une décision prise à l'avance vaut mieux qu'une décision prise sous stress.",
        "Un seul ordre de ton enveloppe de {budget} € : simple à exécuter, simple à suivre, frais minimaux.",
        "Choisis ton jour d'achat du mois (avant le {deadline}) et note-le. Moins de choix = moins d'erreurs.",
    ]),
    _ev("ev_pas_de_news", "Pas d'ordre sous le coup d'une news", [
        "Une actualité spectaculaire n'est pas un signal d'achat. Si tu doutes, reviens à ton plan et à ta date limite du {deadline}.",
        "Les titres choc sont faits pour être cliqués, pas pour guider ton PEA. Ton ordre reste celui prévu.",
    ]),
    _ev("ev_precaution", "L'épargne de précaution d'abord", [
        "N'investis en PEA que de l'argent dont tu n'auras pas besoin de sitôt. Ton fonds d'urgence reste à côté, disponible.",
        "Avant d'augmenter ton enveloppe de {budget} €, vérifie que ton épargne de précaution est en place.",
    ], 45),
    _ev("ev_consultation", "Regarde moins, comprends mieux", [
        "Consulter les cours tous les jours ne rend pas plus performant, seulement plus nerveux. Un bilan par semaine suffit.",
        "Ton plan est mensuel. Tu peux laisser le marché tranquille entre deux ordres.",
    ]),
    _ev("ev_frais", "Les frais, le seul rendement certain", [
        "À environ {fee12} € de frais par an pour 12 ordres, chaque ordre évité (regroupement) est un gain sûr.",
        "Tu ne contrôles ni le marché ni les dividendes, mais tu contrôles tes frais : un ordre, un courtier comparé.",
    ]),
    _ev("ev_regularite", "La régularité bat le timing", [
        "12 versements de {budget} € = {yearly} € investis dans l'année. Sauter des mois pour « mieux viser » affaiblit le plan.",
        "Un DCA n'est efficace que s'il est régulier. Mieux vaut un ordre moyen chaque mois qu'un ordre parfait de temps en temps.",
    ]),
    _ev("ev_horizon", "Pense en années, pas en jours", [
        "Le PEA récompense la durée (5 ans pour la fiscalité). Un mauvais mois n'est qu'un point sur une longue courbe.",
        "Ton horizon est de plusieurs années : les variations d'aujourd'hui servent surtout à acheter à prix variés.",
    ], 45),
    _ev("ev_journal", "Note tes ordres", [
        "Après chaque achat : date, actif, parts, prix, frais. Dans un an, tu verras ton vrai prix de revient.",
        "Un journal d'ordres de 4 colonnes suffit. Ce que tu ne notes pas, tu l'oublies.",
    ]),
]


CATALOG: list[TipDef] = [
    TipDef("deadline_close", "calendrier", 2, t_deadline, r_deadline),
    TipDef("month_start", "calendrier", 12, t_month_start, r_month_start),
    TipDef("friday_plan", "calendrier", 21, t_friday, r_friday),
    TipDef("mid_month", "calendrier", 14, t_mid_month, r_mid_month),
    TipDef("overheat_wait", "marché", 5, t_overheat, r_overheat),
    TipDef("favorable_go", "marché", 7, t_favorable, r_favorable),
    TipDef("big_move", "marché", 6, t_big_move, r_big_move),
    TipDef("low_rsi", "marché", 8, t_low_rsi, r_low_rsi),
    TipDef("below_mm200", "marché", 10, t_below_mm200, r_below_mm200),
    TipDef("calm_day", "marché", 8, t_calm, r_calm),
    TipDef("fee_high", "frais", 12, t_fee_high, r_fee_high),
    TipDef("residual", "frais", 12, t_residual, r_residual),
    TipDef("grouping", "frais", 14, t_grouping, r_grouping),
    TipDef("stock_best", "marché", 10, t_stock_best, r_stock_best),
    TipDef("close_scores", "marché", 12, t_close_scores, r_close_scores),
    TipDef("macro_rates", "contexte", 7, t_macro, r_macro),
] + EVERGREEN
BY_ID = {t.id: t for t in CATALOG}
