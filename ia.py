"""Analyse des articles par une IA (Claude), optionnelle.

Activée si la variable d'environnement ANTHROPIC_API_KEY existe (secret GitHub du même nom).
Pour chaque action importante (opportunités, actions à surveiller ou à éviter, actions
suivies), l'IA lit les titres récents et renvoie : tonalité, mauvaise nouvelle grave ou non,
résumé en français, catalyseurs, risques et explication probable du mouvement.

Coût maîtrisé : une analyse n'est refaite que si de nouveaux articles sont apparus, avec
au plus MAX_PAR_PASSAGE actions par passage. Sans clé, le bot garde l'analyse par mots-clés.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

import requests

import cache

MODELE = os.environ.get("IA_MODELE", "claude-haiku-5-5")
MAX_PAR_PASSAGE = 25
URL = "https://api.anthropic.com/v1/messages"

CONSIGNE = """Tu es analyste actions. Voici les titres de presse récents (7 derniers jours) sur l'action {nom} ({ticker}, marché {marche}). Contexte technique : {contexte}.

{titres}

Réponds UNIQUEMENT avec un objet JSON valide, en français, de la forme :
{{"sentiment": nombre entre -1 (très négatif) et 1 (très positif) pour l'action,
 "grave": true si une nouvelle remet en cause la valeur de l'entreprise (avertissement sur résultats, prévisions abaissées, enquête, fraude, perte d'un client majeur, dilution forte…), sinon false,
 "resume": "2 phrases maximum sur ce qui se passe pour l'entreprise",
 "explication": "1 phrase : pourquoi le cours bouge, selon ces articles, ou \\"aucune explication claire dans la presse\\"",
 "catalyseurs": ["jusqu'à 3 éléments positifs concrets"],
 "risques": ["jusqu'à 3 risques concrets"]}}
N'invente rien qui ne soit pas dans les titres."""


def actif() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _empreinte(articles: list[dict]) -> str:
    return hashlib.sha1("|".join(sorted(a["titre"] for a in articles)).encode()).hexdigest()[:16]


def _appel(prompt: str) -> dict | None:
    r = requests.post(URL, timeout=60, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
        "content-type": "application/json"},
        json={"model": MODELE, "max_tokens": 700, "messages": [{"role": "user", "content": prompt}]})
    if not r.ok:
        raise RuntimeError(f"API {r.status_code} : {r.text[:150]}")
    texte = "".join(b.get("text", "") for b in r.json().get("content", []))
    m = re.search(r"\{.*\}", texte, re.S)
    return json.loads(m.group(0)) if m else None


def analyser(fiches: list[dict], articles_par_ticker: dict[str, list[dict]], maxi: int | None = None) -> dict[str, dict]:
    """Renvoie {ticker: analyse} (analyses en cache comprises)."""
    if not actif():
        return {}
    f = cache._fichier("ia.json")
    try:
        memo = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        memo = {}
    prioritaires, vus = [], set()
    ordre = {"confirme": 0, "radar": 1, "formation": 2, "aucun": 3}
    for fi in sorted(fiches, key=lambda x: (ordre.get(x["statut"], 9), not x.get("suivi"))):
        if fi["ticker"] in vus or not articles_par_ticker.get(fi["ticker"]):
            continue
        if fi["statut"] != "aucun" or fi.get("suivi"):
            prioritaires.append(fi)
            vus.add(fi["ticker"])
    out, appels = {}, 0
    for fi in prioritaires:
        tk = fi["ticker"]
        arts = [a for a in articles_par_ticker[tk] if (a.get("age_jours") or 0) <= 7][:15]
        if not arts:
            continue
        emp = _empreinte(arts)
        if memo.get(tk, {}).get("empreinte") == emp:
            out[tk] = memo[tk]["analyse"]
            continue
        if appels >= (maxi or MAX_PAR_PASSAGE):
            if tk in memo:
                out[tk] = memo[tk]["analyse"]
            continue
        titres = "\n".join(f"- [{a['source']}, {(a['date'] or '')[:10]}] {a['titre']}" for a in arts)
        if fi["statut"] == "radar":
            contexte = (f"le cours a varié de {fi.get('var_5j', 0) * 100:+.1f} % en 5 séances "
                        f"({fi['var_jour'] * 100:+.1f} % aujourd'hui) : explique surtout pourquoi")
        else:
            contexte = (f"cours {fi['var_jour'] * 100:+.1f} % aujourd'hui, RSI 14 = {fi.get('rsi14') or 0:.0f}, "
                        f"signal technique : {fi.get('strategie', '')} ({fi['statut']})")
        try:
            res = _appel(CONSIGNE.format(nom=fi["nom"], ticker=tk, marche=fi["marche"], contexte=contexte, titres=titres))
            appels += 1
            if res:
                res["sentiment"] = max(-1.0, min(1.0, float(res.get("sentiment", 0))))
                res["grave"] = bool(res.get("grave"))
                res["date"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                memo[tk] = {"empreinte": emp, "analyse": res}
                out[tk] = res
        except Exception as e:  # noqa: BLE001
            print(f"  ! Analyse IA {tk} : {e}")
            if "401" in str(e) or "403" in str(e):
                break  # clé invalide : inutile d'insister
    f.write_text(json.dumps(memo, ensure_ascii=False), encoding="utf-8")
    if appels:
        print(f"  {appels} analyse(s) IA réalisée(s), {len(out)} disponible(s)")
    return out
