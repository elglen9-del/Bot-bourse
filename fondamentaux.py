"""Fondamentaux, avis des analystes, calendrier (résultats, dividende) et contexte de marché."""
from __future__ import annotations

from datetime import date, datetime, timezone

import numpy as np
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
        "roe": _num(info.get("returnOnEquity")),
        "marge_operationnelle": _num(info.get("operatingMargins")),
        "ratio_liquidite": _num(info.get("currentRatio")),
        "tresorerie": _num(info.get("totalCash")),
        "dette_totale": _num(info.get("totalDebt")),
        "flux_tresorerie_libre": _num(info.get("freeCashflow")),
        "chiffre_affaires": _num(info.get("totalRevenue")),
        "beta": _num(info.get("beta")),
    }


def _palier(x, paliers):
    """paliers : [(seuil, note)] du meilleur au moins bon ; x >= seuil → note."""
    for seuil, note in paliers:
        if x >= seuil:
            return note
    return paliers[-1][1] if paliers else 0.0


def sante(f: dict) -> dict:
    """Note de santé financière A à E à partir des derniers chiffres publiés.

    Cinq critères : rentabilité, solidité du bilan, croissance, flux de trésorerie, valorisation.
    Un critère sans donnée est ignoré (fréquent pour les banques). Ces chiffres sont des
    photographies actuelles : la note n'a pas pu être testée sur le passé."""
    crit, forts, faibles = {}, [], []
    roe, mop = f.get("roe"), f.get("marge_operationnelle")
    if roe is not None or mop is not None:
        a = _palier(roe, [(0.15, 1), (0.08, 0.65), (0, 0.35), (-9, 0)]) if roe is not None else None
        b = _palier(mop, [(0.15, 1), (0.08, 0.65), (0, 0.35), (-9, 0)]) if mop is not None else None
        crit["Rentabilité"] = np.nanmean([x for x in (a, b) if x is not None])
        if roe is not None and roe >= 0.15:
            forts.append(f"Très rentable (rentabilité des capitaux {roe * 100:.0f} %)")
        if (roe is not None and roe < 0) or (mop is not None and mop < 0):
            faibles.append("Entreprise en perte")
    d, cr, cash, dette = f.get("dette_capitaux"), f.get("ratio_liquidite"), f.get("tresorerie"), f.get("dette_totale")
    if d is not None or cr is not None:
        a = _palier(-d, [(-50, 1), (-100, 0.7), (-200, 0.4), (-9e9, 0.1)]) if d is not None else None
        b = _palier(cr, [(1.5, 1), (1.0, 0.65), (0, 0.25)]) if cr is not None else None
        v = np.nanmean([x for x in (a, b) if x is not None])
        if cash is not None and dette is not None and cash > dette:
            v = min(1.0, v + 0.15)
            forts.append("Plus de trésorerie que de dettes")
        crit["Solidité du bilan"] = v
        if d is not None and d > 200:
            faibles.append(f"Fortement endettée (dette = {d / 100:.1f} × capitaux propres)")
    g, ge = f.get("croissance_ca"), f.get("croissance_bpa")
    if g is not None or ge is not None:
        a = _palier(g, [(0.10, 1), (0.03, 0.7), (0, 0.45), (-9, 0.15)]) if g is not None else None
        b = _palier(ge, [(0.10, 1), (0, 0.55), (-9, 0.15)]) if ge is not None else None
        crit["Croissance"] = np.nanmean([x for x in (a, b) if x is not None])
        if g is not None and g >= 0.10:
            forts.append(f"Chiffre d'affaires en forte hausse ({g * 100:+.0f} %)")
        if g is not None and g < 0:
            faibles.append(f"Chiffre d'affaires en baisse ({g * 100:+.0f} %)")
    fcf, ca = f.get("flux_tresorerie_libre"), f.get("chiffre_affaires")
    if fcf is not None:
        marge = fcf / ca if ca else None
        crit["Flux de trésorerie"] = 0.0 if fcf <= 0 else (1.0 if marge is None or marge > 0.08 else 0.7)
        if fcf <= 0:
            faibles.append("Consomme plus de trésorerie qu'elle n'en génère")
    pe = f.get("per_futur") or f.get("per")
    if pe is not None:
        crit["Valorisation"] = 0.1 if pe <= 0 else _palier(-pe, [(-12, 1), (-20, 0.75), (-30, 0.5), (-50, 0.3), (-9e9, 0.1)])
        if pe > 50:
            faibles.append(f"Valorisation très élevée (PER {pe:.0f})")
    if len(crit) < 3:
        return {"note": None, "score": None, "criteres": {k: round(float(v), 2) for k, v in crit.items()},
                "forts": forts, "faibles": faibles}
    score = float(np.mean(list(crit.values())))
    note = "A" if score >= 0.75 else "B" if score >= 0.6 else "C" if score >= 0.45 else "D" if score >= 0.3 else "E"
    return {"note": note, "score": round(score * 100), "criteres": {k: round(float(v), 2) for k, v in crit.items()},
            "forts": forts[:3], "faibles": faibles[:3]}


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
    out = extraire(info, cal)
    out["sante"] = sante(out)
    return out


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
        "var_5j": float(der / c.iloc[-6] - 1),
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
