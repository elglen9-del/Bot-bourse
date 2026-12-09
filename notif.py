"""Notifications push sur iPhone via ntfy (app gratuite, sans compte).

1. Installe l'app « ntfy » sur l'iPhone et abonne-toi à un sujet secret
   (une suite de caractères difficile à deviner, ex. bot-bourse-k7q2x9…).
2. Donne ce même sujet au bot : variable d'environnement NTFY_TOPIC
   (secret GitHub NTFY_TOPIC si le bot tourne en ligne).

Événements notifiés (une seule fois chacun) :
  - toute nouvelle opportunité d'une stratégie validée sur son marché (dont les « fortes ») ;
  - mauvaise nouvelle grave sur une action candidate ou suivie ;
  - signal (confirmé ou en formation) sur une action de ta liste suivi.txt.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path

import requests
from urllib.parse import quote

import cache

SERVEUR = os.environ.get("NTFY_SERVEUR", "https://ntfy.sh")
MAX_PAR_PASSAGE = 6


def _fichier() -> Path:
    return cache._fichier("notifs_envoyees.json")


def envoyer(titre: str, message: str, tags: list[str] | None = None, priorite: int = 3, clic: str | None = None) -> bool:
    sujet = os.environ.get("NTFY_TOPIC")
    if not sujet:
        return False
    corps = {"topic": sujet, "title": titre, "message": message, "tags": tags or [], "priority": priorite}
    if clic:
        corps["click"] = clic
    try:
        r = requests.post(SERVEUR, data=json.dumps(corps).encode("utf-8"),
                          headers={"Content-Type": "application/json"}, timeout=10)
        return r.ok
    except Exception as e:  # noqa: BLE001
        print(f"  ! Notification non envoyée : {e}")
        return False


def _px(x, marche):
    from univers import DEVISES
    return f"{x:,.2f}".replace(",", " ").replace(".", ",") + " " + DEVISES.get(marche, "€")


def evenements(resultats: list[dict], cle_titre) -> list[dict]:
    """Liste des événements notifiables, chacun avec une clé unique anti-doublon."""
    ev = []
    from strategie import STRATEGIES
    graves_vus = set()
    for r in resultats:
        tk, nom, m = r["ticker"], r["nom"], r["marche"]
        strat = STRATEGIES[r["strategie"]].nom
        s = r.get("news_synthese") or {}
        if s.get("grave") and (r["statut"] != "aucun" or r.get("suivi")) and tk not in graves_vus:
            graves_vus.add(tk)
            ev.append({
                "cle": f"grave:{tk}:{cle_titre(s['titre_grave'])}", "ticker": r["id"], "priorite": 4, "tags": ["warning"],
                "titre": f"Mauvaise nouvelle · {nom}",
                "message": f"{s['titre_grave']}\nVerdict : {r['verdict']}",
            })
        if r.get("mensuelle"):      # portefeuilles mensuels : une notification groupée au rééquilibrage
            continue
        if r["verdict_code"] == "forte":
            ev.append({
                "cle": f"forte:{r['id']}:{r['date']}", "ticker": r["id"], "priorite": 4, "tags": ["chart_with_upwards_trend"],
                "titre": f"Opportunité forte · {nom} ({r['score']}/100) · {strat}",
                "message": f"Cours {_px(r['cours'], m)} · stop {_px(r['stop'], m)} · objectif {_px(r['objectif'], m)}",
            })
        if r["verdict_code"] == "opportunite":   # toute opportunité d'une stratégie validée sur son marché
            ev.append({
                "cle": f"opp:{r['id']}:{r['date']}", "ticker": r["id"], "priorite": 4, "tags": ["chart_with_upwards_trend"],
                "titre": f"Opportunité · {nom} ({r['score']}/100) · {strat}",
                "message": f"Cours {_px(r['cours'], m)} ({r['var_jour'] * 100:+.1f} %) · stop {_px(r['stop'], m)}",
            })
        if r.get("suivi") and r["statut"] in ("confirme", "formation") and r["verdict_code"] not in ("forte", "opportunite"):
            ev.append({
                "cle": f"suivi:{r['id']}:{r['statut']}:{r['date']}", "ticker": r["id"], "priorite": 3, "tags": ["star"],
                "titre": f"{nom} · {r['verdict']} · {strat}",
                "message": f"Action suivie · score {r['score']}/100 · cours {_px(r['cours'], m)}",
            })
    for e in ev:
        r = next((x for x in resultats if x["id"] == e["ticker"]), None)
        expl = (r or {}).get("explication")
        if expl and not e["cle"].startswith("grave:"):
            e["message"] += f"\nPourquoi : {expl}"
    return ev


def evenements_actifs(actifs: list[dict]) -> list[dict]:
    """Changement de signal d'une crypto dont la règle est validée par la recherche."""
    ev = []
    for a in actifs or []:
        s = a.get("signal") or {}
        if a.get("type") != "Crypto" or not s.get("valide") or not s.get("change_aujourdhui"):
            continue
        achat = s.get("investi")
        ev.append({"cle": f"actif:{a['ticker']}:{s.get('depuis')}:{int(bool(achat))}", "ticker": "a:" + a["ticker"],
                   "priorite": 4, "tags": ["chart_with_upwards_trend" if achat else "chart_with_downwards_trend"],
                   "titre": f"{a['nom']} · signal {'d’achat' if achat else 'de vente'} ({s['nom']})",
                   "message": f"Cours {a['cours']:,.2f} € ({a['var_jour'] * 100:+.1f} % aujourd'hui). {s['description']}.".replace(",", " ")})
    return ev


def evenements_portefeuilles(portefeuilles: dict | None, strategies: dict | None = None) -> list[dict]:
    """Une notification par stratégie à chaque rééquilibrage mensuel : achats et ventes par marché."""
    from strategie import STRATEGIES
    ev = []
    for sid, par_m in (portefeuilles or {}).items():
        lignes, date = [], None
        for m, b in sorted(par_m.items()):
            noms = {e["ticker"]: e["nom"] for e in b.get("liste", [])}
            ach = [noms.get(t, t) for t in b.get("entrees", [])]
            ven = [x["nom"] for x in b.get("sorties", [])]
            if not (ach or ven):
                continue
            date = b["date"]
            ok = ((strategies or {}).get(sid, {}).get("validation", {}).get(m, {}) or {}).get("validee")
            lignes.append(f"{m}{'' if ok else ' (non validée)'} : " + (f"acheter {', '.join(ach[:6])}" if ach else "")
                          + (" ; " if ach and ven else "") + (f"vendre {', '.join(ven[:6])}" if ven else ""))
        if lignes:
            ev.append({"cle": f"reb:{sid}:{date}", "ticker": "", "priorite": 4, "tags": ["calendar"],
                       "titre": f"Rééquilibrage du mois · {STRATEGIES[sid].nom}", "message": "\n".join(lignes)})
    return ev


def _marche(t: str, radar: dict | None) -> str | None:
    for k in ("hausses", "baisses", "hausses_j", "baisses_j", "hausses_2s"):
        for r in (radar or {}).get(k, []):
            if r.get("ticker") == t:
                return r.get("marche")
    return _MARCHES.get(t)


_MARCHES: dict = {}


def evenements_resume(ecran: dict | None, radar: dict | None, maintenant: datetime | None = None) -> list[dict]:
    """Deux points par jour de semaine : le résumé du matin (8 h) et l'ouverture de Wall Street (15 h 45)."""
    from zoneinfo import ZoneInfo
    if not ecran:
        return []
    t = (maintenant or datetime.now(ZoneInfo("Europe/Paris"))).astimezone(ZoneInfo("Europe/Paris"))
    if t.weekday() > 4:
        return []
    h, jour = t.hour + t.minute / 60, t.date().isoformat()
    C = {c: i for i, c in enumerate(ecran["cols"])}
    L = [r for r in ecran["lignes"] if r[C["liq"]]]
    pc = lambda x: format(x * 100, "+.0f").replace("-", "−") + " %"
    ev = []
    if 8 <= h < 12:
        top = sorted([r for r in L if r[C["p5"]] is not None], key=lambda r: -r[C["p5"]])[:5]
        noms = {r["ticker"]: r["nom"] for k in ("hausses", "hausses_2s") for r in (radar or {}).get(k, [])}
        nh = sum(r[C["nh"]] for r in L)
        resp = ecran.get("respiration", {})
        meteo = {m: (v.get("meteo") or {}).get("statut") for m, v in resp.items()}
        nm = {"favorable": "favorable", "prudence": "prudence", "defavorable": "défavorable"}
        setups = sorted([r for r in L if r[C["set"]] in ("cassure", "repli") and meteo.get(_marche(r[0], radar)) != "defavorable"],
                        key=lambda r: -(r[C["rs"]] or 0))[:5] if "set" in C else []
        lignes = []
        if meteo:
            lignes.append("Météo : " + ", ".join(f"{m} {nm.get(v, v)}" for m, v in meteo.items() if v))
        if setups:
            lignes.append("Setups swing : " + ", ".join(f"{noms.get(r[0], r[0])} ({r[C['set']]}, force {r[C['rs']]})" for r in setups))
        if top:
            lignes.append("Plus fortes hausses 1 semaine : " + ", ".join(f"{noms.get(r[0], r[0])} {pc(r[C['p5']])}" for r in top[:4]))
        lignes.append(f"{nh} action(s) à un nouveau plus haut d'un an.")
        ev.append({"cle": f"resume-{jour}", "ticker": "", "priorite": 3, "tags": ["coffee"],
                   "titre": "Ton point swing du matin", "message": "\n".join(lignes)})
    if h >= 15.75:
        us = [r for r in (radar or {}).get("hausses_j", []) + (radar or {}).get("baisses_j", [])
              if r.get("marche") == "US" and abs(r.get("var_jour") or 0) >= 0.05]
        us.sort(key=lambda r: -abs(r["var_jour"]))
        if us:
            ev.append({"cle": f"ouverture-us-{jour}", "ticker": "", "priorite": 3, "tags": ["bell"],
                       "titre": f"Wall Street : {len(us)} action(s) bougent de plus de 5 %",
                       "message": ", ".join(f"{r['nom']} {pc(r['var_jour'])}" for r in us[:6])})
    return ev


def evenements_lundi(lundi: dict | None) -> list[dict]:
    """Deux rappels le lundi : la liste à 7 h 30 (avant Trade Republic / l'Europe),
    puis le pré-marché US vers 14 h 30 (avant Wall Street)."""
    if not lundi or lundi.get("mode") != "avant":
        return []
    t = datetime.fromisoformat(lundi["genere"])
    if t.weekday() != 0:
        return []
    h = t.hour + t.minute / 60
    tout = lundi["hausses"] + lundi["baisses"]
    if not tout:
        return []
    fmt = lambda e: f"{e['nom']}{' ' + format(e['premarche'] * 100, '+.1f').replace('.', ',') + ' % pré-marché' if e.get('premarche') is not None else ''}"
    jour = t.date().isoformat()
    ev = []
    if h >= 7 and lundi["hausses"]:
        ev.append({"cle": f"lundi-matin-{jour}", "ticker": "lundi", "priorite": 4, "tags": ["sunrise"],
                   "titre": f"Liste du lundi : {len(lundi['hausses'])} hausse(s), {len(lundi['baisses'])} baisse(s) attendues",
                   "message": "À surveiller à l'ouverture : " + ", ".join(fmt(e) for e in lundi["hausses"][:4])
                              + (f". À éviter : {', '.join(e['nom'] for e in lundi['baisses'][:2])}" if lundi["baisses"] else "")
                              + ". Trade Republic ouvre à 7 h 30, Paris à 9 h."})
    us = [e for e in tout if e.get("premarche") is not None and abs(e["premarche"]) >= 0.05]
    if h >= 14 and us:
        ev.append({"cle": f"lundi-premarche-{jour}", "ticker": "lundi", "priorite": 4, "tags": ["chart_with_upwards_trend"],
                   "titre": f"Wall Street ouvre à 15 h 30 : {len(us)} action(s) bougent fort en pré-marché",
                   "message": ", ".join(fmt(e) for e in us[:5]) + ". À surveiller à l'ouverture, pas un signal d'achat en soi."})
    return ev


def evenements_veille(veille: list[dict] | None) -> list[dict]:
    """Une notification par nouvel article sur une action de ta liste (favoris, positions)."""
    out = []
    for a in (veille or [])[:12]:
        fort = a.get("grave") or abs(a.get("score") or 0) >= 0.5
        sens = "rotating_light" if a.get("grave") else "chart_with_upwards_trend" if (a.get("score") or 0) > 0.3 \
            else "chart_with_downwards_trend" if (a.get("score") or 0) < -0.3 else "newspaper"
        out.append({"cle": f"fav:{a['ticker']}:{a['cle']}", "ticker": a["ticker"], "priorite": 4 if fort else 3,
                    "titre": f"{a.get('nom') or a['ticker']} : nouvel article",
                    "message": f"{a['titre']} · {a.get('source') or ''}".strip(" ·"), "tags": [sens]})
    return out


def notifier(resultats: list[dict], cle_titre, url_app: str | None = None, actifs: list[dict] | None = None,
             lundi: dict | None = None, portefeuilles: dict | None = None, strategies: dict | None = None,
             ecran: dict | None = None, radar: dict | None = None, veille: list[dict] | None = None) -> int:
    """Envoie les événements jamais notifiés. Renvoie le nombre de notifications envoyées."""
    if not os.environ.get("NTFY_TOPIC"):
        return 0
    f = _fichier()
    try:
        deja = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        deja = {}
    maintenant = time.time()
    deja = {k: t for k, t in deja.items() if maintenant - t < 5 * 86400}
    nouveaux = [e for e in evenements(resultats, cle_titre) + evenements_actifs(actifs) + evenements_lundi(lundi) + evenements_portefeuilles(portefeuilles, strategies) + evenements_resume(ecran, radar) + evenements_veille(veille) if e["cle"] not in deja]
    nouveaux.sort(key=lambda e: -e["priorite"])
    envoyes = 0
    for e in nouveaux[:MAX_PAR_PASSAGE]:
        clic = (f"{url_app}#{quote(e['ticker'])}" if e["ticker"] else url_app) if url_app else None
        if envoyer(e["titre"], e["message"], e["tags"], e["priorite"], clic):
            envoyes += 1
            deja[e["cle"]] = maintenant
    reste = len(nouveaux) - MAX_PAR_PASSAGE
    if reste > 0:
        envoyer("Bot Bourse", f"…et {reste} autre(s) événement(s) : ouvre l'app pour tout voir.", ["bell"], 2, url_app)
        for e in nouveaux[MAX_PAR_PASSAGE:]:
            deja[e["cle"]] = maintenant
    f.write_text(json.dumps(deja), encoding="utf-8")
    return envoyes
