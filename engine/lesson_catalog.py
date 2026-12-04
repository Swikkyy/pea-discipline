"""NIVEAU 2 — Catalogue des leçons du Professeur (100 % déterministe, aucun LLM).

Chaque leçon possède :
  - un déclencheur  : note la pertinence de la leçon *aujourd'hui* d'après les vraies données ;
  - un rendu        : produit (concept, application chiffrée, piège classique).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional

from engine.pea_planner import INSUFFICIENT, OVERHEATED, Evaluation, Plan, estimate_fee

LEVEL_NAMES = {1: "Les bases", 2: "Lire les indicateurs", 3: "Décider avec méthode"}


def _eur(x: float) -> str:
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


def _pct(x: float, d: int = 1) -> str:
    return f"{x:.{d}f} %".replace(".", ",")


@dataclass
class Ctx:
    plan: Plan
    mode: str
    today: date

    @property
    def budget(self) -> float:
        return self.plan.budget

    @property
    def best(self) -> Optional[Evaluation]:
        return self.plan.best

    @property
    def evals(self) -> list[Evaluation]:
        return self.plan.evaluations

    def purchasable(self) -> list[Evaluation]:
        return [e for e in self.evals if e.parts >= 1]

    def top(self, kind: str) -> Optional[Evaluation]:
        pool = [e for e in self.purchasable() if e.snap.kind == kind]
        return max(pool, key=lambda e: e.score, default=None)

    def insufficient(self) -> list[Evaluation]:
        return [e for e in self.evals if e.status == INSUFFICIENT]


Trigger = Callable[[Ctx], tuple[float, str, str]]   # (pertinence 0-100, ticker ciblé, raison)
Render = Callable[[Ctx], tuple[str, str, str]]      # (concept, application, piège)


@dataclass(frozen=True)
class LessonDef:
    id: str
    title: str
    level: int
    prereqs: tuple[str, ...]
    trigger: Trigger
    render: Render


# ---------------------------------------------------------------- 1. DCA
def t_dca(c: Ctx):
    b = c.best
    score = 45 + (20 if c.mode == "weekly" else 0)
    return score, b.snap.ticker if b else "", "ton ordre mensuel se prépare, c'est le moment de revoir la mécanique du DCA"


def r_dca(c: Ctx):
    concept = ("Le DCA consiste à investir le même budget à date fixe, quel que soit le prix. "
               "Prix bas : tu obtiens plus de parts. Prix haut : moins. Tu n'as jamais à deviner le bon moment.")
    b = c.best
    if not b:
        return concept, f"Ton enveloppe est de {c.budget:.0f} € par mois, exécutée même quand le marché hésite.", _P_DCA
    s = b.snap
    if s.change_1m is not None and s.change_1m > -90:
        prev = s.price / (1 + s.change_1m / 100)
        prev_parts = int(c.budget // prev)
        app = (f"{s.ticker} vaut {_eur(s.price)} aujourd'hui ; il y a environ 1 mois (22 séances) il valait "
               f"≈ {_eur(prev)}. Le même budget de {c.budget:.0f} € aurait donné {prev_parts} part(s) "
               f"contre {b.parts} maintenant. Cet écart est normal : c'est lui que le DCA lisse.")
    else:
        app = f"Aujourd'hui {c.budget:.0f} € achètent {b.parts} part(s) de {s.ticker} à {_eur(s.price)}."
    return concept, app, _P_DCA


_P_DCA = ("Sauter un mois parce que « ça a trop monté » ou « ça peut encore baisser ». "
          "Tu transformes un automatisme en pari de timing.")


# ---------------------------------------------------------------- 2. Frais minimum
def t_fees(c: Ctx):
    b = c.best
    if not b:
        return 20, "", "les frais de courtage pèsent sur les petits ordres"
    score = 85 if b.fee_pct >= 0.8 else 40
    return score, b.snap.ticker, f"les frais estimés de ton ordre pèsent {_pct(b.fee_pct, 2)} de son montant"


def r_fees(c: Ctx):
    concept = ("Beaucoup de courtiers facturent un pourcentage avec un minimum par ordre. Sur un petit "
               "ordre, c'est le minimum qui domine : ton coût réel en % est plus élevé que le tarif affiché.")
    b = c.best
    if not b or b.invested <= 0:
        return concept, "Garde le principe : un seul ordre par mois.", _P_FEES
    half = b.invested / 2
    two = 2 * estimate_fee(half)
    app = (f"Ton ordre de {_eur(b.invested)} coûte ≈ {_eur(b.fee)} ({_pct(b.fee_pct, 2)}). "
           f"En le coupant en 2 ordres de {_eur(half)}, tu paierais ≈ {_eur(two)} "
           f"({_pct(two / b.invested * 100, 2)}). Un seul ordre garde les frais au plus bas. "
           f"(Estimation basée sur tes réglages BROKER_FEE_PCT / BROKER_FEE_MIN.)")
    return concept, app, _P_FEES


_P_FEES = "Découper en petits ordres « pour mieux lisser » : tu paies le minimum plusieurs fois."


# ---------------------------------------------------------------- 3. Parts entières & reliquat
def t_residual(c: Ctx):
    b = c.best
    if b and b.residual / c.budget > 0.05:
        return 75, b.snap.ticker, f"{_eur(b.residual)} de ton enveloppe ne servent pas à acheter une part entière"
    return 30, b.snap.ticker if b else "", "le nombre de parts est toujours un entier"


def r_residual(c: Ctx):
    concept = ("On n'achète que des parts entières. Le budget qui ne tombe pas juste (le reliquat) "
               "n'est pas perdu : il reste en espèces sur le PEA et s'ajoute à l'enveloppe suivante.")
    b = c.best
    if not b:
        return concept, "Aucun actif accessible aujourd'hui : l'enveloppe reste intacte.", _P_RES
    app = (f"{c.budget:.0f} € ÷ {_eur(b.snap.price)} = {b.parts} part(s) ({_eur(b.invested)}). "
           f"Reliquat : {_eur(b.residual)}, reporté. Enveloppe du mois suivant : "
           f"{_eur(c.budget + b.residual)}.")
    return concept, app, _P_RES


_P_RES = ("Forcer l'achat d'une part de plus en dépassant l'enveloppe, ou laisser le cash dormir "
          "des mois sans le réinjecter.")


# ---------------------------------------------------------------- 4. ETF vs action
def t_etf_stock(c: Ctx):
    b = c.best
    if b and b.snap.kind == "ACTION":
        return 90, b.snap.ticker, f"{b.snap.ticker} est une action seule, pas un panier"
    top3 = c.evals[:3]
    if any(e.snap.kind == "ACTION" for e in top3):
        return 60, "", "une action individuelle figure dans ton top 3"
    return 35, b.snap.ticker if b else "", "ton cœur de portefeuille repose sur des ETF"


def r_etf_stock(c: Ctx):
    concept = ("Un ETF est un panier d'entreprises acheté en une seule part. Une action, c'est une seule "
               "entreprise. Le panier amortit l'accident d'une société ; l'action seule le subit en entier.")
    etf, stock = c.top("ETF"), c.top("ACTION")
    if etf and stock and etf.snap.vol30 is not None and stock.snap.vol30 is not None:
        app = (f"{etf.snap.ticker} (ETF) : volatilité ≈ {_pct(etf.snap.vol30, 0)}. "
               f"{stock.snap.ticker} (action) : ≈ {_pct(stock.snap.vol30, 0)}. "
               f"Sur {c.budget:.0f} €, cela représente une oscillation typique de "
               f"≈ ±{etf.snap.vol30 * c.budget / 100:.0f} € contre ±{stock.snap.vol30 * c.budget / 100:.0f} € sur un an.")
    elif etf:
        app = (f"Avec {c.budget:.0f} €, {etf.snap.ticker} te donne {etf.parts} part(s) d'un panier "
               f"de nombreuses entreprises, au lieu d'un pari sur une seule.")
    else:
        app = "Aujourd'hui, seules des actions individuelles sont accessibles : garde une ligne modeste."
    return concept, app, ("Choisir une action parce que sa part est « abordable » ou « a déjà beaucoup baissé ». "
                          "Le prix d'une part ne dit rien de la valeur de l'entreprise.")


# ---------------------------------------------------------------- 5. Capitalisant
def t_acc(c: Ctx):
    b = c.best
    return 30, b.snap.ticker if b and b.snap.kind == "ETF" else "", "choisir entre un ETF capitalisant et distribuant change ton quotidien"


def r_acc(c: Ctx):
    concept = ("Un ETF capitalisant réinvestit lui-même les dividendes dans son cours. Un ETF distribuant te les "
               "verse en cash, à toi de les replacer (et de payer des frais pour le faire).")
    yearly = c.budget * 12
    div = yearly * 0.02
    from config import FEE_MIN
    app = (f"Hypothèse pédagogique : {_eur(yearly)} investis par an à 2 % de dividendes = {_eur(div)}. "
           f"Réinvestir cette somme avec un minimum de {_eur(FEE_MIN)} par ordre coûterait "
           f"≈ {_pct(FEE_MIN / div * 100, 1)} de ces dividendes. Vérifie la mention « capitalisation / Acc » "
           f"sur la fiche du fonds que tu choisis.")
    return concept, app, "Choisir un distribuant sans plan de réinvestissement : le cash versé finit inutilisé."


# ---------------------------------------------------------------- 6. RSI
def t_rsi(c: Ctx):
    pool = [e for e in c.evals if e.snap.rsi14 is not None]
    if not pool:
        return 10, "", "pas de RSI disponible"
    ext = max(pool, key=lambda e: abs(e.snap.rsi14 - 50))
    dev = abs(ext.snap.rsi14 - 50)
    return min(40 + 1.5 * dev, 92), ext.snap.ticker, f"{ext.snap.ticker} affiche un RSI de {ext.snap.rsi14:.0f}"


def r_rsi(c: Ctx):
    concept = ("Le RSI (0 à 100) compare la force des hausses et des baisses sur 14 séances. "
               "Au-dessus de 70 : montée rapide. Sous 30 : repli marqué. Entre 30 et 70 : zone normale.")
    pool = [e for e in c.evals if e.snap.rsi14 is not None]
    if not pool:
        return concept, "Le RSI n'est pas disponible aujourd'hui.", _P_RSI
    hi = max(pool, key=lambda e: e.snap.rsi14)
    lo = min(pool, key=lambda e: e.snap.rsi14)

    def zone(r: float) -> str:
        return "montée rapide" if r >= 70 else "repli marqué" if r <= 30 else "zone normale"
    app = (f"Aujourd'hui, le plus chaud est {hi.snap.ticker} (RSI {hi.snap.rsi14:.0f}, {zone(hi.snap.rsi14)}) "
           f"et le plus calme {lo.snap.ticker} (RSI {lo.snap.rsi14:.0f}, {zone(lo.snap.rsi14)}). "
           f"Le moteur retire des points aux actifs trop chauds avant ton achat.")
    return concept, app, _P_RSI


_P_RSI = ("Lire « RSI > 70 » comme « ça va chuter ». Un actif peut rester > 70 pendant des semaines : "
          "c'est un signal de prudence pour acheter, pas un signal de vente.")


# ---------------------------------------------------------------- 7. Moyennes mobiles
def t_ma(c: Ctx):
    below = [e for e in c.evals if e.snap.mm200 and e.snap.price < e.snap.mm200]
    if below:
        e = min(below, key=lambda x: x.snap.price / x.snap.mm200)
        return 80, e.snap.ticker, f"{e.snap.ticker} évolue sous sa MM200"
    b = c.best
    return 45, b.snap.ticker if b else "", "tendance de fond de ton actif suggéré"


def r_ma(c: Ctx):
    concept = ("La MM50 est la moyenne des 50 dernières clôtures (tendance récente), la MM200 celle des 200 "
               "dernières (tendance de fond). Un prix au-dessus de sa MM200 signale une tendance de fond haussière.")
    below = [e for e in c.evals if e.snap.mm200 and e.snap.price < e.snap.mm200]
    e = min(below, key=lambda x: x.snap.price / x.snap.mm200) if below else c.best
    if not e or not e.snap.mm200:
        return concept, "Historique trop court pour calculer la MM200 sur l'actif suivi.", _P_MA
    s = e.snap
    gap = (s.price / s.mm200 - 1) * 100
    mm50 = f", MM50 {_eur(s.mm50)}" if s.mm50 else ""
    app = (f"{s.ticker} : prix {_eur(s.price)}, MM200 {_eur(s.mm200)}{mm50}. "
           f"Écart à la MM200 : {gap:+.1f} %".replace(".", ",") +
           (" → sous la tendance de fond." if gap < 0 else " → au-dessus de la tendance de fond."))
    return concept, app, _P_MA


_P_MA = ("Acheter uniquement « sous la MM200 » en espérant un rabais : un actif peut y rester longtemps. "
         "Pour un ETF large, ce signal ne doit pas bloquer ton DCA.")


# ---------------------------------------------------------------- 8. Surchauffe vs patience
def t_overheat(c: Ctx):
    if c.plan.global_status == OVERHEATED:
        return 98, c.best.snap.ticker if c.best else "", "ton moteur signale une surchauffe"
    if any(e.status == OVERHEATED for e in c.evals):
        e = next(e for e in c.evals if e.status == OVERHEATED)
        return 60, e.snap.ticker, f"{e.snap.ticker} est en surchauffe"
    return 10, "", "aucun actif en surchauffe"


def r_overheat(c: Ctx):
    concept = ("Surchauffe = un actif qui a beaucoup monté vite. Acheter à ce moment donne un prix d'entrée "
               "au-dessus de sa moyenne récente. Tu peux attendre un peu, mais avec une date limite fixée à l'avance.")
    left = (c.plan.deadline - c.today).days
    hot = next((e for e in c.evals if e.status == OVERHEATED), None)
    if c.plan.global_status == OVERHEATED and c.best:
        app = (f"Aujourd'hui : {c.best.note}. Date limite d'exécution : {c.plan.deadline:%d/%m} "
               f"(dans {left} jour(s)). Sans repli d'ici là, tu achètes quand même {c.best.snap.ticker}.")
    elif hot:
        app = (f"{hot.snap.ticker} est en surchauffe ({hot.note}), mais un autre actif reste favorable : "
               f"pas besoin de reporter ton mois.")
    else:
        app = (f"Aujourd'hui, rien n'est en surchauffe. Ta règle : si cela arrive, tu peux attendre au plus "
               f"jusqu'au {c.plan.deadline:%d/%m}, puis tu exécutes quoi qu'il arrive.")
    return concept, app, ("Attendre « le repli parfait » sans date limite. Deux mois sautés et tu n'es plus en DCA, "
                          "tu fais du trading.")


# ---------------------------------------------------------------- 9. Volatilité
def t_vol(c: Ctx):
    vols = [e for e in c.evals if e.snap.vol30 is not None]
    if len(vols) < 2:
        return 10, "", "pas assez de données"
    hi = max(vols, key=lambda e: e.snap.vol30)
    lo = min(vols, key=lambda e: e.snap.vol30)
    spread = hi.snap.vol30 - lo.snap.vol30
    return (75 if spread > 15 else 40), hi.snap.ticker, f"{hi.snap.ticker} bouge {spread:.0f} points de volatilité de plus que {lo.snap.ticker}"


def r_vol(c: Ctx):
    concept = ("La volatilité (annualisée) mesure l'amplitude habituelle des variations. À 20 %, le prix s'écarte "
               "typiquement d'environ ±20 % de sa trajectoire sur un an (ordre de grandeur, environ 2 années sur 3).")
    vols = [e for e in c.evals if e.snap.vol30 is not None]
    if len(vols) < 2:
        return concept, "Pas assez de données de volatilité aujourd'hui.", _P_VOL
    hi = max(vols, key=lambda e: e.snap.vol30)
    lo = min(vols, key=lambda e: e.snap.vol30)
    yearly = c.budget * 12
    app = (f"{lo.snap.ticker} : ≈ {_pct(lo.snap.vol30, 0)} ; {hi.snap.ticker} : ≈ {_pct(hi.snap.vol30, 0)}. "
           f"Sur {_eur(yearly)} investis dans l'année, cela donne ≈ ±{yearly * lo.snap.vol30 / 100:.0f} € "
           f"contre ±{yearly * hi.snap.vol30 / 100:.0f} €.")
    return concept, app, _P_VOL


_P_VOL = ("Se fier à 30 jours calmes : la volatilité mesurée est un instantané, pas une garantie. "
          "Et ne pas confondre fluctuation (normale) et perte définitive.")


# ---------------------------------------------------------------- 10. Lire le score
def t_score(c: Ctx):
    if len(c.evals) >= 2:
        gap = c.evals[0].score - c.evals[1].score
        if gap < 5:
            return 85, c.evals[0].snap.ticker, f"les 2 premiers actifs sont séparés de {gap:.0f} point(s) seulement"
    return 35, c.best.snap.ticker if c.best else "", "le score guide ton classement du jour"


def r_score(c: Ctx):
    concept = ("Le score /100 additionne : tendance (30), RSI (25), accessibilité du prix et frais (25), "
               "stabilité (20). Un écart de moins de 5 points ne signifie pas de vraie différence.")
    b = c.best
    if not b:
        return concept, "Aucun actif accessible : pas de score exploitable aujourd'hui.", _P_SCORE
    bd = b.breakdown
    app = (f"{b.snap.ticker} : {b.score:.0f}/100 = tendance {bd['tendance']:.0f} + RSI {bd['rsi']:.0f} + "
           f"accessibilité {bd['accessibilité']:.0f} + stabilité {bd['stabilité']:.0f}.")
    if len(c.evals) >= 2:
        app += f" Écart avec le 2e ({c.evals[1].snap.ticker}) : {c.evals[0].score - c.evals[1].score:.0f} pt(s)."
    return concept, app, _P_SCORE


_P_SCORE = ("Prendre le score pour une prévision. Il décrit la qualité de ta situation d'achat (prix, frais, "
            "stabilité), pas la performance future.")


# ---------------------------------------------------------------- 11. Journal d'ordres
def t_journal(c: Ctx):
    b = c.best
    return (80 if c.mode == "weekly" else 30), b.snap.ticker if b else "", "le bilan hebdo prépare ton prochain ordre"


def r_journal(c: Ctx):
    concept = ("Un journal d'ordres note, pour chaque achat : date, actif, parts, prix, frais. "
               "Il t'évite de juger tes résultats de mémoire et rend ton PRU (prix de revient) lisible.")
    b = c.best
    if b:
        app = (f"Ligne type pour ce mois : {c.today:%d/%m/%Y} ; {b.snap.ticker} ; {b.parts} part(s) ; "
               f"{_eur(b.snap.price)} ; frais ≈ {_eur(b.fee)} ; total ≈ {_eur(b.invested + b.fee)}.")
    else:
        app = "Aucun ordre suggéré aujourd'hui : note simplement « mois reporté » et la raison."
    return concept, app, ("Juger son DCA après un seul mois, ou oublier de noter les frais : "
                          "tu ne sauras plus ce que ton plan coûte vraiment.")


# ---------------------------------------------------------------- 12. Mythe du prix de la part
def t_price(c: Ctx):
    ins = c.insufficient()
    if ins:
        e = max(ins, key=lambda x: x.snap.price)
        return 90, e.snap.ticker, f"{e.snap.ticker} coûte {_eur(e.snap.price)} la part, plus que ton enveloppe"
    return 15, "", "aucun actif inaccessible aujourd'hui"


def r_price(c: Ctx):
    concept = ("Le prix d'une part est la taille de la « tranche » vendue, pas un indicateur de cherté. "
               "Une part à 540 € n'est pas plus chère qu'une part à 5 € : elle représente simplement plus de valeur par part.")
    ins = c.insufficient()
    cheap = c.top("ETF")
    if ins and cheap:
        e = max(ins, key=lambda x: x.snap.price)
        ratio = e.snap.price / cheap.snap.price
        app = (f"1 part de {e.snap.ticker} ({_eur(e.snap.price)}) ≈ {ratio:.0f} parts de {cheap.snap.ticker} "
               f"({_eur(cheap.snap.price)}). Ton budget n'achète aucune part du premier, mais "
               f"{cheap.parts} du second. Compare l'indice suivi et les frais du fonds, jamais le prix unitaire.")
    elif ins:
        e = ins[0]
        app = f"{e.snap.ticker} ({_eur(e.snap.price)}) dépasse ton enveloppe de {c.budget:.0f} € : c'est une question de granularité."
    else:
        app = f"Aujourd'hui, toutes les parts de ta liste tiennent dans {c.budget:.0f} €."
    return concept, app, ("Éliminer un actif « parce que sa part est chère », ou en acheter un « parce qu'il est "
                          "à 5 € ». Ni l'un ni l'autre ne dit rien de sa valeur.")


# ---------------------------------------------------------------- 13. Regrouper les ordres
def t_group(c: Ctx):
    ins = c.insufficient()
    if any("Regrouper" in e.hint for e in ins):
        e = next(e for e in ins if "Regrouper" in e.hint)
        return 85, e.snap.ticker, f"{e.snap.ticker} devient accessible en regroupant l'enveloppe"
    if ins:
        return 55, ins[0].snap.ticker, "une part dépasse ton budget mensuel"
    return 20, "", "aucune part ne dépasse ton budget"


def r_group(c: Ctx):
    concept = ("Quand une part coûte plus que ton enveloppe mensuelle, tu peux regrouper 2 mois en un seul ordre : "
               "tu n'attends pas plus que nécessaire et tu ne paies qu'un seul minimum de frais.")
    ins = c.insufficient()
    for e in sorted(ins, key=lambda x: x.snap.price):
        for m in (2, 3):
            env = c.budget * m
            n = int(env // e.snap.price)
            if n >= 1:
                fee = estimate_fee(n * e.snap.price)
                app = (f"{e.snap.ticker} : {_eur(e.snap.price)} la part = {e.snap.price / c.budget:.1f} mois d'enveloppe. "
                       f"En regroupant {m} mois ({env:.0f} €) : {n} part(s), frais ≈ {_eur(fee)} "
                       f"({_pct(fee / (n * e.snap.price) * 100, 2)}).")
                return concept, app, ("Garder le cash « en attente » sans date d'achat. "
                                      "Fixe la date à l'avance (ex. un ordre tous les 2 mois).")
    app = (f"Aujourd'hui, aucune part trop chère n'est atteignable en 3 mois ({c.budget * 3:.0f} €) : "
           f"mieux vaut un ETF à petite part." if ins else
           f"Aujourd'hui, toutes les parts tiennent dans {c.budget:.0f} € : pas besoin de regrouper.")
    return concept, app, "Garder le cash « en attente » sans date d'achat. Fixe la date à l'avance."


# ---------------------------------------------------------------- 14. Concentration
def t_conc(c: Ctx):
    b = c.best
    if b and b.snap.kind == "ACTION":
        return 80, b.snap.ticker, f"ton suggestion du jour ({b.snap.ticker}) est une action seule"
    if sum(1 for e in c.evals[:4] if e.snap.kind == "ACTION") >= 2:
        return 70, "", "plusieurs actions individuelles sont dans ton top 4"
    return 30, "", "ton portefeuille doit rester diversifié"


def r_conc(c: Ctx):
    concept = ("Le risque de concentration, c'est mettre trop d'argent sur trop peu de sociétés. "
               "Une mauvaise nouvelle sur une entreprise peut peser lourd si elle domine ta ligne.")
    yearly = c.budget * 12
    n_stock = sum(1 for e in c.evals if e.snap.kind == "ACTION")
    app = (f"Ta liste compte {n_stock} action(s) individuelle(s) sur {len(c.evals)} actifs. Exemple chiffré : "
           f"si les {_eur(yearly)} de l'année allaient sur une seule action et qu'elle perdait 30 %, "
           f"tu perdrais ≈ {_eur(yearly * 0.30)}. Sur un ETF large, cette perte serait diluée.")
    return concept, app, ("Empiler de petites lignes d'actions : des frais à chaque ordre "
                          "et de la concentration, au lieu d'un cœur ETF solide.")


# ---------------------------------------------------------------- 15. PEA 5 ans
def t_pea5(c: Ctx):
    return 25, "", "ton enveloppe PEA se construit sur la durée"


def r_pea5(c: Ctx):
    concept = ("Après 5 ans de détention, les gains du PEA sont exonérés d'impôt sur le revenu (les prélèvements "
               "sociaux restent dus : vérifie le taux en vigueur). Un retrait avant 5 ans peut entraîner la clôture du plan. "
               "Les versements sont plafonnés à 150 000 €.")
    five = c.budget * 12 * 5
    app = (f"À {c.budget:.0f} €/mois, tu verses {_eur(c.budget * 12)} par an, soit {_eur(five)} en 5 ans "
           f"({_pct(five / 150000 * 100, 1)} du plafond). Le plafond n'est donc pas ton sujet : c'est la régularité qui compte.")
    return concept, app, "Retirer avant 5 ans pour un « coup de pouce » : tu peux perdre l'avantage fiscal du plan."


CATALOG: list[LessonDef] = [
    LessonDef("dca", "Le DCA : investir sans deviner", 1, (), t_dca, r_dca),
    LessonDef("frais_minimum", "Pourquoi un seul ordre par mois", 1, (), t_fees, r_fees),
    LessonDef("parts_reliquat", "Parts entières et reliquat", 1, (), t_residual, r_residual),
    LessonDef("etf_vs_action", "ETF ou action : panier contre pari", 1, (), t_etf_stock, r_etf_stock),
    LessonDef("capitalisant", "ETF capitalisant ou distribuant", 1, ("dca",), t_acc, r_acc),
    LessonDef("rsi", "Le RSI, un thermomètre", 2, ("dca",), t_rsi, r_rsi),
    LessonDef("moyennes_mobiles", "MM50 et MM200 : la tendance", 2, ("dca",), t_ma, r_ma),
    LessonDef("surchauffe", "Surchauffe : patienter sans trader", 2, ("rsi",), t_overheat, r_overheat),
    LessonDef("volatilite", "La volatilité en euros", 2, ("etf_vs_action",), t_vol, r_vol),
    LessonDef("lire_score", "Lire le score sans se tromper", 2, ("parts_reliquat",), t_score, r_score),
    LessonDef("journal_ordres", "Le journal d'ordres", 2, ("dca",), t_journal, r_journal),
    LessonDef("prix_de_la_part", "Le mythe du prix de la part", 3, ("parts_reliquat", "etf_vs_action"), t_price, r_price),
    LessonDef("regrouper_ordres", "Regrouper 2 mois en 1 ordre", 3, ("frais_minimum",), t_group, r_group),
    LessonDef("concentration", "Le risque de concentration", 3, ("etf_vs_action",), t_conc, r_conc),
    LessonDef("pea_5_ans", "PEA : la règle des 5 ans", 3, ("capitalisant",), t_pea5, r_pea5),
]
BY_ID = {l.id: l for l in CATALOG}
