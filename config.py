"""Configuration centrale du système PEA Discipline."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return float(default)


@dataclass(frozen=True)
class Asset:
    ticker: str
    name: str
    kind: str  # "ETF" ou "ACTION"


# Vérifie toujours les tickers / l'éligibilité PEA chez ton courtier avant d'acheter.
WATCHLIST: list[Asset] = [
    Asset("WPEA.PA", "iShares MSCI World Swap PEA", "ETF"),
    Asset("ESE.PA", "BNP Easy S&P 500 PEA", "ETF"),
    Asset("PUST.PA", "Amundi PEA Nasdaq-100", "ETF"),
    Asset("C50.PA", "Amundi Euro Stoxx 50", "ETF"),
    Asset("CW8.PA", "Amundi MSCI World (part chère, référence)", "ETF"),
    Asset("TTE.PA", "TotalEnergies", "ACTION"),
    Asset("SAN.PA", "Sanofi", "ACTION"),
    Asset("BNP.PA", "BNP Paribas", "ACTION"),
    Asset("ENGI.PA", "Engie", "ACTION"),
]

# --- Budget ---------------------------------------------------------------
BUDGET_MIN = 100.0
BUDGET_MAX = 120.0
MONTHLY_BUDGET = min(max(_float_env("PEA_MONTHLY_BUDGET", 110.0), BUDGET_MIN), BUDGET_MAX)

# --- Frais de courtage (À ADAPTER à ton courtier) -------------------------
FEE_PCT = _float_env("BROKER_FEE_PCT", 0.5)   # en %
FEE_MIN = _float_env("BROKER_FEE_MIN", 1.0)   # minimum par ordre, en €

# --- Seuils de "surchauffe" ----------------------------------------------
RSI_OVERHEAT = 70.0
GAP_MM50_OVERHEAT = 8.0    # % au-dessus de la MM50
GAP_MM200_OVERHEAT = 20.0  # % au-dessus de la MM200

# --- Divers ----------------------------------------------------------------
TIMEZONE = "Europe/Paris"
HISTORY_PERIOD = "2y"
WEBHOOK_PEA_ENV = "DISCORD_WEBHOOK_PEA"
WEBHOOK_LOGS_ENV = "DISCORD_WEBHOOK_LOGS_PEA"
