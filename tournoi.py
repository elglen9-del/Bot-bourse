"""Tournoi des stratégies : toutes les candidates dans le même simulateur de portefeuille.

Chaque stratégie est reprise telle que publiée (aucun réglage ajusté sur nos données) :

  momentum_12_1      Jegadeesh & Titman (1993) : les 10 meilleures sur 12 mois (hors dernier mois),
                     rééquilibré chaque fin de mois.
  proche_plus_haut   George & Hwang (2004) : les 10 actions les plus proches de leur plus haut
                     52 semaines, rééquilibré chaque fin de mois.
  momentum_court     Medhat & Schmeling (2021) : parmi les titres au volume anormalement élevé
                     le mois écoulé, les 10 meilleures du mois.
  cassure_52s        Huddart, Lang & Yetman (2009) : clôture à un nouveau plus haut 52 semaines
                     avec un volume au moins 1,5 fois la moyenne ; sortie sous la moyenne 20 jours.
  gap_volume         écart d'ouverture d'au moins +5 % avec un volume triple, qui tient en clôture ;
                     sortie sous la moyenne 5 jours (règle Gap du bot).
  rsi2               Connors (2008) : RSI 2 jours sous 10 au-dessus de la moyenne 200 jours ;
                     sortie au-dessus de la moyenne 5 jours.
  ibs                Pagonidis : clôture dans les 15 % bas de la séance, au-dessus de la moyenne
                     200 jours ; sortie dès une clôture au-dessus du plus haut de la veille.
  rebond_survente    l'ancienne stratégie du bot (référence).
  fin_de_mois        McConnell & Xu (2008) : l'indice détenu de l'avant-dernière séance du mois
                     à la 3e séance du mois suivant, liquidités le reste du temps.

Chaque stratégie est testée « pure » et avec le filtre de marché de Daniel & Moskowitz (2016) :
pas de nouvelle position quand l'indice est sous sa moyenne 200 jours.

Simulateur commun : 10 positions au plus, 10 % du capital chacune, achat et vente à l'ouverture
du lendemain du signal, 0,15 % de frais par ordre. Entraînement 2011-2018, validation 2019 →.
Référence : toutes les actions de l'univers à parts égales, et l'indice.
Biais du survivant : l'univers est celui d'aujourd'hui ; il gonfle autant la référence,
c'est donc l'écart avec la référence qui compte.
"""
from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd

import fondamentaux as fd
from univers import construire_univers

FRAIS = 0.0015
DEBUT_VALID = pd.Timestamp("2019-01-01")
DEBUT = pd.Timestamp("2011-01-01")
K = 10

NOMS = {
    "momentum_12_1": "Momentum 12 mois", "proche_plus_haut": "Proche du plus haut 52 semaines",
    "momentum_court": "Momentum court terme (volume élevé)", "cassure_52s": "Cassure du plus haut 52 semaines",
    "gap_volume": "Gap avec volume", "rsi2": "RSI 2 (Connors)", "ibs": "Clôture en bas de séance (IBS)",
    "rebond_survente": "Rebond sur survente (ancienne)", "fin_de_mois": "Effet de fin de mois (indice)",
}
MENSUELLES = {"momentum_12_1", "proche_plus_haut", "momentum_court"}


def rsi(c: pd.DataFrame, n: int) -> pd.DataFrame:
    d = c.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    p = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + g / p.replace(0, np.nan))


def preparer(data: dict, tks: list[str]):
    f = lambda k: pd.DataFrame({t: data[t][k] for t in tks}).sort_index()
    C = f("Close"); idx = C.index[C.index >= DEBUT - pd.Timedelta(days=420)]
    O, H, L, C, V = (f(k).reindex(idx).ffill(limit=3) for k in ("Open", "High", "Low", "Close", "Volume"))
    dv = (C * V)
    liq = dv.rolling(20, min_periods=15).mean()
    liq_ok = liq.rank(axis=1, pct=True) >= 0.2          # on écarte les 20 % les moins liquides
    return O, H, L, C, V, liq_ok


def signaux(nom: str, O, H, L, C, V, liq_ok):
    """(signal à la clôture, score de priorité, règle de sortie) pour les stratégies à événements."""
    sma5, sma20, sma200 = (C.rolling(n, min_periods=int(n * .9)).mean() for n in (5, 20, 200))
    vmoy20, vmoy50 = V.rolling(20).mean().shift(1), V.rolling(50).mean().shift(1)
    tend = C > sma200
    if nom == "cassure_52s":
        haut = C.rolling(252, min_periods=240).max().shift(1)
        sig = (C > haut) & (V >= 1.5 * vmoy50) & liq_ok
        return sig, V / vmoy50, ("sous_mm", sma20, 60)
    if nom == "gap_volume":
        gap = O / C.shift(1) - 1
        sig = (gap >= 0.05) & (V >= 3 * vmoy20) & (C >= O * 0.99) & liq_ok
        return sig, gap, ("sous_mm", sma5, 20)
    if nom == "rsi2":
        r2 = rsi(C, 2)
        sig = (r2 < 10) & tend & liq_ok
        return sig, -r2, ("au_dessus_mm", sma5, 10)
    if nom == "ibs":
        ibs = (C - L) / (H - L).replace(0, np.nan)
        sig = (ibs < 0.15) & tend & liq_ok
        return sig, -ibs, ("au_dessus_haut_veille", H, 5)
    if nom == "rebond_survente":
        r14, r2 = rsi(C, 14), rsi(C, 2)
        sd = C.rolling(20).std()
        pctb = (C - (sma20 - 2 * sd)) / (4 * sd)
        setup = (((r14 < 35) | (r2 < 10)) & (pctb < 0.1)).astype(float).rolling(3, min_periods=1).max() > 0
        conf = (C > C.shift(1)) & (C > O)
        sig = setup & conf & tend & liq_ok
        return sig, -r14, ("au_dessus_mm", sma20, 10)
    raise ValueError(nom)


def cibles_mensuelles(nom: str, C, V, liq_ok) -> dict:
    """Pour chaque fin de mois : la liste des actions à détenir le mois suivant."""
    fins = pd.Series(C.index, index=C.index).groupby(C.index.to_period("M")).max().values
    sma200 = C.rolling(200, min_periods=180).mean()
    out = {}
    if nom == "momentum_12_1":
        score = C.shift(21) / C.shift(252) - 1
        elig = score > 0
    elif nom == "proche_plus_haut":
        score = C / C.rolling(252, min_periods=240).max()
        elig = C > sma200
    else:  # momentum_court
        dv = C * V
        anormal = dv.rolling(21).mean() / dv.rolling(252, min_periods=200).mean()
        score = C / C.shift(21) - 1
        elig = (anormal.rank(axis=1, pct=True) >= 0.8) & (score > 0)
    for t in fins:
        t = pd.Timestamp(t)
        if t < DEBUT:
            continue
        s = score.loc[t][(elig.loc[t] & liq_ok.loc[t]).fillna(False)].dropna()
        out[t] = list(s.nlargest(K).index)
    return out


def simuler(nom: str, O, H, L, C, V, liq_ok, regime: pd.Series, filtre: bool):
    """Portefeuille de K lignes. Renvoie (valeur quotidienne, liste des trades)."""
    dates = C.index[C.index >= DEBUT]
    reg = regime.reindex(C.index).ffill().fillna(False).astype(bool)
    o, c = O.to_numpy(), C.to_numpy()
    pos_date = {d: i for i, d in enumerate(C.index)}
    tks = list(C.columns)
    mensuelle = nom in MENSUELLES
    if mensuelle:
        cibles = cibles_mensuelles(nom, C, V, liq_ok)
    else:
        sig, score, (regle, ref, duree) = signaux(nom, O, H, L, C, V, liq_ok)
        sig_np, sc_np, ref_np = sig.fillna(False).to_numpy(), score.to_numpy(), ref.to_numpy()
    cash, lignes, trades, valeurs = 1.0, {}, [], []
    a_vendre, a_acheter = [], []
    for d in dates:
        i = pos_date[d]
        # 1) ordres de la veille, exécutés à l'ouverture
        for j in a_vendre:
            if j in lignes:
                q, pe, de = lignes.pop(j)
                px = o[i, j] if np.isfinite(o[i, j]) else c[i - 1, j]
                cash += q * px * (1 - FRAIS)
                trades.append((de, px * (1 - FRAIS) / (pe * (1 + FRAIS)) - 1, i - pos_date[de]))
        valeur_ouv = cash + sum(q * (o[i, j] if np.isfinite(o[i, j]) else c[i - 1, j]) for j, (q, _, _) in lignes.items())
        for j in a_acheter:
            if j in lignes or len(lignes) >= K or not np.isfinite(o[i, j]) or o[i, j] <= 0:
                continue
            mise = min(valeur_ouv / K, cash)
            if mise <= valeur_ouv * 0.02:
                continue
            q = mise / (o[i, j] * (1 + FRAIS))
            cash -= mise
            lignes[j] = (q, o[i, j], d)
        a_vendre, a_acheter = [], []
        # 2) valeur à la clôture
        valeurs.append((d, cash + sum(q * (c[i, j] if np.isfinite(c[i, j]) else pe) for j, (q, pe, _) in lignes.items())))
        # 3) décisions à la clôture pour le lendemain
        if mensuelle:
            if d in cibles:
                cible = set(tks.index(t) for t in cibles[d]) if (not filtre or reg.iloc[i]) else set()
                a_vendre = [j for j in lignes if j not in cible]
                a_acheter = [j for j in cible if j not in lignes]
        else:
            for j, (q, pe, de) in lignes.items():
                age = i - pos_date[de]
                cj = c[i, j]
                if not np.isfinite(cj):
                    continue
                sortir = age >= duree
                if regle == "sous_mm":
                    sortir |= age >= 1 and cj < ref_np[i, j]
                elif regle == "au_dessus_mm":
                    sortir |= cj > ref_np[i, j]
                else:  # au-dessus du plus haut de la veille
                    sortir |= cj > ref_np[i - 1, j]
                if sortir:
                    a_vendre.append(j)
            libres = K - len(lignes) + len(a_vendre)
            if libres > 0 and (not filtre or reg.iloc[i]):
                cand = np.flatnonzero(sig_np[i])
                cand = [j for j in cand if j not in lignes]
                if cand:
                    cand.sort(key=lambda j: -(sc_np[i, j] if np.isfinite(sc_np[i, j]) else -1e9))
                    a_acheter = cand[:libres]
    v = pd.Series(dict(valeurs)).sort_index()
    return v, trades


def fin_de_mois(indice: pd.Series):
    """Indice détenu de l'avant-dernière séance du mois (clôture) à la 3e séance du mois suivant."""
    ix = indice[indice.index >= DEBUT - pd.Timedelta(days=40)].dropna()
    r = ix.pct_change().fillna(0)
    rang_fin = ix.groupby(ix.index.to_period("M")).cumcount(ascending=False)  # 0 = dernière séance
    rang_deb = ix.groupby(ix.index.to_period("M")).cumcount()                 # 0 = première séance
    tenu = (rang_fin == 0) | (rang_deb <= 2)        # rendement du jour j gagné si détenu la veille au soir
    tenu = tenu.astype(float)
    change = tenu.diff().abs().fillna(0)
    nette = r * tenu - change * FRAIS
    v = (1 + nette[nette.index >= DEBUT]).cumprod()
    n_mois = len(v) / 21
    trades = [(None, 0, 4)] * int(n_mois)
    return v, trades


def stats(v: pd.Series) -> dict:
    v = v.dropna()
    if len(v) < 200:
        return {}
    r = v.pct_change().dropna()
    ans = len(r) / 252
    cagr = (v.iloc[-1] / v.iloc[0]) ** (1 / ans) - 1
    vol = r.std() * np.sqrt(252)
    dd = (v / v.cummax() - 1).min()
    return {"cagr": float(cagr), "vol": float(vol), "sharpe": float(r.mean() * 252 / vol) if vol > 1e-9 else 0.0,
            "max_dd": float(dd), "calmar": float(cagr / -dd) if dd < 0 else None}


def periode(v: pd.Series, valid: bool) -> pd.Series:
    return v[v.index >= DEBUT_VALID] if valid else v[v.index < DEBUT_VALID]


def stats_tr(tr: list) -> dict:
    if not tr:
        return {"n": 0}
    r = np.array([x[1] for x in tr])
    return {"n": len(r), "moy": float(r.mean()), "reussite": float((r > 0).mean()),
            "duree": float(np.mean([x[2] for x in tr]))}


def lancer(data: dict | None = None, marches: list[str] | None = None) -> dict:
    from recherche import telecharger
    t0 = time.time()
    marches = marches or ["paris", "us", "allemagne", "europe", "japon"]
    univers = construire_univers(marches)
    indices = {m: fd.INDICES[m] for m in {v["marche"] for v in univers.values()}}
    if data is None:
        data = telecharger(list(univers) + list(indices.values()))
    print(f"\nTOURNOI : {len(univers)} actions, marchés {sorted(indices)} ({time.time() - t0:.0f} s)\n", flush=True)
    res = {"methode": {"positions": K, "frais_ordre": FRAIS, "debut": str(DEBUT.date()), "debut_valid": str(DEBUT_VALID.date())},
           "marches": {}, "noms": NOMS}
    f = lambda s: (f"{s['cagr'] * 100:6.1f} %/an  Sharpe {s['sharpe'] or 0:5.2f}  pire baisse {s['max_dd'] * 100:6.1f} %") if s else "–"
    for m, idx in sorted(indices.items()):
        tks = [t for t, v in univers.items() if v["marche"] == m and t in data]
        if len(tks) < 25 or idx not in data:
            continue
        O, H, L, C, V, liq_ok = preparer(data, tks)
        ix = data[idx]["Close"].reindex(C.index).ffill()
        regime = ix > ix.rolling(200, min_periods=180).mean()
        ref = (1 + C.pct_change(fill_method=None).clip(-0.5, 1).mean(axis=1).fillna(0))
        ref = ref[ref.index >= DEBUT].cumprod()
        ixv = ix[ix.index >= DEBUT] / ix[ix.index >= DEBUT].iloc[0]
        bloc = {"reference": {"train": stats(periode(ref, False)), "valid": stats(periode(ref, True))},
                "indice": {"train": stats(periode(ixv, False)), "valid": stats(periode(ixv, True))}, "strategies": {}}
        print("=" * 110 + f"\n{m} ({len(tks)} actions)\n" + "=" * 110)
        print(f"  {'Référence (tout à parts égales)':<46} ENTR {f(bloc['reference']['train'])} | VALID {f(bloc['reference']['valid'])}")
        print(f"  {'Indice ' + idx:<46} ENTR {f(bloc['indice']['train'])} | VALID {f(bloc['indice']['valid'])}")
        for nom in NOMS:
            for filtre in (False, True):
                if nom == "fin_de_mois":
                    if filtre:
                        continue
                    v, tr = fin_de_mois(data[idx]["Close"])
                else:
                    v, tr = simuler(nom, O, H, L, C, V, liq_ok, regime, filtre)
                cle = nom + ("+filtre" if filtre else "")
                tr_tr = [x for x in tr if x[0] is not None and x[0] < DEBUT_VALID]
                tr_va = [x for x in tr if x[0] is not None and x[0] >= DEBUT_VALID]
                st = {"train": stats(periode(v, False)), "valid": stats(periode(v, True)),
                      "trades_train": stats_tr(tr_tr), "trades_valid": stats_tr(tr_va),
                      "trades_par_an": round(len(tr) / max(1, len(v) / 252), 1)}
                # courbe mensuelle pour l'app
                vm = v.groupby(v.index.to_period("M")).last()
                st["courbe"] = {"dates": [str(p) for p in vm.index], "valeurs": [round(float(x), 4) for x in vm]}
                bloc["strategies"][cle] = st
                lib = NOMS[nom] + (" + filtre marché" if filtre else "")
                print(f"  {lib:<46} ENTR {f(st['train'])} | VALID {f(st['valid'])} | {st['trades_par_an']:5.0f} trades/an", flush=True)
        rm = ref.groupby(ref.index.to_period("M")).last()
        bloc["courbe_reference"] = {"dates": [str(p) for p in rm.index], "valeurs": [round(float(x), 4) for x in rm]}
        res["marches"][m] = bloc
        print()

    # ---- classement général : on ne regarde QUE l'entraînement pour éliminer, puis la validation tranche
    print("=" * 110 + "\nCLASSEMENT (excès de Sharpe sur la référence, moyenne des marchés)\n" + "=" * 110)
    lignes = []
    cles = sorted({k for b in res["marches"].values() for k in b["strategies"]})
    for k in cles:
        ex_tr, ex_va, dd_va, ok, cg_tr, cg_va = [], [], [], 0, [], []
        for m, b in res["marches"].items():
            s = b["strategies"].get(k)
            if not s or not s["train"] or not s["valid"] or s["train"].get("sharpe") is None or s["valid"].get("sharpe") is None:
                continue
            ex_tr.append(s["train"]["sharpe"] - b["reference"]["train"]["sharpe"])
            ex_va.append(s["valid"]["sharpe"] - b["reference"]["valid"]["sharpe"])
            dd_va.append(s["valid"]["max_dd"] - b["reference"]["valid"]["max_dd"])
            cg_tr.append(s["train"]["cagr"] - b["reference"]["train"]["cagr"])
            cg_va.append(s["valid"]["cagr"] - b["reference"]["valid"]["cagr"])
            ok += (s["train"]["sharpe"] > b["reference"]["train"]["sharpe"]) and (s["valid"]["sharpe"] > b["reference"]["valid"]["sharpe"])
        if ex_tr:
            lignes.append({"cle": k, "ex_train": float(np.mean(ex_tr)), "ex_valid": float(np.mean(ex_va)),
                           "dd_valid": float(np.mean(dd_va)), "cagr_train": float(np.mean(cg_tr)), "cagr_valid": float(np.mean(cg_va)), "marches_gagnants": ok, "n_marches": len(ex_tr)})
    lignes.sort(key=lambda x: -(x["ex_train"] + x["ex_valid"]) / 2)
    for x in lignes:
        print(f"  {x['cle']:<28} excès Sharpe entr. {x['ex_train']:+.2f}  valid. {x['ex_valid']:+.2f}  "
              f"excès rendement entr. {x['cagr_train'] * 100:+5.1f}  valid. {x['cagr_valid'] * 100:+5.1f} pts/an  "
              f"pire baisse vs réf. {x['dd_valid'] * 100:+5.1f} pts  marchés battus (2 périodes) {x['marches_gagnants']}/{x['n_marches']}")
    res["classement"] = lignes
    res["date"] = time.strftime("%Y-%m-%d")
    print(f"\nTerminé en {(time.time() - t0) / 60:.1f} min.")
    return res


def propre(o):
    if isinstance(o, dict):
        return {str(k): propre(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [propre(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else round(float(o), 5)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def main(marches=None):
    res = lancer(marches=marches)
    try:
        ancien = json.load(open("recherche_resultats.json", encoding="utf-8"))
    except Exception:  # noqa: BLE001
        ancien = {}
    ancien["tournoi"] = propre(res)
    with open("recherche_resultats.json", "w", encoding="utf-8") as fh:
        json.dump(ancien, fh, ensure_ascii=False)


if __name__ == "__main__":
    import sys
    main(sys.argv[1:] or None)
