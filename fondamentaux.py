"""Fondamentaux, avis des analystes, calendrier (résultats, dividende) et contexte de marché."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd

INDICES = {"Paris": "^FCHI", "US": "^GSPC", "Allemagne": "^GDAXI", "Europe": "^STOXX50E", "Japon": "^N225"}
NOMS_INDICES = {"^FCHI": "CAC 40", "^GSPC": "S&P 500", "^GDAXI": "DAX", "^STOXX50E": "Euro Stoxx 50", "^N225": "Nikkei 225"}


def _num(x):
    try:
        x = float(x)
        return None if x != x else x
    except (TypeError, ValueError):
        return None


def _date(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, (list, tuple)):
        x = x[0] if x else None
        if x is None:
            return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    if isinstance(x, (int, float)):
        return datetime.fromtimestamp(x, tz=timezone.utc).date()
    try:
        return pd.Timestamp(x).date()
    except Exception:  # noqa: BLE001
        return None


def extraire(info: dict, calendrier: dict | None) -> dict:
    """Transforme les données brutes yfinance en fiche fondamentale normalisée."""
    cal = calendrier or {}
    prochains_resultats = _date(cal.get("Earnings Date")) or _date(info.get("earningsTimestamp"))
    ex_div = _date(cal.get("Ex-Dividend Date")) or _date(info.get("exDividendDate"))
    rdt = _num(info.get("trailingAnnualDividendYield"))  # fraction (0,03 = 3 %)
    if rdt is None:
        rdt = _num(info.get("dividendYield"))
        if rdt is not None and rdt > 0.2:  # les versions récentes renvoient un % (0,45 = 0,45 %)
            rdt /= 100
    return {
        "secteur": info.get("sector") or info.get("sectorDisp"),
        "industrie": info.get("industry"),
        "capitalisation": _num(info.get("marketCap")),
        "per": _num(info.get("trailingPE")),
        "per_futur": _num(info.get("forwardPE")),
        "consensus": _num(info.get("recommendationMean")),       # 1 = achat fort … 5 = vente
        "consensus_txt": info.get("recommendationKey"),
        "nb_analystes": _num(info.get("numberOfAnalystOpinions")),
        "objectif_analystes": _num(info.get("targetMeanPrice")),
        "marge_nette": _num(info.get("profitMargins")),
        "dette_capitaux": _num(info.get("debtToEquity")),          # en %
        "croissance_ca": _num(info.get("revenueGrowth")),
        "croissance_bpa": _num(info.get("earningsGrowth")),
        "vad_flottant": _num(info.get("shortPercentOfFloat")),     # ventes à découvert (US)
        "rendement_dividende": rdt,
        "prochains_resultats": prochains_resultats.isoformat() if prochains_resultats else None,
        "ex_dividende": ex_div.isoformat() if ex_div else None,
    }


def recuperer(ticker: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    try:
        info = t.info or {}
    except Exception:  # noqa: BLE001
        info = {}
    try:
        cal = t.calendar
        cal = cal if isinstance(cal, dict) else (cal.to_dict() if cal is not None else {})
    except Exception:  # noqa: BLE001
        cal = {}
    return extraire(info, cal)


def jours_jusqua(iso: str | None, aujourdhui: date | None = None) -> int | None:
    if not iso:
        return None
    aujourdhui = aujourdhui or date.today()
    return (date.fromisoformat(iso) - aujourdhui).days


# ----------------------------------------------------------------------------- marché
def contexte_indice(df: pd.DataFrame) -> dict:
    c = df["Close"].dropna()
    sma50, sma200 = c.rolling(50).mean().iloc[-1], c.rolling(200).mean().iloc[-1]
    der = c.iloc[-1]
    haussier = der > sma200
    return {
        "cours": float(der),
        "var_jour": float(der / c.iloc[-2] - 1),
        "var_1m": float(der / c.iloc[-22] - 1),
        "au_dessus_mm200": bool(haussier),
        "au_dessus_mm50": bool(der > sma50),
        "regime": "haussier" if haussier and der > sma50 else "neutre" if haussier or der > sma50 else "baissier",
        "perf_126j": float(der / c.iloc[-127] - 1) if len(c) > 127 else None,
    }


def force_relative(df_action: pd.DataFrame, df_indice: pd.DataFrame, n: int = 126) -> float | None:
    """Surperformance de l'action contre son indice sur ~6 mois (en points de %)."""
    a, i = df_action["Close"].dropna(), df_indice["Close"].dropna()
    if len(a) <= n or len(i) <= n:
        return None
    return float((a.iloc[-1] / a.iloc[-n - 1]) - (i.iloc[-1] / i.iloc[-n - 1]))
