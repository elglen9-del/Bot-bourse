"""Laboratoire ETF et cryptos : filtres de tendance, cassure et rotation, hors échantillon.

ETF : entraînement jusqu'à fin 2018, validation 2019 → aujourd'hui (ETF américains, longue histoire ;
      les signaux valent pour leurs équivalents européens, ex. SPY ↔ ESE/PSP5, QQQ ↔ PUST).
Crypto : entraînement jusqu'à fin 2020, validation 2021 → aujourd'hui.
Critère « plus sûr » : en validation, une stratégie est retenue pour un actif si son ratio de
Sharpe est au moins égal à celui de la simple conservation ET que sa pire baisse est au moins
10 points moins profonde.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

import strategies_actifs as sa
from univers import CRYPTO, ETF

ICI = Path(__file__).resolve().parent
COUPURE = {"ETF": "2019-01-01", "Crypto": "2021-01-01"}
PANIER_ETF = ["SPY", "QQQ", "IWM", "VWO", "GLD", "TLT", "SMH", "XLE"]
REGLES_TEST = ["mm200", "mm100", "mm50", "croisement", "cassure"]


def telecharger(tickers):
    import yfinance as yf
    brut = yf.download(tickers, period="max", interval="1d", auto_adjust=True, group_by="ticker",
                       threads=True, progress=False)
    out = {}
    for t in tickers:
        try:
            c = brut[t]["Close"].dropna()
            c.index = pd.to_datetime(c.index).tz_localize(None)
            if len(c) > 400:
                out[t] = c[c.index >= "2005-01-01"]
        except KeyError:
            pass
    return out


def fmt(s):
    if "cagr" not in s:
        return "données insuffisantes"
    return (f"{s['cagr'] * 100:6.1f} %/an  Sharpe {s['sharpe']:5.2f}  pire baisse {s['max_dd'] * 100:6.1f} %"
            + (f"  investi {s['expo'] * 100:3.0f} %" if "expo" in s else ""))


def main_actifs():
    t0 = time.time()
    tickers = list(ETF) + list(CRYPTO)
    data = telecharger(tickers)
    print(f"Données : {len(data)} séries ({time.time() - t0:.0f} s)")
    res = {"par_actif": {}, "rotation": {}}
    for classe, liste in (("ETF", ETF), ("Crypto", CRYPTO)):
        coupure, an, frais = COUPURE[classe], sa.ANNEE[classe], sa.FRAIS[classe]
        print("\n" + "=" * 100 + f"\n{classe.upper()} : règles de tendance par actif (entraînement → validation à partir de {coupure})\n" + "=" * 100)
        for t in liste:
            if t not in data:
                continue
            c = data[t]
            if (c.index >= coupure).sum() < an or (c.index < coupure).sum() < an:
                print(f"  {t:<9} historique trop court pour une validation ({c.index[0].date()})")
                continue
            lignes = {}
            for regle in ["conserver"] + REGLES_TEST:
                p = sa.position(c, regle)
                r = sa.rendements(c, p, frais)
                lignes[regle] = {"train": sa.stats(r[r.index < coupure], an, p), "valid": sa.stats(r[r.index >= coupure], an, p)}
            ok = [k for k in REGLES_TEST if lignes[k]["train"].get("sharpe") is not None]
            choisie = max(ok, key=lambda k: lignes[k]["train"]["sharpe"])
            bh, v = lignes["conserver"]["valid"], lignes[choisie]["valid"]
            sur = ("sharpe" in v and v["sharpe"] >= (bh.get("sharpe") or 0) and v["max_dd"] >= bh["max_dd"] + 0.10)
            res["par_actif"][t] = {"classe": classe, "regle": choisie, "plus_sur": bool(sur),
                                   "regles": lignes, "coupure": coupure}
            print(f"  {t:<9} conserver  VALID {fmt(bh)}")
            print(f"  {'':<9} {sa.NOMS[choisie]:<22} VALID {fmt(v)}  → {'RETENUE (plus sûre)' if sur else 'non retenue'}")

        # ---- rotation
        panier = [t for t in (PANIER_ETF if classe == "ETF" else list(CRYPTO)) if t in data]
        closes = pd.DataFrame({t: data[t] for t in panier}).sort_index()
        closes = closes[closes.index >= ("2006-01-01" if classe == "ETF" else "2017-01-01")].ffill(limit=5)
        ref = closes.pct_change().mean(axis=1).fillna(0)       # panier à parts égales (rééquilibré chaque jour)
        ref_s = sa.stats(ref[ref.index >= coupure], an)
        print(f"\n  ROTATION {classe} (panier : {', '.join(panier)})")
        print(f"    Panier à parts égales   VALID {fmt(ref_s)}")
        grille = ([(126, 1, 'mois', 200), (126, 2, 'mois', 200), (252, 1, 'mois', 200), (252, 2, 'mois', 200), (63, 1, 'mois', 200), (126, 2, 'mois', None)]
                  if classe == "ETF" else
                  [(30, 1, 'semaine', 50), (60, 1, 'semaine', 50), (90, 1, 'semaine', 100), (30, 2, 'semaine', 50), (90, 2, 'mois', 100), (60, 3, 'semaine', 50)])
        lignes = []
        for look, n, freq, filtre in grille:
            r, choix = sa.rotation(closes, look, n, freq, filtre, frais)
            lignes.append({"look": look, "n": n, "freq": freq, "filtre": filtre,
                           "train": sa.stats(r[r.index < coupure], an), "valid": sa.stats(r[r.index >= coupure], an),
                           "dernier_choix": list(choix.items())[-1] if choix else None})
            x = lignes[-1]
            print(f"    {look} j, top {n}, chaque {freq}, filtre MM{filtre or '-':<4} entr. Sharpe {x['train'].get('sharpe') or 0:5.2f} | VALID {fmt(x['valid'])}")
        m = max([x for x in lignes if x["train"].get("sharpe") is not None], key=lambda x: x["train"]["sharpe"])
        sur = ("sharpe" in m["valid"] and m["valid"]["sharpe"] >= (ref_s.get("sharpe") or 0)
               and m["valid"]["max_dd"] >= ref_s["max_dd"] + 0.10)
        print(f"    ⇒ retenue : {m['look']} j, top {m['n']}, chaque {m['freq']}, filtre MM{m['filtre']} → {'PLUS SÛRE que le panier' if sur else 'pas meilleure que le panier'}")
        res["rotation"][classe] = {**{k: m[k] for k in ("look", "n", "freq", "filtre", "train", "valid")},
                                   "panier": panier, "reference_valid": ref_s, "plus_sur": bool(sur), "coupure": coupure}
    res["date"] = time.strftime("%Y-%m-%d")

    f = ICI / "recherche_resultats.json"
    try:
        tout = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        tout = {}
    def propre(o):
        if isinstance(o, dict):
            return {k: propre(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [propre(v) for v in o]
        if isinstance(o, (float, np.floating)):
            return None if not np.isfinite(o) else round(float(o), 5)
        return o
    tout["actifs"] = propre(res)
    f.write_text(json.dumps(tout, ensure_ascii=False), encoding="utf-8")
    print(f"\nTerminé en {(time.time() - t0) / 60:.1f} min.")


if __name__ == "__main__":
    main_actifs()
