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

COLS = ["t", "p1", "p5", "p10", "p21", "vr", "atr", "h52", "nh", "gap", "rsi", "m20", "m50", "m200", "liq", "sp", "sec", "res",
        "set", "ent", "stp", "d20", "rs", "p63", "ht"]
# set  setup swing : "cassure" (sort d'une consolidation de 4 semaines avec du volume), "repli" (tendance
#      haussière qui revient vers sa moyenne 20 jours sur un volume calme), "tendance" (moyennes alignées
#      20 > 50 > 200 et en hausse) ou vide
# ent  entrée suggérée   stp  stop suggéré (sous le dernier creux, borné entre 1 et 3 amplitudes moyennes)
# d20  écart à la moyenne 20 jours   rs  force relative 1-99 dans son marché (3, 6 et 12 mois, façon IBD)
# p63  variation sur 3 mois          ht  plus haut des 20 dernières séances (hors aujourd'hui)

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
    st, ent, stp, d20, ht = _setup(c, h, l, v, cl, atr or 0.02, rsi, vm)
    sc = [perf(63), perf(126), perf(252)]
    rs_brut = (2 * sc[0] + (sc[1] if sc[1] is not None else sc[0]) + (sc[2] if sc[2] is not None else sc[0])) if sc[0] is not None else None
    return [tk, _r(perf(1), 5), _r(perf(5), 5), _r(perf(10), 5), _r(perf(21), 5),
            _r(float(v.iloc[-1]) / vm, 2) if vm else None, _r(atr, 4), _r(cl / haut - 1, 4), nh,
            _r(float(o.iloc[-1]) / float(c.iloc[-2]) - 1, 5) if len(c) > 1 else None, _r(rsi, 1),
            mm(20), mm(50), mm(200), 1, spark, s.get("sec"), s.get("res"),
            st, _r(ent, 4), _r(stp, 4), _r(d20, 4), rs_brut, _r(perf(63), 4), _r(ht, 4)]


def _setup(c, h, l, v, cl, atr, rsi, vm):
    """Setup swing du jour, entrée et stop suggérés. Règles classiques de swing trading, à jour de la clôture."""
    if len(c) < 60:
        return "", None, None, None, None
    sma = lambda n: c.rolling(n).mean()
    s20, s50, s200 = sma(20), sma(50), sma(200) if len(c) >= 200 else None
    m20, m50 = float(s20.iloc[-1]), float(s50.iloc[-1])
    m200 = float(s200.iloc[-1]) if s200 is not None else None
    d20 = cl / m20 - 1
    ht = float(h.iloc[-21:-1].max())
    bas20 = float(l.iloc[-21:-1].min())
    creux = float(l.iloc[-5:].min())
    atr_abs = atr * cl
    hausse50 = m50 > float(s50.iloc[-11])
    aligne = cl > m20 > m50 and (m200 is None or m50 > m200) and hausse50

    def borne(stop):   # stop entre 1 et 3 amplitudes moyennes sous le cours
        return min(max(stop, cl - 3 * atr_abs), cl - 1 * atr_abs)

    # cassure : sortie par le haut d'une consolidation de 4 semaines, avec du volume.
    # Aujourd'hui (séance parfois en cours : volume partiel, seuil 1 fois la moyenne) ou hier (journée
    # complète, seuil 1,5 fois) à condition que le cours tienne au-dessus du niveau cassé.
    consolidation = lambda haut, bas: (haut - bas) / cl <= max(0.15, 6 * atr)
    if cl > ht and consolidation(ht, bas20) and cl > m50 and vm and float(v.iloc[-1]) >= 1.0 * vm:
        return "cassure", cl, borne(min(creux, ht) * 0.995), d20, ht
    if len(c) > 23:
        ht1, bas1 = float(h.iloc[-22:-2].max()), float(l.iloc[-22:-2].min())
        vm1 = float(v.iloc[-22:-2].mean())
        if (float(c.iloc[-2]) > ht1 and cl >= ht1 and consolidation(ht1, bas1) and cl > m50
                and vm1 and float(v.iloc[-2]) >= 1.5 * vm1):
            return "cassure", cl, borne(min(creux, ht1) * 0.995), d20, ht1
    # repli : tendance haussière, recul de 3 % ou plus depuis le plus haut de 10 jours, retour près de la MM20,
    # volume calme pendant le recul, RSI revenu au milieu
    haut10 = float(c.iloc[-10:].max())
    perf_avant = cl / float(c.iloc[-43]) - 1 if len(c) > 43 else 0
    vol_calme = vm and float(v.iloc[-3:].mean()) < vm
    if (cl > m50 and m20 > m50 and hausse50 and perf_avant >= 0.05 and cl <= haut10 * 0.97
            and -0.03 <= d20 <= 0.02 and 35 <= rsi <= 58 and vol_calme):
        return "repli", float(h.iloc[-1]) * 1.002, borne(creux * 0.995), d20, ht
    if aligne and d20 <= 0.08:
        return "tendance", cl, borne(min(creux, m20) * 0.995), d20, ht
    return "", cl, cl - 1.5 * atr_abs, d20, ht


def meteo(donnees: dict, idx: str | None, rs: list, i) -> dict:
    """Météo du marché : indice au-dessus de ses moyennes 50 et 200 jours, et part des actions au-dessus de la MM50."""
    pct50 = sum(1 for r in rs if r[i("m50")]) / len(rs) if rs else None
    out = {"pct_mm50": round(pct50, 3) if pct50 is not None else None}
    if idx and idx in donnees:
        c = donnees[idx]["Close"].dropna()
        if len(c) > 200:
            out.update({"ix_mm50": bool(c.iloc[-1] > c.iloc[-50:].mean()), "ix_mm200": bool(c.iloc[-1] > c.iloc[-200:].mean()),
                        "ix_p5": round(float(c.iloc[-1] / c.iloc[-6] - 1), 4), "ix_p21": round(float(c.iloc[-1] / c.iloc[-22] - 1), 4)})
    a, b, p = out.get("ix_mm50"), out.get("ix_mm200"), pct50 or 0
    if a and b and p >= 0.5:
        out["statut"] = "favorable"
    elif b is False and p < 0.4:
        out["statut"] = "defavorable"
    else:
        out["statut"] = "prudence"
    return out


def construire(donnees: dict, univers: dict, demo: bool = False, indices: dict | None = None) -> dict:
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
            "meteo": meteo(donnees, (indices or {}).get(m), rs, i),
            "setups": sum(1 for r in rs if r[i("set")] in ("cassure", "repli") and r[i("liq")]),
        }
        # force relative : rang 1-99 du score 3/6/12 mois au sein du marché
        notes = sorted(r[i("rs")] for r in rs if r[i("rs")] is not None)
        for r in rs:
            x = r[i("rs")]
            if x is not None and notes:
                import bisect
                r[i("rs")] = max(1, min(99, round(bisect.bisect_left(notes, x) / len(notes) * 100)))
    return {"cols": COLS, "lignes": lignes, "respiration": respiration, "le": datetime.now().isoformat(timespec="minutes")}
