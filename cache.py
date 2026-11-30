"""Caches locaux (dossier cache/) : cours, fondamentaux, news déjà vues.

- Cours : 3 ans téléchargés une seule fois, puis seulement le dernier mois à chaque
  scan (les corrections de Yahoo sur les jours récents sont ainsi reprises).
- Fondamentaux : gardés 12 h (ils ne bougent pas en cours de séance).
- News vues : permet de marquer « Nouveau » les articles apparus depuis le passage précédent.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

DOSSIER = Path(__file__).resolve().parent / "cache"
DUREE_FONDAMENTAUX = 12 * 3600


def _fichier(nom: str) -> Path:
    DOSSIER.mkdir(exist_ok=True)
    return DOSSIER / nom


def _sur(nom: str) -> str:
    return nom.replace("^", "IDX_").replace("/", "_")


# ----------------------------------------------------------------------------- cours
def charger_cours(tickers: list[str], telecharger) -> dict[str, pd.DataFrame]:
    """`telecharger(liste, periode)` → {ticker: DataFrame}. Mise à jour incrémentale."""
    d = _fichier("cours")
    d.mkdir(exist_ok=True)
    existants, nouveaux = {}, []
    limite = pd.Timestamp.today().normalize() - pd.Timedelta(days=20)
    for tk in tickers:
        f = d / f"{_sur(tk)}.pkl"
        if f.exists():
            try:
                df = pd.read_pickle(f)
                if len(df) > 200 and df.index[-1] >= limite:
                    existants[tk] = df
                    continue
            except Exception:  # noqa: BLE001
                pass
        nouveaux.append(tk)
    print(f"    {len(existants)} actions en cache (seul le dernier mois est rechargé), {len(nouveaux)} à télécharger sur 3 ans")
    frais = telecharger(list(existants), "1mo") if existants else {}
    complets = telecharger(nouveaux, "3y") if nouveaux else {}
    out = {}
    for tk, df in existants.items():
        if tk in frais and len(frais[tk]):
            df = pd.concat([df[df.index < frais[tk].index[0]], frais[tk]])
        out[tk] = df
    out.update(complets)
    for tk, df in out.items():
        df.index = pd.to_datetime(df.index).tz_localize(None) if getattr(df.index, "tz", None) else df.index
        df.iloc[-800:].to_pickle(d / f"{_sur(tk)}.pkl")
    return out


# ----------------------------------------------------------------------------- fondamentaux
def fondamentaux(ticker: str, recuperer) -> dict | None:
    f = _fichier("fondamentaux.json")
    try:
        tout = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        tout = {}
    e = tout.get(ticker)
    if e and time.time() - e["t"] < DUREE_FONDAMENTAUX and "sante" in e["v"]:
        return e["v"]
    v = recuperer(ticker)
    return v


def enregistrer_fondamentaux(valeurs: dict[str, dict | None]):
    f = _fichier("fondamentaux.json")
    try:
        tout = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        tout = {}
    t = time.time()
    for tk, v in valeurs.items():
        if v and not (tout.get(tk) and t - tout[tk]["t"] < DUREE_FONDAMENTAUX and "sante" in tout[tk]["v"]):
            tout[tk] = {"t": t, "v": v}
    f.write_text(json.dumps(tout, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------------- news vues
def marquer_nouveautes(groupes: list[list[dict]], cle) -> int:
    """Ajoute a["nouveau"]=True aux articles jamais vus. Renvoie le nombre de nouveautés."""
    f = _fichier("news_vues.json")
    try:
        vues = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        vues = {}
    premier_passage = not vues
    maintenant = datetime.now(timezone.utc)
    ce_passage = set()
    for arts in groupes:
        for a in arts:
            k = cle(a["titre"])
            if k not in vues:
                vues[k] = maintenant.isoformat()
                ce_passage.add(k)
            a["nouveau"] = (k in ce_passage) and not premier_passage
    n = 0 if premier_passage else len(ce_passage)
    seuil = (maintenant - timedelta(days=10)).isoformat()
    vues = {k: v for k, v in vues.items() if v >= seuil}
    f.write_text(json.dumps(vues), encoding="utf-8")
    return n
