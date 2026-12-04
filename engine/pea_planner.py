"""NIVEAU 2 — Moteur d'ordre mensuel : score, statut d'allocation, leçon."""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from config import (BUDGET_MAX, FEE_MIN, FEE_PCT, GAP_MM50_OVERHEAT, GAP_MM200_OVERHEAT,
                    MONTHLY_BUDGET, RSI_OVERHEAT)

FAVORABLE = "FAVORABLE"
OVERHEATED = "OVERHEATED"
INSUFFICIENT = "INSUFFICIENT"

LABELS = {
    FAVORABLE: "Fenêtre favorable pour exécuter le DCA mensuel",
    OVERHEATED: "Marché en surchauffe — attendre un léger repli ou rester sur ETF large",
    INSUFFICIENT: "Budget insuffisant pour 1 part sur cet actif — privilégier alternative accessible",
}

MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
             "août", "septembre", "octobre", "novembre", "décembre"]

LESSONS = [
    ("Le DCA (investissement programmé)",
     "Investir une somme fixe chaque mois évite de deviner le « bon moment ». Quand les prix sont "
     "bas, ton budget achète plus de parts ; quand ils sont hauts, moins. Sur la durée, tu lisses "
     "ton prix d'entrée. La régularité compte plus que le timing."),
    ("Les frais de courtage en PEA",
     "Chez beaucoup de courtiers, un ordre coûte un minimum fixe. Sur 110 €, un minimum de 1 € pèse "
     "près de 1 %. Mieux vaut un seul ordre par mois (ou un ordre tous les 2 mois si la part est "
     "chère) que plusieurs petits ordres. Vérifie la grille tarifaire de ton courtier."),
    ("ETF capitalisant vs distribuant",
     "Un ETF capitalisant réinvestit automatiquement les dividendes dans le cours, sans action de "
     "ta part, ce qui favorise l'effet « boule de neige ». Un distribuant verse du cash, que tu "
     "devras réinvestir (donc de nouveaux frais). Pour un petit budget, capitalisant = plus simple."),
    ("La diversification",
     "Un ETF monde ou S&P 500 détient des centaines d'entreprises : si l'une d'elles s'effondre, "
     "l'impact est dilué. Une action seule concentre le risque. Garde un cœur d'ETF larges, "
     "et traite les actions individuelles comme un complément minoritaire."),
    ("Le RSI : un thermomètre, pas une boule de cristal",
     "Le RSI (0-100) mesure la vitesse des hausses récentes. Au-dessus de 70, le marché a beaucoup "
     "monté vite ; sous 30-40, il s'est replié. Utile pour éviter d'acheter dans l'euphorie, "
     "mais ne justifie jamais de sauter plusieurs mois de DCA."),
    ("La fiscalité du PEA",
     "Après 5 ans de détention, les gains sont exonérés d'impôt sur le revenu (restent les "
     "prélèvements sociaux). Un retrait avant 5 ans entraîne en principe la clôture du plan. "
     "Le PEA récompense la patience : c'est l'allié naturel du DCA."),
]


@dataclass
class Evaluation:
    snap: object
    parts: int
    invested: float
    residual: float
    fee: float
    fee_pct: float
    score: float
    breakdown: dict
    status: str
    note: str
    hint: str = ""


@dataclass
class Plan:
    budget: float
    evaluations: list[Evaluation]
    best: Optional[Evaluation]
    global_status: str
    global_label: str
    deadline: date
    month_label: str
    lesson: tuple[str, str]
    etf_fallback: Optional[Evaluation] = None
    warnings: list[str] = field(default_factory=list)


def estimate_fee(amount: float) -> float:
    return 0.0 if amount <= 0 else max(FEE_MIN, amount * FEE_PCT / 100)


def last_business_day(today: date) -> date:
    d = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _trend_score(s) -> float:  # /30
    pts = 0.0
    if s.mm200 is not None:
        if s.price >= s.mm200:
            pts += 15
        elif s.price >= s.mm200 * 0.95:
            pts += 7
        if s.mm50 is not None and s.mm50 >= s.mm200:
            pts += 10
    else:
        pts += 10  # historique court : neutre
    if s.mm50 is not None:
        gap = abs(s.price / s.mm50 - 1) * 100
        pts += 5 if gap <= 5 else 2 if gap <= 8 else 0
    return min(pts, 30)


def _rsi_score(rsi: Optional[float]) -> float:  # /25
    if rsi is None:
        return 12
    for limit, pts in ((35, 25), (45, 21), (55, 17), (65, 10), (70, 4)):
        if rsi <= limit:
            return pts
    return 0


def _access_score(parts: int, usage: float, fee_pct: float) -> float:  # /25
    if parts < 1:
        return 0
    return 18 * usage + 7 * (1 - min(fee_pct / 2, 1))


def _stability_score(s) -> float:  # /20
    base = 10 if s.kind == "ETF" else 3
    v = s.vol30
    vol = 2 if v is None else 10 if v <= 15 else 7 if v <= 25 else 4 if v <= 35 else 1
    return base + vol


def _overheat_reasons(s) -> list[str]:
    reasons = []
    if s.rsi14 is not None and s.rsi14 >= RSI_OVERHEAT:
        reasons.append(f"RSI {s.rsi14:.0f} ≥ {RSI_OVERHEAT:.0f}")
    if s.mm50 and (s.price / s.mm50 - 1) * 100 >= GAP_MM50_OVERHEAT:
        reasons.append(f"+{(s.price / s.mm50 - 1) * 100:.1f} % vs MM50")
    if s.mm200 and (s.price / s.mm200 - 1) * 100 >= GAP_MM200_OVERHEAT:
        reasons.append(f"+{(s.price / s.mm200 - 1) * 100:.1f} % vs MM200")
    return reasons


def evaluate(s, budget: float) -> Evaluation:
    parts = int(budget // s.price) if s.price > 0 else 0
    invested = parts * s.price
    residual = budget - invested
    fee = estimate_fee(invested)
    fee_pct = (fee / invested * 100) if invested else 0.0
    usage = invested / budget if budget else 0.0

    breakdown = {
        "tendance": _trend_score(s), "rsi": _rsi_score(s.rsi14),
        "accessibilité": _access_score(parts, usage, fee_pct), "stabilité": _stability_score(s),
    }
    score = round(sum(breakdown.values()), 1)

    hint = ""
    if parts < 1:
        status = INSUFFICIENT
        note = f"1 part = {s.price:.2f} € > budget {budget:.0f} €"
        for months in (2, 3):
            envelope = budget * months
            n = int(envelope // s.price)
            if n >= 1:
                hint = (f"Regrouper {months} mois ({envelope:.0f} €) → {n} part(s) en 1 seul ordre "
                        f"(1 seul minimum de frais).")
                break
        else:
            hint = (f"Part trop chère même à 3 mois ({budget * 3:.0f} €) : "
                    f"préférer un ETF accessible (ex. WPEA.PA).")
    else:
        reasons = _overheat_reasons(s)
        if reasons:
            status, note = OVERHEATED, "Surchauffe : " + ", ".join(reasons)
        else:
            status = FAVORABLE
            rsi_txt = f"RSI {s.rsi14:.0f}" if s.rsi14 is not None else "RSI n/d"
            note = f"Pas de surchauffe ({rsi_txt})"
        if usage < 0.85:
            hint = f"Reliquat de {residual:.2f} € : à reporter sur l'enveloppe du mois suivant."

    return Evaluation(s, parts, invested, residual, fee, fee_pct, score, breakdown, status, note, hint)


def pick_lesson(today: date) -> tuple[str, str]:
    iso = today.isocalendar()
    return LESSONS[(iso[0] * 53 + iso[1]) % len(LESSONS)]


def build_plan(snapshots: list, today: date | None = None, budget: float | None = None) -> Plan:
    today = today or date.today()
    budget = budget or MONTHLY_BUDGET
    evals = sorted((evaluate(s, budget) for s in snapshots), key=lambda e: e.score, reverse=True)
    purchasable = [e for e in evals if e.parts >= 1]
    favorable = [e for e in purchasable if e.status == FAVORABLE]
    etfs_purchasable = [e for e in purchasable if e.snap.kind == "ETF"]
    etf_fallback = max(etfs_purchasable, key=lambda e: e.score, default=None)

    warnings: list[str] = []
    if budget > BUDGET_MAX:
        warnings.append("Budget au-dessus de l'enveloppe prévue.")

    def prefer_etf(pool: list[Evaluation]) -> Optional[Evaluation]:
        if not pool:
            return None
        top = max(pool, key=lambda e: e.score)
        etf_pool = [e for e in pool if e.snap.kind == "ETF"]
        if top.snap.kind == "ACTION" and etf_pool:
            top_etf = max(etf_pool, key=lambda e: e.score)
            if top.score - top_etf.score < 10:  # priorité stabilité : cœur ETF
                return top_etf
        return top

    if favorable:
        best, status = prefer_etf(favorable), FAVORABLE
    elif purchasable:
        best, status = etf_fallback or max(purchasable, key=lambda e: e.score), OVERHEATED
    else:
        best, status = None, INSUFFICIENT

    return Plan(
        budget=budget, evaluations=evals, best=best, global_status=status,
        global_label=LABELS[status], deadline=last_business_day(today),
        month_label=f"{MONTHS_FR[today.month - 1]} {today.year}",
        lesson=pick_lesson(today), etf_fallback=etf_fallback, warnings=warnings,
    )
