"""Écran de suivi : pour chaque action, les indicateurs utiles au trading court terme.

Colonnes (une ligne par action, format compact pour l'app) :
  t      symbole
  p1     variation du jour            p5   sur 1 semaine (5 séances)
  p10    sur 2 semaines (10 séances)  p21  sur 1 mois
  vr     volume relatif (séance / moyenne 20 séances)
  atr    amplitude moyenne d'une séance (ATR 14, en % du cours)
  h52    écart au plus haut 52 semaines (0 = au plus haut)
  nh     1 si nouveau plus haut 52 semaines aujourd'hui
  gap    écart d'ouverture du jour     rsi  RSI 14
  m20    1 si au-dessus de la moyenne 20 jours ; m50 idem 50 jours ; m200 idem 200 jours
  liq    1 si assez liquide (valeur échangée ≥ 20e centile du marché)
  sp     mini-courbe : 15 dernières clôtures (base 100)
  sec    secteur (français)            res  date des prochains résultats (si connue)

Plus, par marché, la « respiration » du marché façon Finviz : actions en hausse / baisse,
nouveaux plus hauts / plus bas, part au-dessus des moyennes 50 et 200 jours.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

COLS = ["t", "p1", "p5", "p10", "p21", "vr", "atr", "h52", "nh", "gap", "rsi", "m20", "m50", "m200", "liq", "sp", "sec", "res"]

SECTEURS = {
    "Technology": "Technologie", "Information Technology": "Technologie", "Healthcare": "Santé",
    "Health Care": "Santé", "Financial Services": "Finance", "Financials": "Finance",
    "Consumer Cyclical": "Consommation cyclique", "Consumer Discretionary": "Consommation cyclique",
    "Consumer Defensive": "Consommation de base", "Consumer Staples": "Consommation de base",
    "Industrials": "Industrie", "Energy": "Énergie", "Basic Materials": "Matériaux", "Materials": "Matériaux",
    "Communication Services": "Télécoms et médias", "Utilities": "Services publics", "Real Estate": "Immobilier",
}
FICHIER = Path("cache") / "secteurs.json"


def charger_secteurs() -> dict:
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def completer_secteurs(tickers: list[str], maxi: int = 500, demo: bool = False) -> dict:
    """Secteur et date des prochains résultats, mis en cache (secteur : permanent ; résultats : 5 jours).
    On complète au plus `maxi` actions par passage pour rester rapide."""
    cache = charger_secteurs()
    if demo:
        noms = list(SECTEURS.values())
        return {t: {"sec": noms[hash(t) % len(noms)], "res": None, "le": "demo"} for t in tickers}
    auj = date.today()
    a_faire = []
    for t in tickers:
        c = cache.get(t)
        if not c:
            a_faire.append((0, t))
        else:
            try:
                age = (auj - date.fromisoformat(c.get("le", "2000-01-01"))).days
            except ValueError:
                age = 99
            res_passe = c.get("res") and c["res"] < auj.isoformat()
            if age >= 5 or res_passe:
                a_faire.append((1, t))
    a_faire = [t for _, t in sorted(a_faire)][:maxi]
    if a_faire:
        import yfinance as yf

        def un(t):
            try:
                tk = yf.Ticker(t)
                info = tk.info or {}
                res = None
                try:
                    cal = tk.calendar or {}
                    d = cal.get("Earnings Date") if isinstance(cal, dict) else None
                    if isinstance(d, (list, tuple)) and d:
                        d = d[0]
                    if d is not None:
                        res = pd.Timestamp(d).date().isoformat()
                except Exception:  # noqa: BLE001
                    pass
                sec = info.get("sector") or info.get("sectorDisp")
                return t, {"sec": SECTEURS.get(sec, sec), "res": res if res and res >= auj.isoformat() else None,
                           "le": auj.isoformat()}
            except Exception:  # noqa: BLE001
                return t, None
        t0 = time.time()
        with ThreadPoolExecutor(8) as ex:
            for t, v in ex.map(un, a_faire):
                if v:
                    if not v["sec"] and cache.get(t, {}).get("sec"):
                        v["sec"] = cache[t]["sec"]
                    cache[t] = v
        print(f"  Secteurs et dates de résultats : {len(a_faire)} actions mises à jour ({time.time() - t0:.0f} s), "
              f"{sum(1 for t in tickers if cache.get(t, {}).get('sec'))}/{len(tickers)} connues")
        FICHIER.parent.mkdir(exist_ok=True)
        FICHIER.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache


def _r(x, n=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, n) if np.isfinite(x) else None


def ligne(tk: str, d: pd.DataFrame, info_sec: dict | None) -> list | None:
    d = d.dropna(subset=["Close"])
    if len(d) < 30:
        return None
    c, o, h, l, v = d["Close"], d["Open"], d["High"], d["Low"], d["Volume"]
    cl = float(c.iloc[-1])
    perf = lambda n: cl / float(c.iloc[-1 - n]) - 1 if len(c) > n else None
    vm = float(v.iloc[-21:-1].mean()) if len(v) > 21 else None
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = float(tr.iloc[-14:].mean()) / cl if cl else None
    an = c.iloc[-252:]
    haut = float(an.max())
    nh = int(len(c) > 60 and cl >= float(c.iloc[-252:-1].max()))
    delta = c.diff()
    g = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    p = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = float(100 - 100 / (1 + g.iloc[-1] / p.iloc[-1])) if p.iloc[-1] else 100.0
    mm = lambda n: int(cl > float(c.iloc[-n:].mean())) if len(c) >= n else None
    sp = c.iloc[-15:]
    spark = [round(float(x / sp.iloc[0] * 100), 1) for x in sp]
    s = info_sec or {}
    return [tk, _r(perf(1), 5), _r(perf(5), 5), _r(perf(10), 5), _r(perf(21), 5),
            _r(float(v.iloc[-1]) / vm, 2) if vm else None, _r(atr, 4), _r(cl / haut - 1, 4), nh,
            _r(float(o.iloc[-1]) / float(c.iloc[-2]) - 1, 5) if len(c) > 1 else None, _r(rsi, 1),
            mm(20), mm(50), mm(200), 1, spark, s.get("sec"), s.get("res")]


def construire(donnees: dict, univers: dict, demo: bool = False) -> dict:
    tks = [t for t in univers if t in donnees]
    sec = completer_secteurs(tks, demo=demo)
    lignes, valeur = [], {}
    for t in tks:
        try:
            r = ligne(t, donnees[t], sec.get(t))
        except Exception:  # noqa: BLE001
            r = None
        if r:
            d = donnees[t]
            valeur[t] = float((d["Close"] * d["Volume"]).iloc[-20:].mean())
            lignes.append(r)
    # liquidité relative au marché : on signale les 20 % les moins échangés
    par_m = {}
    for r in lignes:
        par_m.setdefault(univers[r[0]]["marche"], []).append(r)
    respiration = {}
    for m, rs in par_m.items():
        vals = sorted(valeur[r[0]] for r in rs)
        seuil = vals[int(len(vals) * 0.2)] if vals else 0
        for r in rs:
            r[COLS.index("liq")] = int(valeur[r[0]] >= seuil)
        n = len(rs)
        i = COLS.index
        respiration[m] = {
            "n": n,
            "hausse": sum(1 for r in rs if (r[i("p1")] or 0) > 0), "baisse": sum(1 for r in rs if (r[i("p1")] or 0) < 0),
            "nouveaux_hauts": sum(r[i("nh")] for r in rs),
            "nouveaux_bas": sum(1 for r in rs if r[i("h52")] is not None and donnees[r[0]]["Close"].iloc[-1] <= donnees[r[0]]["Close"].iloc[-252:].min()),
            "au_dessus_mm50": round(sum(1 for r in rs if r[i("m50")]) / n, 3) if n else None,
            "au_dessus_mm200": round(sum(1 for r in rs if r[i("m200")]) / n, 3) if n else None,
            "hausse_1s": sum(1 for r in rs if (r[i("p5")] or 0) > 0),
        }
    return {"cols": COLS, "lignes": lignes, "respiration": respiration, "le": datetime.now().isoformat(timespec="minutes")}
