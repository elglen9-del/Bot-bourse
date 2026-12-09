"""Données financières par entreprise (fiche « Entreprise » de l'app, façon Baggr).

Pour chaque action : profil (description, pays, effectif, capitalisation), valorisation (PER, VE/EBITDA,
rendement…), avis des analystes, comptes annuels sur 4 à 5 ans (chiffre d'affaires, marges, résultat,
BPA, flux de trésorerie, dette, capitaux propres) et dividendes des 3 dernières années.

Source : Yahoo Finance via yfinance. Cache dans cache/financiers.json, rafraîchi tous les 30 jours,
complété par lots à chaque passage du bot (les comptes annuels changent peu).
"""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

FICHIER = Path("cache") / "financiers.json"
DUREE = 30

INFO = {  # champ yfinance -> clé courte
    "longName": "nom", "longBusinessSummary": "desc", "country": "pays", "city": "ville", "website": "site",
    "fullTimeEmployees": "eff", "industry": "ind", "currency": "dev", "financialCurrency": "devf",
    "marketCap": "cap", "enterpriseValue": "ve", "trailingPE": "per", "forwardPE": "perp", "priceToBook": "pb",
    "priceToSalesTrailing12Months": "ps", "enterpriseToEbitda": "ve_ebitda", "pegRatio": "peg",
    "dividendYield": "rdt", "payoutRatio": "distrib", "beta": "beta", "returnOnEquity": "roe",
    "returnOnAssets": "roa", "profitMargins": "marge_nette", "operatingMargins": "marge_op",
    "grossMargins": "marge_brute", "revenueGrowth": "croiss_ca", "earningsGrowth": "croiss_bpa",
    "debtToEquity": "dette_cp", "currentRatio": "liquidite", "totalCash": "tresorerie", "totalDebt": "dette",
    "freeCashflow": "fcf", "targetMeanPrice": "obj", "targetLowPrice": "obj_bas", "targetHighPrice": "obj_haut",
    "recommendationKey": "reco", "numberOfAnalystOpinions": "n_ana", "sharesOutstanding": "actions",
    "trailingEps": "bpa", "forwardEps": "bpa_p", "heldPercentInsiders": "dirigeants",
}
LIGNES = {  # ligne des comptes annuels -> clé courte
    "Total Revenue": "ca", "Gross Profit": "mb", "Operating Income": "rop", "EBITDA": "ebitda",
    "Net Income": "rn", "Diluted EPS": "bpa", "Free Cash Flow": "fcf", "Operating Cash Flow": "flux_op",
    "Capital Expenditure": "capex", "Total Debt": "dette", "Cash And Cash Equivalents": "cash",
    "Stockholders Equity": "cp", "Ordinary Shares Number": "actions",
}


def _propre(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else (round(x, 4) if abs(x) < 1000 else round(x))


def charger() -> dict:
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _un(t: str) -> dict | None:
    import yfinance as yf
    tk = yf.Ticker(t)
    out = {"le": date.today().isoformat()}
    try:
        info = tk.info or {}
    except Exception:  # noqa: BLE001
        info = {}
    for k, c in INFO.items():
        v = info.get(k)
        if v is None:
            continue
        if c == "desc":
            out[c] = str(v)[:900]
        elif isinstance(v, str):
            out[c] = v
        else:
            out[c] = _propre(v)
    if out.get("rdt") and out["rdt"] > 1:  # yfinance donne parfois le rendement en %
        out["rdt"] = round(out["rdt"] / 100, 4)
    comptes = {}
    for f in ("income_stmt", "cashflow", "balance_sheet"):
        try:
            df = getattr(tk, f)
        except Exception:  # noqa: BLE001
            continue
        if df is None or getattr(df, "empty", True):
            continue
        for ligne, c in LIGNES.items():
            if ligne in df.index and c not in comptes:
                s = df.loc[ligne]
                comptes[c] = {str(d.year): _propre(v) for d, v in s.items() if _propre(v) is not None}
    if comptes:
        annees = sorted({a for v in comptes.values() for a in v})[-5:]
        out["annees"] = annees
        out["comptes"] = {c: [v.get(a) for a in annees] for c, v in comptes.items()}
    try:
        dv = tk.dividends
        if dv is not None and len(dv):
            dv = dv[dv.index >= dv.index[-1] - __import__("pandas").Timedelta(days=3 * 365)]
            out["div"] = [[str(d.date()), _propre(v)] for d, v in dv.items()]
    except Exception:  # noqa: BLE001
        pass
    return out if len(out) > 2 else None


def completer(tickers: list[str], maxi: int = 250, demo: bool = False) -> dict:
    cache = charger()
    if demo:
        return {t: _demo(t) for t in tickers}
    auj = date.today()
    def age(t):
        try:
            return (auj - date.fromisoformat(cache[t]["le"])).days
        except Exception:  # noqa: BLE001
            return 999
    a_faire = sorted([t for t in tickers if age(t) >= DUREE], key=age, reverse=True)[:maxi]
    if a_faire:
        t0, ok = time.time(), 0
        with ThreadPoolExecutor(8) as ex:
            for t, v in zip(a_faire, ex.map(lambda x: _essai(x), a_faire)):
                if v:
                    cache[t] = v
                    ok += 1
        print(f"  Données financières : {ok}/{len(a_faire)} entreprises mises à jour ({time.time() - t0:.0f} s), "
              f"{sum(1 for t in tickers if t in cache)}/{len(tickers)} en cache")
        FICHIER.parent.mkdir(exist_ok=True)
        FICHIER.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return cache


def _essai(t):
    try:
        return _un(t)
    except Exception:  # noqa: BLE001
        return None


def _demo(t: str) -> dict:
    import random
    r = random.Random(t)
    base = r.uniform(2e9, 80e9)
    croiss = r.uniform(-0.03, 0.15)
    ca = [base * (1 + croiss) ** i for i in range(5)]
    mn = r.uniform(0.03, 0.2)
    rn = [x * (mn + r.uniform(-0.02, 0.02)) for x in ca]
    act = r.uniform(1e8, 2e9)
    an = [str(2021 + i) for i in range(5)]
    return {"le": "demo", "nom": t, "desc": "Données simulées pour la démonstration : l'entreprise conçoit, fabrique et vend des produits dans plus de 40 pays.",
            "pays": r.choice(["France", "United States", "Germany", "Japan"]), "eff": r.randint(2000, 90000),
            "ind": "Industrie", "dev": "EUR", "cap": round(rn[-1] * r.uniform(10, 30)), "per": round(r.uniform(8, 35), 1),
            "perp": round(r.uniform(8, 30), 1), "pb": round(r.uniform(0.8, 6), 2), "ve_ebitda": round(r.uniform(5, 20), 1),
            "rdt": round(r.uniform(0, 0.05), 4), "distrib": round(r.uniform(0.1, 0.7), 2), "beta": round(r.uniform(0.6, 1.5), 2),
            "roe": round(r.uniform(0.03, 0.3), 3), "marge_nette": round(mn, 3), "marge_op": round(mn * 1.4, 3), "marge_brute": round(mn * 3, 3),
            "croiss_ca": round(croiss, 3), "dette_cp": round(r.uniform(10, 150), 1), "obj_bas": None, "reco": r.choice(["buy", "hold", "strong_buy"]),
            "n_ana": r.randint(3, 30), "annees": an,
            "comptes": {"ca": [round(x) for x in ca], "rop": [round(x * 1.4) for x in rn], "rn": [round(x) for x in rn],
                        "bpa": [round(x / act, 2) for x in rn], "fcf": [round(x * r.uniform(0.6, 1.3)) for x in rn],
                        "dette": [round(base * r.uniform(0.2, 0.6)) for _ in an], "cash": [round(base * r.uniform(0.05, 0.3)) for _ in an],
                        "cp": [round(base * r.uniform(0.4, 0.9)) for _ in an], "actions": [round(act)] * 5},
            "div": [[f"{2024 + i // 2}-{'05' if i % 2 == 0 else '11'}-15", round(r.uniform(0.3, 1.5), 2)] for i in range(5)]}
