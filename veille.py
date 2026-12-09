"""Veille de ta liste : les nouvelles actualités des actions que tu suis (favoris et positions de l'app).

Les favoris vivent sur ton téléphone. L'app les envoie sur le canal ntfy « <ton sujet>-favoris »
(jamais écrit dans le dépôt public) ; le bot y lit la dernière liste à chaque passage, la garde en cache,
cherche les articles de chaque action et te notifie ceux qu'il n'a pas encore vus.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import news as nw

CACHE_LISTE = Path("cache") / "favoris.json"
CACHE_VUS = Path("cache") / "veille_vus.json"
MAXI_ACTIONS = 40


def _lire(p: Path, defaut):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return defaut


def liste(sujet: str | None, suivi: list[str]) -> list[str]:
    """Dernière liste envoyée par l'app (canal ntfy) + liste de suivi du dépôt."""
    cache = _lire(CACHE_LISTE, {})
    if sujet:
        try:
            r = requests.get(f"https://ntfy.sh/{sujet}-favoris/json", params={"poll": "1", "since": "all"}, timeout=15)
            derniers = [json.loads(l) for l in r.text.splitlines() if l.strip()]
            msgs = [m for m in derniers if m.get("event") == "message" and m.get("message")]
            if msgs:
                m = max(msgs, key=lambda x: x.get("time", 0))
                d = json.loads(m["message"])
                if m.get("time", 0) >= cache.get("time", 0):
                    cache = {"t": [str(x) for x in d.get("t", [])][:80], "time": m["time"]}
                    CACHE_LISTE.parent.mkdir(exist_ok=True)
                    CACHE_LISTE.write_text(json.dumps(cache), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            print(f"  ! liste de l'app (ntfy) : {e}")
    tks = list(dict.fromkeys(cache.get("t", []) + list(suivi)))
    return tks[:MAXI_ACTIONS]


def collecter(tickers: list[str], noms: dict, demo: bool = False) -> tuple[dict, list[dict]]:
    """Renvoie (articles récents par action, nouveaux articles jamais vus)."""
    if not tickers:
        return {}, []
    vus = _lire(CACHE_VUS, {})
    def un(t):
        nom, marche = noms.get(t, (t, "US"))
        if demo:
            return t, []
        try:
            return t, nw.news_action(t, nom, marche)
        except Exception:  # noqa: BLE001
            return t, []
    with ThreadPoolExecutor(6) as ex:
        res = dict(ex.map(un, tickers))
    limite = datetime.now(timezone.utc) - timedelta(hours=36)
    par, nouveaux = {}, []
    for t, arts in res.items():
        arts = [a for a in arts if a.get("titre")][:12]
        par[t] = arts[:6]
        cles = [nw._cle(a["titre"]) for a in arts]
        premiere = t not in vus
        deja = set(vus.get(t, []))
        for a, k in zip(arts, cles):
            if premiere or k in deja:
                continue
            try:
                d = datetime.fromisoformat(a["date"]) if a.get("date") else None
            except ValueError:
                d = None
            if d and d >= limite:
                nouveaux.append({**a, "ticker": t, "nom": noms.get(t, (t,))[0], "cle": k})
        vus[t] = list(dict.fromkeys(cles + vus.get(t, [])))[:60]
    CACHE_VUS.parent.mkdir(exist_ok=True)
    CACHE_VUS.write_text(json.dumps(vus), encoding="utf-8")
    print(f"  Veille de ta liste : {len(tickers)} actions, {len(nouveaux)} nouvel(s) article(s)")
    return par, nouveaux
