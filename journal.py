"""Suivi réel des signaux (« forward test »).

Chaque signal confirmé est enregistré le jour où il apparaît, puis suivi séance après
séance avec exactement les règles du backtest : achat à l'ouverture suivante, sortie au
stop, à l'objectif ou à la durée maximale de la stratégie, frais déduits.
Contrairement au backtest, ces résultats ne peuvent pas être « optimisés après coup » :
c'est la mesure la plus honnête de ce que vaut chaque stratégie.

Le journal est gardé dans cache/journal.json et publié avec l'app (journal.json) ; si le
cache a disparu (nouvelle machine, cache GitHub expiré), il est rechargé depuis l'app en ligne.
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd
import requests

import cache
from strategie import FRAIS_ALLER_RETOUR, STRATEGIES, stats_trades

MAX_ENTREES = 400


def charger(url_app: str | None = None) -> list[dict]:
    f = cache._fichier("journal.json")
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    if url_app:
        try:
            r = requests.get(url_app.rstrip("/") + "/journal.json", timeout=15)
            if r.ok:
                print("    journal rechargé depuis l'app en ligne")
                return r.json().get("entrees", [])
        except Exception:  # noqa: BLE001
            pass
    return []


def enregistrer(journal: list[dict], fiches: list[dict]) -> int:
    """Ajoute les signaux confirmés pas encore suivis. Renvoie le nombre d'ajouts."""
    ouverts = {e["id"] for e in journal if e["statut"] in ("en_attente", "en_cours")}
    deja = {(e["id"], e["date_signal"]) for e in journal}
    n = 0
    for f in fiches:
        if f["statut"] != "confirme" or f["id"] in ouverts or (f["id"], f["date"]) in deja:
            continue
        journal.append({
            "id": f["id"], "ticker": f["ticker"], "nom": f["nom"], "marche": f["marche"],
            "strategie": f["strategie"], "date_signal": f["date"], "cours_signal": f["cours"],
            # portefeuilles mensuels : comme dans le tournoi, ni stop ni objectif, revente au rééquilibrage
            "stop_signal": 0 if f.get("mensuelle") else f["stop"], "objectif_signal": f["objectif"],
            "duree_max": f["duree_max"],
            "sortie_mm5": f.get("sortie_mm5", False), "sortie_sous_mm10": f.get("sortie_sous_mm10", False),
            "score": f.get("score"), "verdict": f.get("verdict_code"), "statut": "en_attente",
        })
        n += 1
    del journal[:-MAX_ENTREES]
    return n


def mettre_a_jour(journal: list[dict], donnees: dict[str, pd.DataFrame]) -> None:
    for e in journal:
        if e["statut"] not in ("en_attente", "en_cours"):
            continue
        df = donnees.get(e["ticker"])
        if df is None or not len(df):
            continue
        apres = df[df.index > pd.Timestamp(e["date_signal"])].dropna(subset=["Open", "High", "Low", "Close"])
        if not len(apres):
            continue
        entree = float(apres["Open"].iloc[0])
        decal = entree - e["cours_signal"]
        stop = e["stop_signal"] + decal if e["stop_signal"] else -np.inf
        objectif = e["objectif_signal"] + decal if e.get("objectif_signal") is not None else np.inf
        e.update({"entree": round(entree, 4), "stop": round(stop, 4) if np.isfinite(stop) else None,
                  "objectif": round(objectif, 4) if np.isfinite(objectif) else None,
                  "date_entree": str(apres.index[0].date())})
        sma5 = df["Close"].rolling(5).mean()
        sma10 = df["Close"].rolling(10).mean()
        for j, (idx, b) in enumerate(apres.iloc[: e["duree_max"]].iterrows()):
            sortie = None
            if b["Low"] <= stop:
                statut, sortie = "stop", min(stop, b["Open"])
            elif e.get("sortie_mm5"):
                if b["Close"] > sma5.get(idx, np.inf):
                    statut, sortie = "objectif", b["Close"]
            elif e.get("sortie_sous_mm10"):
                if j > 0 and b["Close"] < sma10.get(idx, -np.inf):
                    statut, sortie = ("objectif" if b["Close"] > entree else "temps"), b["Close"]
            elif b["High"] >= objectif:
                statut, sortie = "objectif", max(objectif, b["Open"])
            if sortie is not None:
                e.update({"statut": statut, "sortie": round(float(sortie), 4), "date_sortie": str(idx.date()),
                          "rendement": float(sortie / entree - 1 - FRAIS_ALLER_RETOUR), "duree": j + 1})
                break
        else:
            dernier = apres.iloc[min(len(apres), e["duree_max"]) - 1]
            if len(apres) >= e["duree_max"]:
                e.update({"statut": "temps", "sortie": round(float(dernier["Close"]), 4),
                          "date_sortie": str(apres.index[e["duree_max"] - 1].date()),
                          "rendement": float(dernier["Close"] / entree - 1 - FRAIS_ALLER_RETOUR),
                          "duree": e["duree_max"]})
            else:
                e.update({"statut": "en_cours", "rendement": float(dernier["Close"] / entree - 1),
                          "duree": len(apres)})


def sauvegarder(journal: list[dict]) -> None:
    cache._fichier("journal.json").write_text(json.dumps(journal, ensure_ascii=False), encoding="utf-8")


def resume(journal: list[dict]) -> dict:
    """Statistiques réelles par stratégie (trades clôturés) + positions en cours."""
    out = {}
    for sid in STRATEGIES:
        es = [e for e in journal if e["strategie"] == sid]
        clos = [{"rendement": e["rendement"], "duree": e["duree"], "resultat": e["statut"]}
                for e in es if e["statut"] in ("stop", "objectif", "temps")]
        st = stats_trades(clos)
        st["en_cours"] = sum(e["statut"] in ("en_attente", "en_cours") for e in es)
        st["depuis"] = min((e["date_signal"] for e in es), default=None)
        out[sid] = st
    return out
