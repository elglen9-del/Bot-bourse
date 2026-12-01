"""Portefeuilles mensuels des 3 stratégies retenues (tournoi de décembre 2026).

Pour chaque marché et chaque stratégie :
  - la liste du mois : classement à la dernière fin de mois terminée (c'est le portefeuille à détenir) ;
  - les entrées et sorties par rapport au mois précédent ;
  - l'aperçu : le classement si le mois se terminait aujourd'hui (ce qui pourrait changer au prochain
    rééquilibrage).
Les règles sont exactement celles du tournoi (tournoi.cibles_mensuelles).
"""
from __future__ import annotations

import pandas as pd

import tournoi as T
from strategie import STRATEGIES, TOURNOI, fiche_portefeuille


def _frames(donnees: dict, tks: list[str]):
    data = {t: donnees[t] for t in tks if t in donnees and len(donnees[t]) > 260}
    if len(data) < 15:
        return None
    f = lambda k: pd.DataFrame({t: d[k] for t, d in data.items()}).sort_index().ffill(limit=3)
    C, V = f("Close"), f("Volume")
    liq = (C * V).rolling(20, min_periods=15).mean()
    liq_ok = liq.rank(axis=1, pct=True) >= 0.2
    return C, V, liq_ok


def _fin_suivante(d: pd.Timestamp) -> str:
    fin = (d + pd.offsets.BMonthEnd(1))
    return str(fin.date())


def calculer(donnees: dict, univers: dict, indices: dict, validation: dict | None) -> tuple[dict, list[dict]]:
    """Renvoie (portefeuilles pour l'app, fiches des actions sélectionnées)."""
    out, fiches = {sid: {} for sid in STRATEGIES}, []
    tournoi = (validation or {}).get("tournoi", {}).get("marches", {})
    marches = sorted({v["marche"] for v in univers.values()})
    for m in marches:
        idx = indices.get(m)
        tks = [t for t, v in univers.items() if v["marche"] == m]
        fr = _frames(donnees, tks)
        if fr is None:
            continue
        C, V, liq_ok = fr
        derniere = C.index[-1]
        fins = pd.Series(C.index, index=C.index).groupby(C.index.to_period("M")).max()
        completes = [pd.Timestamp(x) for p, x in fins.items() if p < derniere.to_period("M")]
        if len(completes) < 2:
            continue
        reb, prec = completes[-1], completes[-2]
        regime = None
        if idx and idx in donnees:
            ix = donnees[idx]["Close"].dropna()
            regime = ix > ix.rolling(200).mean()
        for sid, st in STRATEGIES.items():
            nom_t = TOURNOI[sid].split("+")[0]
            cibles = T.cibles_mensuelles(nom_t, C, V, liq_ok)   # inclut le dernier jour connu (mois en cours)
            apercu = cibles.get(derniere, [])
            investi = lambda d: (not st.filtre) or regime is None or bool(regime.asof(d))
            liste = cibles.get(reb, []) if investi(reb) else []
            avant = cibles.get(prec, []) if investi(prec) else []
            apercu = apercu if investi(derniere) else []
            stats_t = (tournoi.get(m, {}).get("strategies", {}) or {}).get(TOURNOI[sid], {})
            tv = stats_t.get("trades_valid") or {}
            hist = {"n": tv.get("n", 0), "taux_reussite": tv.get("reussite"), "rendement_moyen": tv.get("moy"),
                    "duree_moy": tv.get("duree"), "source": "tournoi 2019-2026 (tout le marché)"} if tv else None
            el = []
            for rang, tk in enumerate(liste, 1):
                d = donnees[tk]["Close"].dropna()
                perf = lambda n: float(d.iloc[-1] / d.iloc[-1 - n] - 1) if len(d) > n else None
                el.append({"ticker": tk, "nom": univers[tk]["nom"], "rang": rang, "nouvelle": tk not in avant,
                           "cours": round(float(d.iloc[-1]), 4), "perf_1m": perf(21), "perf_12m": perf(252),
                           "depuis_reb": float(d.iloc[-1] / d.asof(reb) - 1) if d.asof(reb) == d.asof(reb) else None,
                           "reste_apercu": tk in apercu})
            bloc = {
                "date": str(reb.date()), "prochain": _fin_suivante(derniere), "investi": investi(reb),
                "regime_ok": None if regime is None else bool(regime.iloc[-1]),
                "liste": el, "entrees": [t for t in liste if t not in avant],
                "sorties": [{"ticker": t, "nom": univers.get(t, {}).get("nom", t)} for t in avant if t not in liste],
                "apercu_entrees": [{"ticker": t, "nom": univers[t]["nom"]} for t in apercu if t not in liste],
                "apercu_sorties": [t for t in liste if t not in apercu],
                "stats": {k: stats_t.get(k) for k in ("train", "valid", "trades_par_an")} if stats_t else None,
                "reference": (tournoi.get(m) or {}).get("reference"), "indice": (tournoi.get(m) or {}).get("indice"),
            }
            out[sid][m] = bloc
            # fiches : la liste du mois (confirmé) et les entrées probables au prochain rééquilibrage (formation)
            def pq(tk, rang, entrant=False):
                d = donnees[tk]["Close"].dropna()
                p12 = d.iloc[-22] / d.iloc[-253] - 1 if len(d) > 253 else None
                p1 = d.iloc[-1] / d.iloc[-22] - 1 if len(d) > 22 else None
                haut = d.iloc[-252:].max()
                lignes = {
                    "momentum": [f"Hausse de {p12 * 100:+.0f} % sur 12 mois (hors dernier mois)" if p12 is not None else "",
                                 f"N°{rang} des {len(tks)} actions suivies sur ce marché"],
                    "plus_haut": [f"À {(d.iloc[-1] / haut - 1) * 100:.1f} % de son plus haut d'un an",
                                  "Marché en tendance haussière (indice au-dessus de sa moyenne 200 jours)",
                                  f"N°{rang} de la sélection"],
                    "momentum_court": [f"{p1 * 100:+.1f} % sur le dernier mois" if p1 is not None else "",
                                       "Volume du mois parmi les 20 % les plus élevés par rapport à sa moyenne",
                                       f"N°{rang} de la sélection"],
                }[sid]
                if entrant:
                    lignes.append(f"Entrerait dans la liste au rééquilibrage du {_fin_suivante(derniere)[8:10]}/{_fin_suivante(derniere)[5:7]} "
                                  "si le classement ne change pas")
                elif tk in bloc["entrees"]:
                    lignes.append(f"Nouvelle entrée au rééquilibrage du {str(reb.date())[8:10]}/{str(reb.date())[5:7]}")
                else:
                    lignes.append("Déjà dans la sélection le mois précédent : à conserver")
                return [x for x in lignes if x]
            for rang, tk in enumerate(liste, 1):
                f = fiche_portefeuille(tk, donnees[tk], st, "confirme", rang, pq(tk, rang), hist)
                if f:
                    f["date"] = str(reb.date())     # une entrée par mois dans le journal
                    f["nouvelle"] = tk in bloc["entrees"]
                    f.update(univers[tk])
                    fiches.append(f)
            for e in bloc["apercu_entrees"]:
                tk = e["ticker"]
                rang = apercu.index(tk) + 1
                f = fiche_portefeuille(tk, donnees[tk], st, "formation", rang, pq(tk, rang, True), hist)
                if f:
                    f.update(univers[tk])
                    fiches.append(f)
    return out, fiches
