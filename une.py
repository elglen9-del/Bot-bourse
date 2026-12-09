"""Fil « À la une » : les actualités financières importantes du moment, classées par thème et par importance.

Importance = thème (banques centrales, inflation… pèsent plus) + mots forts (record, krach, milliards…)
+ nombre de sources différentes qui reprennent la même histoire + fraîcheur.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import news as nw

REQUETES = [
    ("marchés financiers bourse", "fr"), ("Fed BCE taux d'intérêt", "fr"), ("inflation croissance économie", "fr"),
    ("résultats entreprise bourse", "fr"), ("OPA rachat acquisition milliards", "fr"),
    ("pétrole or matières premières", "fr"), ("bitcoin crypto", "fr"),
    ("stock market today", "en"), ("Federal Reserve interest rates", "en"), ("earnings results shares", "en"),
    ("merger acquisition deal billion", "en"), ("oil prices OPEC", "en"), ("tariffs trade stocks", "en"),
]

THEMES = {  # thème : (motif, poids)
    "Banques centrales": (r"\b(fed|federal reserve|bce|ecb|banque centrale|central bank|powell|lagarde|taux directeurs?|rate (cut|hike)s?|baisse des taux|hausse des taux)\b", 3.0),
    "Économie": (r"\b(inflation|cpi|pib|gdp|chomage|unemployment|emploi|jobs report|payrolls|recession|croissance economique|consommation|pmi)\b", 2.5),
    "Géopolitique": (r"\b(droits de douane|tarifs? douaniers?|tariffs?|sanctions?|guerre|war|election|trump|chine|china|ukraine|moyen-orient|middle east)\b", 2.0),
    "Entreprises": (r"\b(resultats|earnings|chiffre d'affaires|revenue|benefice|profit|opa|rachat|acquisition|fusion|merger|takeover|ipo|introduction en bourse|guidance|previsions|licenciements|layoffs)\b", 1.5),
    "Matières premières": (r"\b(petrole|oil|brent|opep|opec|or\b|gold|gaz|gas|cuivre|copper|ble\b|wheat)\b", 1.5),
    "Crypto": (r"\b(bitcoin|crypto|ethereum|btc|stablecoin|blockchain)\b", 1.2),
    "Marchés": (r"\b(cac 40|wall street|nasdaq|s&p 500|dow jones|dax|nikkei|stoxx|bourse|stocks?|actions|indices?|marches?)\b", 1.0),
}
_RX = {k: re.compile(m, re.I) for k, (m, _) in THEMES.items()}
_FORT = re.compile(r"\b(record|historique|krach|crash|effondre|plonge|chute|flambe|s'envole|bondit|soars?|plunges?|tumbles?|"
                   r"surges?|milliards?|billions?|urgence|emergency|surprise|inattendu|unexpected|faillite|bankruptcy)\b", re.I)


def _mots(titre: str) -> set[str]:
    return {m for m in re.findall(r"[a-z0-9]{4,}", nw._sans_accents(titre))}


def construire(flux: dict | None, demo: bool = False) -> list[dict]:
    arts = []
    if not demo:
        for req, langue in REQUETES:
            arts += nw.google_news(req, langue, jours=1, maxi=20)
    for liste in (flux or {}).values():
        arts += liste
    if demo and not arts:
        arts = _demo()
    maintenant = datetime.now(timezone.utc)
    vus, uniques = set(), []
    for a in arts:
        k = nw._cle(a["titre"])
        if k in vus or not a.get("titre"):
            continue
        vus.add(k)
        uniques.append(a)
    # regroupement des articles qui racontent la même histoire (mots communs)
    groupes: list[dict] = []
    for a in uniques:
        m = _mots(a["titre"])
        for g in groupes:
            inter = len(m & g["mots"])
            if inter >= 3 and inter / max(1, min(len(m), len(g["mots"]))) >= 0.5:
                g["articles"].append(a)
                g["mots"] |= m
                break
        else:
            groupes.append({"mots": m, "articles": [a]})
    out = []
    for g in groupes:
        A = g["articles"]
        tete = max(A, key=lambda x: x.get("date") or "")
        texte = nw._sans_accents(" ".join(x["titre"] for x in A))
        themes = [k for k in THEMES if _RX[k].search(texte)]
        if not themes:
            continue
        try:
            age_h = (maintenant - datetime.fromisoformat(tete["date"])).total_seconds() / 3600 if tete.get("date") else 12
        except ValueError:
            age_h = 12
        if age_h > 36:
            continue
        sources = {x.get("source") for x in A}
        score = (max(THEMES[k][1] for k in themes) + (1.5 if _FORT.search(texte) else 0)
                 + 1.2 * (len(sources) - 1)) * (0.5 + 0.5 * max(0.0, 1 - age_h / 36))
        ton = nw.tonalite(tete["titre"], tete.get("resume", ""))
        out.append({"titre": tete["titre"], "url": tete.get("url"), "source": tete.get("source"), "date": tete.get("date"),
                    "theme": themes[0], "themes": themes, "sources": len(sources), "score": round(score, 2),
                    "ton": round(ton["score"], 2), "autres": [{"source": x.get("source"), "url": x.get("url")} for x in A if x is not tete][:4]})
    out.sort(key=lambda x: -x["score"])
    out = out[:45]
    for i, x in enumerate(out):
        x["important"] = i < 6 and x["score"] >= 2.5
    return out


def _demo() -> list[dict]:
    from datetime import timedelta
    m = datetime.now(timezone.utc)
    T = [("La Fed laisse ses taux inchangés et signale deux baisses en 2027", "Reuters", 2),
         ("Fed : Powell temporise, Wall Street termine en hausse", "Les Echos", 3),
         ("Inflation : les prix à la consommation ralentissent plus qu'attendu en zone euro", "Le Figaro", 5),
         ("Le pétrole bondit de 4 % après la décision surprise de l'OPEP+", "Bloomberg", 4),
         ("Oil soars as OPEC+ unexpectedly cuts output", "CNBC", 4),
         ("Nvidia publie des résultats record et relève ses prévisions", "BFM Bourse", 7),
         ("Le CAC 40 recule, plombé par le luxe", "Zonebourse", 1),
         ("Bitcoin repasse au-dessus de 100 000 dollars", "Cointribune", 9),
         ("Rachat géant : un groupe américain lance une OPA de 12 milliards sur un européen", "Les Echos", 6),
         ("Droits de douane : Washington menace l'Europe de nouvelles taxes", "Le Monde", 10),
         ("Le Nikkei au plus haut historique porté par le yen faible", "Investir", 12),
         ("La BCE devrait baisser ses taux jeudi, selon les économistes", "Boursorama", 14)]
    return [nw._article(t, s, "https://news.google.com/", m - timedelta(hours=h)) for t, s, h in T]
