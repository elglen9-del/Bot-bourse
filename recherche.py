"""Laboratoire de recherche : teste des stratégies sur ~15 ans de cours, hors échantillon.

Lancé par le workflow GitHub « Recherche » (ou en local : python recherche.py).
Les résultats s'affichent dans le compte rendu et sont écrits dans recherche_resultats.json.

Méthode
  - Période d'entraînement : 2011-2018 (on y choisit les réglages) ;
    période de validation : 2019 → aujourd'hui (jamais utilisée pour régler).
  - Frais : 0,15 % par ordre (0,3 % aller-retour).
  - Comparaison systématique avec l'achat-conservation équipondéré du même univers :
    l'univers est celui d'aujourd'hui (biais du survivant), ce biais touche autant la
    stratégie que la référence, c'est donc l'écart entre les deux qui compte.
"""
from __future__ import annotations

import json
import sys
import time
from itertools import product

import numpy as np
import pandas as pd

import fondamentaux as fd
from indicateurs import ajouter_indicateurs, rsi
from univers import construire_univers

FRAIS_ORDRE = 0.0015
DEBUT_VALID = "2019-01-01"
PERIODE = "16y"


# ----------------------------------------------------------------------------- données
def telecharger(tickers, periode=PERIODE, lot=100):
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), lot):
        part = tickers[i:i + lot]
        print(f"  téléchargement {i + len(part)}/{len(tickers)}", flush=True)
        brut = yf.download(part, period=periode, interval="1d", auto_adjust=True,
                           group_by="ticker", threads=True, progress=False)
        for tk in part:
            try:
                df = brut[tk] if isinstance(brut.columns, pd.MultiIndex) else brut
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                if len(df) > 300:
                    df.index = pd.to_datetime(df.index).tz_localize(None)
                    out[tk] = df
            except KeyError:
                pass
        time.sleep(0.5)
    return out


# ----------------------------------------------------------------------------- statistiques
def stats_mensuelles(r: pd.Series) -> dict:
    r = r.dropna()
    if len(r) < 12:
        return {"n_mois": len(r)}
    cum = (1 + r).cumprod()
    cagr = cum.iloc[-1] ** (12 / len(r)) - 1
    vol = r.std() * np.sqrt(12)
    dd = (cum / cum.cummax() - 1).min()
    return {"n_mois": len(r), "cagr": cagr, "vol": vol, "sharpe": (r.mean() * 12) / vol if vol else None,
            "max_dd": dd, "mois_pos": (r > 0).mean(), "calmar": cagr / -dd if dd < 0 else None}


def stats_trades(rend: list[float]) -> dict:
    if not rend:
        return {"n": 0}
    r = np.array(rend)
    g, p = r[r > 0], r[r <= 0]
    return {"n": len(r), "reussite": float((r > 0).mean()), "moy": float(r.mean()),
            "fp": float(g.sum() / -p.sum()) if p.sum() < 0 else None}


def fmt(s: dict) -> str:
    if "cagr" not in s:
        return "données insuffisantes"
    return (f"{s['cagr'] * 100:6.1f} %/an  vol {s['vol'] * 100:5.1f} %  Sharpe {s['sharpe']:5.2f}  "
            f"pire baisse {s['max_dd'] * 100:6.1f} %  mois + {s['mois_pos'] * 100:3.0f} %")


# ----------------------------------------------------------------------------- momentum mensuel
def fins_de_mois(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby(index.to_period("M")).max().values)


def momentum(closes: pd.DataFrame, indice: pd.Series | None, look=252, skip=21, n=20,
             regime=True, voladj=False, basse_vol=False, tendance=True):
    """Renvoie (rendements mensuels nets, référence équipondérée, rotation moyenne)."""
    rets = closes.pct_change(fill_method=None)
    vol = rets.rolling(126, min_periods=100).std() * np.sqrt(252)
    mom = closes.shift(skip) / closes.shift(look) - 1
    sma200 = closes.rolling(200, min_periods=180).mean()
    reg = (indice > indice.rolling(200).mean()) if indice is not None else None
    dates = fins_de_mois(closes.index)
    dates = dates[dates >= closes.index[0] + pd.Timedelta(days=400)]
    poids_prec = pd.Series(dtype=float)
    r_strat, r_ref, rotations = [], [], []
    for t, t1 in zip(dates[:-1], dates[1:]):
        p0, p1 = closes.loc[t], closes.loc[t1]
        ok = mom.loc[t].notna() & vol.loc[t].notna() & p0.notna() & p1.notna()
        r_actif = (p1 / p0 - 1)[ok]
        r_ref.append((t1, r_actif.mean()))
        elig = ok.copy()
        if tendance:
            elig &= closes.loc[t] > sma200.loc[t]
        if basse_vol:
            elig &= vol.loc[t] <= vol.loc[t][ok].quantile(0.7)
        score = (mom.loc[t] / vol.loc[t]) if voladj else mom.loc[t]
        score = score[elig & (mom.loc[t] > 0)]
        investi = not (regime and reg is not None and not bool(reg.asof(t)))
        choix = score.nlargest(n).index if investi else []
        poids = pd.Series(1 / len(choix), index=choix) if len(choix) else pd.Series(dtype=float)
        rot = poids.sub(poids_prec, fill_value=0).abs().sum()
        rotations.append(rot)
        brut = float((r_actif.reindex(poids.index).fillna(0) * poids).sum()) if len(poids) else 0.0
        r_strat.append((t1, brut - rot * FRAIS_ORDRE))
        # les poids dérivent avec les cours jusqu'au mois suivant
        if len(poids):
            val = poids * (1 + r_actif.reindex(poids.index).fillna(0))
            poids_prec = val / val.sum()
        else:
            poids_prec = poids
    s = pd.Series(dict(r_strat)).sort_index()
    b = pd.Series(dict(r_ref)).sort_index()
    return s, b, float(np.mean(rotations)) if rotations else 0.0


# ----------------------------------------------------------------------------- swing
def swing_trades(df_ind: pd.DataFrame, regime: pd.Series | None, variante: str):
    """Rendements nets des trades d'une variante swing sur une action (avec dates d'entrée)."""
    d = df_ind
    o, h, l, c = (d[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    sma5 = d["Close"].rolling(5).mean().to_numpy()
    atr = d["ATR14"].to_numpy()
    reg_ok = regime.reindex(d.index, method="ffill").fillna(False).to_numpy() if regime is not None else np.ones(len(d), bool)
    conf = ((d["Close"] > d["Close"].shift(1)) & (d["Close"] > d["Open"])).to_numpy()
    tend = (d["Close"] > d["SMA200"]).to_numpy()
    liq = (d["Valeur_echangee20"] >= 5e6).to_numpy() | ~np.isfinite(d["Valeur_echangee20"].to_numpy())
    if variante.startswith("rsi2"):
        seuil = 5 if "5" in variante.split("_")[1] else 10
        sig = (d["RSI2"] < seuil).to_numpy() & tend & liq
        sortie_sma5, duree, stop_k, obj_k = True, 10, (3.0 if "stop" in variante else None), None
        if "mom" in variante:  # tendance de fond confirmée : hausse sur 12 mois
            sig &= (d["Close"] / d["Close"].shift(252) - 1 > 0).to_numpy()
        if "court" in variante:
            duree = 5
    elif variante.startswith("rebond"):
        setup = ((d["RSI14"] < 35) | (d["RSI2"] < 10)) & (d["PctB"] < 0.1)
        sig = setup.astype(int).rolling(3, min_periods=1).max().astype(bool).to_numpy() & conf & tend & liq
        sortie_sma5, duree, stop_k, obj_k = False, 10, 1.5, "sma20"
    else:
        return []
    if "regime" in variante:
        sig &= reg_ok
    out, libre, n = [], 0, len(d)
    for i in np.flatnonzero(sig):
        if i < libre or i + 1 >= n or not np.isfinite(atr[i]):
            continue
        e = o[i + 1]
        stop = e - stop_k * atr[i] if stop_k else -np.inf
        obj = max(d["SMA20"].iat[i], e + atr[i]) if obj_k == "sma20" else np.inf
        res, j_fin = None, None
        for j in range(i + 1, min(i + 1 + duree, n)):
            if l[j] <= stop:
                res, j_fin = min(stop, o[j]), j
                break
            if h[j] >= obj:
                res, j_fin = max(obj, o[j]), j
                break
            if sortie_sma5 and c[j] > sma5[j]:
                res, j_fin = c[j], j
                break
        if res is None:
            if i + duree > n - 1:
                break
            j_fin = i + duree
            res = c[j_fin]
        frais = 4 * FRAIS_ORDRE if "fraisx2" in variante else 2 * FRAIS_ORDRE
        out.append((d.index[i], res / e - 1 - frais))
        libre = j_fin + 1
    return out


# ----------------------------------------------------------------------------- programme
def main():
    if sys.argv[1:2] == ["tournoi"]:         # tournoi des stratégies publiées
        import tournoi
        return tournoi.main(sys.argv[2:] or None)
    if sys.argv[1:2] == ["actifs"]:          # laboratoire ETF et cryptos uniquement
        from recherche_actifs import main_actifs
        return main_actifs()
    marches = sys.argv[1:] or ["paris", "us", "allemagne", "europe", "japon"]
    t0 = time.time()
    univers = construire_univers(marches)
    indices = {m: fd.INDICES[m] for m in {v["marche"] for v in univers.values()}}
    print(f"Univers : {len(univers)} actions, marchés {sorted(indices)}", flush=True)
    data = telecharger(list(univers) + list(indices.values()))
    print(f"Données : {len(data)} séries ({time.time() - t0:.0f} s)\n", flush=True)
    resultats = {"momentum": {}, "swing": {}}

    # ---- momentum : grille de réglages, choix sur l'entraînement, verdict sur la validation
    print("=" * 100 + "\nMOMENTUM MENSUEL (top N des meilleures actions sur 6 ou 12 mois, rééquilibré chaque mois)\n" + "=" * 100)
    grille = list(product([252, 126], [10, 20], [True, False], [False, True], [False, True]))
    for m, idx in sorted(indices.items()):
        tks = [t for t, v in univers.items() if v["marche"] == m and t in data]
        if len(tks) < 25 or idx not in data:
            continue
        closes = pd.DataFrame({t: data[t]["Close"] for t in tks}).sort_index()
        closes = closes[closes.index >= "2010-01-01"].ffill(limit=5)
        indice = data[idx]["Close"].reindex(closes.index).ffill()
        n_max = max(5, len(tks) // 5)
        lignes, vus = [], set()
        for look, n, reg, voladj, bvol in grille:
            n_eff = min(n, n_max)
            if (look, n_eff, reg, voladj, bvol) in vus:
                continue
            vus.add((look, n_eff, reg, voladj, bvol))
            s, b, rot = momentum(closes, indice, look=look, n=n_eff, regime=reg, voladj=voladj, basse_vol=bvol)
            tr, va = s[s.index < DEBUT_VALID], s[s.index >= DEBUT_VALID]
            lignes.append({"look": look, "n": n_eff, "regime": reg, "voladj": voladj, "basse_vol": bvol,
                           "train": stats_mensuelles(tr), "valid": stats_mensuelles(va), "tout": stats_mensuelles(s),
                           "rotation": rot, "serie": s})
        ref = stats_mensuelles(b)
        ref_tr, ref_va = stats_mensuelles(b[b.index < DEBUT_VALID]), stats_mensuelles(b[b.index >= DEBUT_VALID])
        ix_m = indice.groupby(indice.index.to_period("M")).last().pct_change().dropna()
        ix_m.index = ix_m.index.to_timestamp("M")
        ix_va = stats_mensuelles(ix_m[ix_m.index >= DEBUT_VALID])
        # choix : meilleur Sharpe sur l'entraînement uniquement
        valides = [x for x in lignes if x["train"].get("sharpe") is not None]
        meilleur = max(valides, key=lambda x: x["train"]["sharpe"])
        print(f"\n--- {m} ({len(tks)} actions) ---")
        print(f"  Référence équipondérée   entraînement : {fmt(ref_tr)}")
        print(f"                           validation   : {fmt(ref_va)}")
        print(f"  Indice {idx:<10}        validation   : {fmt(ix_va)}")
        print("  Top 5 réglages (classés sur l'entraînement), résultats en validation :")
        for x in sorted(valides, key=lambda x: -x["train"]["sharpe"])[:5]:
            nom = f"{x['look'] // 21} mois, top {x['n']}{', régime' if x['regime'] else ''}{', ajusté vol' if x['voladj'] else ''}{', basse vol' if x['basse_vol'] else ''}"
            print(f"    {nom:<46} entr. Sharpe {x['train']['sharpe']:5.2f} | VALID {fmt(x['valid'])} | rotation {x['rotation'] * 100:3.0f} %/mois")
        mv, rv = meilleur["valid"], ref_va
        bat = "cagr" in mv and "cagr" in rv and mv["sharpe"] > rv["sharpe"]
        print(f"  ⇒ Réglage retenu : {meilleur['look'] // 21} mois, top {meilleur['n']}, régime={meilleur['regime']}, "
              f"ajusté vol={meilleur['voladj']}, basse vol={meilleur['basse_vol']} → "
              f"{'BAT' if bat else 'NE BAT PAS'} la référence en validation (Sharpe {mv.get('sharpe', 0):.2f} vs {rv.get('sharpe', 0):.2f})")
        cum = (1 + meilleur["serie"]).cumprod()
        cum_b = (1 + b).cumprod()
        resultats["momentum"][m] = {
            "reglage": {k: meilleur[k] for k in ("look", "n", "regime", "voladj", "basse_vol")},
            "train": meilleur["train"], "valid": meilleur["valid"], "tout": meilleur["tout"],
            "ref_train": ref_tr, "ref_valid": ref_va, "ref_tout": ref, "indice_valid": ix_va,
            "bat_reference": bool(bat), "rotation": meilleur["rotation"],
            "courbe": {"dates": [str(d.date()) for d in cum.index], "strategie": [round(float(v), 4) for v in cum],
                       "reference": [round(float(v), 4) for v in cum_b.reindex(cum.index).ffill()]},
        }

    # ---- rotation entre indices (pas de biais du survivant)
    print("\n" + "=" * 100 + "\nROTATION D'INDICES (chaque mois : les indices en tendance haussière, sinon liquidités)\n" + "=" * 100)
    idx_cl = pd.DataFrame({m: data[i]["Close"] for m, i in indices.items() if i in data}).sort_index()
    idx_cl = idx_cl[idx_cl.index >= "2009-06-01"].ffill(limit=5)
    resultats["rotation"] = {}
    if idx_cl.shape[1] >= 3:
        lignes = []
        for look, n, absolu in product([252, 189, 126], [1, 2, 3], [True, False]):
            s_r, b_r, rot = momentum(idx_cl, None, look=look, skip=0, n=n, regime=False, voladj=False,
                                     basse_vol=False, tendance=absolu)
            lignes.append({"look": look, "n": n, "absolu": absolu, "train": stats_mensuelles(s_r[s_r.index < DEBUT_VALID]),
                           "valid": stats_mensuelles(s_r[s_r.index >= DEBUT_VALID]), "tout": stats_mensuelles(s_r),
                           "rotation": rot, "serie": s_r, "ref": b_r})
        b_r = lignes[0]["ref"]
        sp = idx_cl["US"].groupby(idx_cl.index.to_period("M")).last().pct_change().dropna() if "US" in idx_cl else None
        if sp is not None:
            sp.index = sp.index.to_timestamp("M")
        print(f"  Tous les indices à parts égales  entr. : {fmt(stats_mensuelles(b_r[b_r.index < DEBUT_VALID]))}")
        print(f"                                   valid.: {fmt(stats_mensuelles(b_r[b_r.index >= DEBUT_VALID]))}")
        if sp is not None:
            print(f"  S&P 500 seul                     valid.: {fmt(stats_mensuelles(sp[sp.index >= DEBUT_VALID]))}")
        for x in sorted(lignes, key=lambda x: -(x["train"].get("sharpe") or -9))[:6]:
            nom = f"{x['look'] // 21} mois, {x['n']} indice(s){', filtre MM200 (sinon liquidités)' if x['absolu'] else ''}"
            print(f"    {nom:<48} entr. Sharpe {x['train']['sharpe']:5.2f} | VALID {fmt(x['valid'])}")
        m_r = max(lignes, key=lambda x: x["train"].get("sharpe") or -9)
        ref_v = stats_mensuelles(b_r[b_r.index >= DEBUT_VALID])
        print(f"  ⇒ Retenu : {m_r['look'] // 21} mois, {m_r['n']} indice(s), filtre={m_r['absolu']} → "
              f"{'BAT' if m_r['valid'].get('sharpe', 0) > ref_v.get('sharpe', 0) else 'NE BAT PAS'} la référence en validation, "
              f"pire baisse {m_r['valid'].get('max_dd', 0) * 100:.1f} % vs {ref_v.get('max_dd', 0) * 100:.1f} %")
        cum = (1 + m_r["serie"]).cumprod()
        resultats["rotation"] = {"reglage": {k: m_r[k] for k in ("look", "n", "absolu")}, "train": m_r["train"],
                                 "valid": m_r["valid"], "tout": m_r["tout"], "ref_valid": ref_v,
                                 "courbe": {"dates": [str(d.date()) for d in cum.index], "strategie": [round(float(v), 4) for v in cum],
                                            "reference": [round(float(v), 4) for v in (1 + b_r).cumprod().reindex(cum.index).ffill()]}}

    # ---- swing : variantes améliorées
    print("\n" + "=" * 100 + "\nSWING (trades de quelques jours, frais 0,3 % aller-retour)\n" + "=" * 100)
    variantes = ["rebond", "rsi2_10", "rsi2_10_regime", "rsi2_5_regime", "rsi2_5_regime_stop",
                 "rsi2_5_regime_mom", "rsi2_5_regime_mom_stop", "rsi2_5_regime_mom_court", "rsi2_10_regime_mom",
                 "rsi2_5_regime_mom_fraisx2"]
    for m, idx in sorted(indices.items()):
        tks = [t for t, v in univers.items() if v["marche"] == m and t in data]
        if len(tks) < 25 or idx not in data:
            continue
        ix = data[idx]["Close"]
        regime = ix > ix.rolling(200).mean()
        acc = {v: [] for v in variantes}
        for t in tks:
            d = ajouter_indicateurs(data[t])
            for v in variantes:
                acc[v] += swing_trades(d, regime, v)
        print(f"\n--- {m} ({len(tks)} actions) ---")
        resultats["swing"][m] = {}
        for v in variantes:
            tr = [r for dt, r in acc[v] if str(dt.date()) < DEBUT_VALID]
            va = [r for dt, r in acc[v] if str(dt.date()) >= DEBUT_VALID]
            st, sv = stats_trades(tr), stats_trades(va)
            resultats["swing"][m][v] = {"train": st, "valid": sv}
            f = lambda s: (f"{s['n']:5d} trades {s['reussite'] * 100:3.0f} % gagnants {s['moy'] * 100:+.2f} %/trade "
                           f"FP {s['fp'] or 0:.2f}") if s["n"] else "aucun trade"
            print(f"  {v:<22} entr. {f(st)} | VALID {f(sv)}")

    # ---- règles exactes des stratégies du bot
    from strategie import ANCIENNES as STRATEGIES, backtest
    print("\n" + "=" * 100 + "\nSTRATÉGIES DU BOT (règles exactes utilisées dans l'app)\n" + "=" * 100)
    resultats["bot"] = {sid: {} for sid in STRATEGIES}
    for m, idx in sorted(indices.items()):
        tks = [t for t, v in univers.items() if v["marche"] == m and t in data]
        if len(tks) < 20 or idx not in data:
            continue
        ix = data[idx]["Close"]
        regime = ix > ix.rolling(200).mean()
        acc = {sid: [] for sid in STRATEGIES}
        for t in tks:
            base = ajouter_indicateurs(data[t])
            base["SMA5"] = base["Close"].rolling(5).mean()
            base["Regime"] = regime.reindex(base.index, method="ffill").fillna(False).astype(bool)
            for sid, st in STRATEGIES.items():
                acc[sid] += backtest(st.signaux(base.copy()), st)
        print(f"\n--- {m} ({len(tks)} actions) ---")
        for sid, st in STRATEGIES.items():
            tr = [x["rendement"] for x in acc[sid] if x["date"] < DEBUT_VALID]
            va = [x["rendement"] for x in acc[sid] if x["date"] >= DEBUT_VALID]
            a, b = stats_trades(tr), stats_trades(va)
            resultats["bot"][sid][m] = {"train": a, "valid": b}
            f = lambda s: (f"{s['n']:5d} trades {s['reussite'] * 100:3.0f} % gagnants {s['moy'] * 100:+.2f} %/trade "
                           f"FP {s['fp'] or 0:.2f}") if s["n"] else "aucun trade"
            print(f"  {st.nom:<24} entr. {f(a)} | VALID {f(b)}")
    # ---- variantes de la stratégie « Gap sur résultats »
    from strategie import Gap
    print("\n" + "=" * 100 + "\nGAP SUR RÉSULTATS : variantes (taille du bond, sortie, filtre de tendance)\n" + "=" * 100)
    variantes_gap = {
        "gap 5 %, sortie MM10, 20 j": Gap(0.05, 3, 20, True, False), "gap 5 %, tenue 20 j": Gap(0.05, 3, 20, False, False),
        "gap 5 %, tenue 10 j": Gap(0.05, 3, 10, False, False), "gap 8 %, sortie MM10, 20 j": Gap(0.08, 3, 20, True, False),
        "gap 5 %, sortie MM10, tendance": Gap(0.05, 3, 20, True, True), "gap 3 %, vol ×2, sortie MM10": Gap(0.03, 2, 20, True, False),
    }
    resultats["gap"] = {}
    for m, idx in sorted(indices.items()):
        tks = [t for t, v in univers.items() if v["marche"] == m and t in data]
        if len(tks) < 20:
            continue
        acc = {k: [] for k in variantes_gap}
        for t in tks:
            base = ajouter_indicateurs(data[t])
            for k, st in variantes_gap.items():
                acc[k] += backtest(st.signaux(base.copy()), st)
        print(f"\n--- {m} ({len(tks)} actions) ---")
        resultats["gap"][m] = {}
        for k in variantes_gap:
            tr = [x["rendement"] for x in acc[k] if x["date"] < DEBUT_VALID]
            va = [x["rendement"] for x in acc[k] if x["date"] >= DEBUT_VALID]
            a, b = stats_trades(tr), stats_trades(va)
            resultats["gap"][m][k] = {"train": a, "valid": b}
            f = lambda s: (f"{s['n']:5d} trades {s['reussite'] * 100:3.0f} % gagnants {s['moy'] * 100:+.2f} %/trade "
                           f"FP {s['fp'] or 0:.2f}") if s["n"] else "aucun trade"
            print(f"  {k:<32} entr. {f(a)} | VALID {f(b)}")
    resultats["date"] = time.strftime("%Y-%m-%d")

    print("\n--- Tous marchés confondus (validation 2019 → aujourd'hui) ---")
    for v in variantes:
        tous = [x for m in resultats["swing"].values() for x in [m[v]["valid"]] if x["n"]]
        if tous:
            n = sum(x["n"] for x in tous)
            moy = sum(x["moy"] * x["n"] for x in tous) / n
            reu = sum(x["reussite"] * x["n"] for x in tous) / n
            print(f"  {v:<28} {n:6d} trades  {reu * 100:3.0f} % gagnants  {moy * 100:+.3f} %/trade")

    def propre(o):
        if isinstance(o, dict):
            return {k: propre(v) for k, v in o.items() if k != "serie"}
        if isinstance(o, (list, tuple)):
            return [propre(v) for v in o]
        if isinstance(o, (np.floating, float)):
            return None if not np.isfinite(o) else round(float(o), 5)
        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.bool_):
            return bool(o)
        return o

    try:
        ancien = json.load(open("recherche_resultats.json", encoding="utf-8"))
    except Exception:  # noqa: BLE001
        ancien = {}
    final = propre(resultats)
    if "actifs" in ancien:
        final["actifs"] = ancien["actifs"]
    with open("recherche_resultats.json", "w", encoding="utf-8") as fh:
        json.dump(final, fh, ensure_ascii=False)
    print(f"\nTerminé en {(time.time() - t0) / 60:.1f} min. Rappel : univers actuel (biais du survivant), "
          "comparer surtout l'écart avec la référence ; les performances passées ne garantissent rien.")


if __name__ == "__main__":
    main()
