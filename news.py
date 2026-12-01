"""Actualités boursières en direct et analyse de leur tonalité.

Sources (gratuites, sans clé d'API) :
  - Google News RSS : agrège Boursorama, Les Echos, Zonebourse, BFM Bourse,
    Investir, Reuters, CNBC, MarketWatch, Bloomberg…
  - Yahoo Finance (via yfinance)

La tonalité est estimée par un lexique financier français + anglais :
chaque titre reçoit un score entre -1 (très négatif) et +1 (très positif),
et les « mauvaises nouvelles graves » (avertissement sur résultats, enquête,
fraude, abaissement des prévisions…) sont repérées à part : pour une stratégie
de rebond, ce sont elles qui transforment un repli passager en vraie chute.
"""
from __future__ import annotations

import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

_UA = {"User-Agent": "Mozilla/5.0 (bot-bourse news)"}

# Sources jugées les plus fiables : leurs articles pèsent davantage.
SOURCES_FIABLES = {
    "boursorama", "les echos", "zonebourse", "marketscreener", "bfm bourse", "bfm business",
    "investir", "le figaro", "la tribune", "capital", "agefi", "l'agefi", "boursier.com",
    "reuters", "bloomberg", "financial times", "the wall street journal", "wsj", "cnbc",
    "marketwatch", "barron's", "yahoo finance", "investing.com", "associated press", "afp",
}

# ----------------------------------------------------------------------------- lexique
# (motif sans accents, poids). Les motifs sont cherchés en mots entiers.
GRAVES = [
    # français
    "avertissement sur (ses )?resultats", "lance un avertissement", "abaisse ses (objectifs|previsions|perspectives)",
    "reduit ses (objectifs|previsions)", "revoit a la baisse", "renonce a ses objectifs", "suspend ses previsions",
    "enquete", "perquisition", "fraude", "redressement judiciaire", "liquidation judiciaire", "faillite",
    "procedure de sauvegarde", "rappel de produits?", "scandale", "suspension de cotation",
    "augmentation de capital", "irregularites comptables", "demission du (pdg|directeur general)",
    "depart surprise", "vente a decouvert", "rapport accablant",
    # anglais
    "profit warning", "(cuts?|lower(s|ed)?|slash(es|ed)?|withdraws?|suspends?|trims?) (its |full-year |annual |[a-z-]+ )?(guidance|outlook|forecast)",
    "(guidance|outlook|forecast) (cut|lowered|slashed|withdrawn)",
    "investigation", "probe", "subpoena", "fraud", "class action", "bankruptcy", "chapter 11",
    "recall", "trading halted", "delisting", "short seller", "short report", "accounting irregularities",
    "restatement", "ceo (resigns|steps down|ousted)", "(secondary|share|stock) offering", "going concern",
]
NEGATIFS = [
    ("degrad(e|ee|ation)", 2), ("abaisse (sa recommandation|son objectif)", 2), ("objectif de cours abaisse", 2),
    ("passe a (vendre|neutre)", 2), ("sous-ponderer", 2), ("a la vente", 1.5), ("decoit", 2), ("deception", 2),
    ("(inferieur|en dessous|en deca) (aux|des) attentes", 2), ("rate le consensus", 2), ("perte nette", 1.5),
    ("benefice en (baisse|recul)", 1.5), ("recul du chiffre d'affaires", 1.5), ("licenciements?", 1),
    ("plan social", 1.5), ("greve", 1), ("cyberattaque", 2), ("droits de douane", 1), ("sanctions?", 1),
    ("downgraded?", 2), ("cut to (sell|neutral|underweight)", 2), ("underweight", 1.5), ("underperform", 1.5),
    ("miss(es|ed)? (estimates|expectations|forecasts)", 2), ("below (estimates|expectations)", 2),
    ("disappoint(s|ing|ed)?", 2), ("weak (demand|sales|results|guidance)", 1.5), ("net loss", 1.5),
    ("layoffs?", 1), ("strike", 1), ("cyberattack", 2), ("tariffs?", 1), ("lawsuit", 1.5),
    # simple description d'une baisse de cours (faible poids)
    ("chute", .6), ("recule", .5), ("plonge", .7), ("s'effondre", .8), ("decroche", .7), ("degringole", .7),
    ("lanterne rouge", .6), ("sous pression", .6), ("under pressure", .6), ("prudent", .4), ("cautious", .4), ("falls", .5), ("drops", .5), ("slides", .5), ("plunges", .7), ("tumbles", .7),
    ("sinks", .6), ("slumps", .7),
]
POSITIFS = [
    ("releve (ses )?(objectifs|previsions|perspectives)", 2.5), ("rehausse", 2), ("relevement", 1.5),
    ("(superieur|au-dessus) (aux|des) attentes", 2), ("depasse (les attentes|le consensus)", 2),
    ("bat le consensus", 2), ("passe a l'achat", 2), ("relevee? a l'achat", 2), ("surponderer", 2),
    ("objectif de cours (releve|rehausse)", 2), ("rachat d'actions", 1.5), ("programme de rachat", 1.5),
    ("opa", 2), ("offre publique", 2), ("rapprochement", 1), ("remporte un contrat", 1.5), ("contrat", .8),
    ("commande", .8), ("record", 1), ("benefice en hausse", 1.5), ("feu vert", 1.5), ("autorisation", .8),
    ("partenariat", .8), ("dividende en hausse", 1),
    ("upgraded?", 2), ("raises (its )?(guidance|outlook|forecast)", 2.5), ("beats? (estimates|expectations)", 2),
    ("tops (estimates|expectations)", 2), ("above (estimates|expectations)", 2), ("buyback", 1.5),
    ("repurchase", 1.2), ("takeover", 1.5), ("buyout", 1.5), ("acquisition offer", 2), ("fda approv", 2),
    ("approval", 1), ("contract", .8), ("partnership", .8), ("outperform", 1.5), ("overweight", 1.5),
    ("strong (demand|results|growth)", 1.5),
    ("rebondit", .6), ("grimpe", .5), ("bondit", .7), ("s'envole", .7), ("rebounds?", .6), ("jumps", .6),
    ("surges", .7), ("soars", .7), ("rallies", .5),
]


def _sans_accents(txt: str) -> str:
    txt = unicodedata.normalize("NFKD", txt.lower().replace("’", "'"))
    return "".join(c for c in txt if not unicodedata.combining(c))


def _rx(motif: str) -> re.Pattern:
    return re.compile(r"(?<![a-z])" + motif + r"(?![a-z])")


_RX_GRAVES = [_rx(m) for m in GRAVES]
_RX_NEG = [(_rx(m), w) for m, w in NEGATIFS]
_RX_POS = [(_rx(m), w) for m, w in POSITIFS]


def tonalite(titre: str, resume: str = "") -> dict:
    """Score d'un article : {"score": -1..1, "grave": bool, "mots": [...]}."""
    t = _sans_accents(f"{titre} . {resume}")
    total, mots = 0.0, []
    grave = False
    for rx in _RX_GRAVES:
        m = rx.search(t)
        if m:
            grave, total = True, total - 3
            mots.append(m.group(0))
    for rx, w in _RX_NEG:
        m = rx.search(t)
        if m:
            total -= w
            mots.append(m.group(0))
    for rx, w in _RX_POS:
        m = rx.search(t)
        if m:
            total += w
            mots.append(m.group(0))
    return {"score": round(math.tanh(total / 3), 3), "grave": grave, "mots": mots[:4]}


# ----------------------------------------------------------------------------- collecte
import os
import threading
import time as _time
from datetime import timedelta

# Flux RSS directs des sites d'information (complètent Google News, souvent plus rapides
# sur les brèves). Un flux qui ne répond pas est simplement ignoré ; lance
# `python scanner.py --verifier` pour voir lesquels fonctionnent depuis ta connexion.
FLUX_DIRECTS = {
    "Paris": {
        "Les Echos · Marchés": "https://syndication.lesechos.fr/rss/rss_finance-marches.xml",
        "Investing.com FR": "https://fr.investing.com/rss/news.rss",
        "Boursorama": "https://www.boursorama.com/rss/actualites/economie",
        "Zonebourse": "https://www.zonebourse.com/rss/",
        "Capital · Bourse": "https://www.capital.fr/bourse/rss",
    },
    "US": {
        "CNBC": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
        "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        "Investing.com": "https://www.investing.com/rss/news.rss",
        "Yahoo Finance · Une": "https://finance.yahoo.com/news/rssindex",
    },
}

_session = requests.Session()
_session.headers.update(_UA)
_verrou = threading.Lock()
STATS: dict[str, dict] = {}   # statut de chaque source pendant le dernier passage


def _noter(source: str, ok: bool, n: int = 0, plus_recent: str | None = None, duree: float = 0, erreur: str = ""):
    with _verrou:
        s = STATS.setdefault(source, {"ok": 0, "echecs": 0, "articles": 0, "plus_recent": None, "duree": 0.0, "erreur": ""})
        s["ok" if ok else "echecs"] += 1
        s["articles"] += n
        s["duree"] += duree
        if erreur:
            s["erreur"] = erreur[:120]
        if plus_recent and (s["plus_recent"] is None or plus_recent > s["plus_recent"]):
            s["plus_recent"] = plus_recent


def reinitialiser_stats():
    with _verrou:
        STATS.clear()


def _get(source: str, url: str, parse, **kw) -> list[dict]:
    t0 = _time.time()
    try:
        r = _session.get(url, timeout=10, **kw)
        r.raise_for_status()
        arts = parse(r)
        _noter(source, True, len(arts), max((a["date"] for a in arts if a["date"]), default=None), _time.time() - t0)
        return arts
    except Exception as e:  # noqa: BLE001
        _noter(source, False, duree=_time.time() - t0, erreur=f"{type(e).__name__}: {e}")
        return []


def _article(titre, source, url, date: datetime | None, resume="") -> dict:
    ton = tonalite(titre, resume)
    return {
        "titre": re.sub(r"\s+", " ", titre).strip(), "source": (source or "").strip(), "url": url,
        "date": date.astimezone(timezone.utc).isoformat() if date else None,
        **ton,
    }


def _date_rss(txt: str | None) -> datetime | None:
    if not txt:
        return None
    try:
        d = parsedate_to_datetime(txt)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(txt.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_rss(xml_texte: str, source_defaut: str = "") -> list[dict]:
    """RSS 2.0 ou Atom. Le nom de la source vient de <source> (Google News) ou du flux."""
    out = []
    racine = ET.fromstring(xml_texte.encode() if isinstance(xml_texte, str) else xml_texte)
    atom = "{http://www.w3.org/2005/Atom}"
    for item in racine.iter("item"):
        titre = item.findtext("title") or ""
        src_el = item.find("source")
        source = (src_el.text if src_el is not None else "") or source_defaut
        if source and titre.endswith(" - " + source):  # Google ajoute « - Source » au titre
            titre = titre[: -len(" - " + source)]
        resume = re.sub(r"<[^>]+>", " ", item.findtext("description") or "")[:400]
        out.append(_article(titre, source, item.findtext("link"), _date_rss(item.findtext("pubDate")), resume))
    for e in racine.iter(atom + "entry"):
        lien = e.find(atom + "link")
        out.append(_article(e.findtext(atom + "title") or "", source_defaut,
                            lien.get("href") if lien is not None else None,
                            _date_rss(e.findtext(atom + "updated") or e.findtext(atom + "published"))))
    return [a for a in out if a["titre"]]


parse_google_rss = parse_rss  # compatibilité


def google_news(requete: str, langue: str = "fr", jours: int = 7, maxi: int = 20) -> list[dict]:
    params = "hl=fr&gl=FR&ceid=FR:fr" if langue == "fr" else "hl=en-US&gl=US&ceid=US:en"
    url = f"https://news.google.com/rss/search?q={quote_plus(requete + f' when:{jours}d')}&{params}"
    return _get("Google News", url, lambda r: parse_rss(r.content))[:maxi]


def yahoo_rss(ticker: str) -> list[dict]:
    region = "region=FR&lang=fr-FR" if ticker.endswith(".PA") else "region=US&lang=en-US"
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(ticker)}&{region}"
    return _get("Yahoo RSS", url, lambda r: parse_rss(r.content, "Yahoo Finance"))


def parse_yahoo(items: list[dict]) -> list[dict]:
    """Gère l'ancien et le nouveau format de yfinance.Ticker.news."""
    out = []
    for it in items or []:
        c = it.get("content", it)
        titre = c.get("title") or ""
        if not titre:
            continue
        prov = c.get("provider")
        source = prov.get("displayName", "") if isinstance(prov, dict) else c.get("publisher", "")
        lien = c.get("canonicalUrl") or c.get("clickThroughUrl")
        url = lien.get("url") if isinstance(lien, dict) else c.get("link")
        date = None
        if c.get("pubDate"):
            date = _date_rss(c["pubDate"])
        elif c.get("providerPublishTime"):
            date = datetime.fromtimestamp(c["providerPublishTime"], tz=timezone.utc)
        out.append(_article(titre, source, url, date, c.get("summary") or ""))
    return out


def yahoo_news(ticker: str) -> list[dict]:
    import yfinance as yf

    t0 = _time.time()
    try:
        arts = parse_yahoo(yf.Ticker(ticker).news)
        _noter("Yahoo Finance", True, len(arts), max((a["date"] for a in arts if a["date"]), default=None), _time.time() - t0)
        return arts
    except Exception as e:  # noqa: BLE001
        _noter("Yahoo Finance", False, duree=_time.time() - t0, erreur=str(e))
        return []


def finnhub(ticker: str) -> list[dict]:
    """Source optionnelle (clé gratuite sur finnhub.io, variable FINNHUB_API_KEY).
    Très réactive sur les actions US, couverture plus faible sur Paris."""
    cle = os.environ.get("FINNHUB_API_KEY")
    if not cle:
        return []
    aujourd = datetime.now(timezone.utc).date()
    url = (f"https://finnhub.io/api/v1/company-news?symbol={quote_plus(ticker)}"
           f"&from={aujourd - timedelta(days=7)}&to={aujourd}&token={cle}")

    def parse(r):
        return [_article(x.get("headline", ""), x.get("source", ""), x.get("url"),
                         datetime.fromtimestamp(x["datetime"], tz=timezone.utc) if x.get("datetime") else None,
                         x.get("summary", "")) for x in r.json()[:30]]
    return _get("Finnhub", url, parse)


def flux_directs(marches: list[str]) -> dict[str, list[dict]]:
    """Derniers articles de chaque flux direct, regroupés par marché."""
    out = {}
    for m, flux in FLUX_DIRECTS.items():
        if m.lower() not in marches:
            continue
        arts = []
        for nom, url in flux.items():
            arts += _get(nom, url, lambda r, nom=nom: parse_rss(r.content, nom))
        out[m] = arts
    return out


def _cle(titre: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _sans_accents(titre))[:60]


def nom_court(nom: str) -> str:
    return re.sub(r"\b(SA|SE|S\.A\.|Inc\.?|Corp\.?|Corporation|Company|Co\.|plc|N\.V\.|Group|Groupe|Holdings?|Ltd\.?|Class [AB])\b",
                  "", nom).strip(" ,.&")


def mentionne(article: dict, nom: str) -> bool:
    n = _sans_accents(nom_court(nom))
    return len(n) >= 3 and re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", _sans_accents(article["titre"])) is not None


def dedoublonner(articles: list[dict], maxi: int = 25) -> list[dict]:
    vus, uniques = set(), []
    for a in sorted(articles, key=lambda a: a["date"] or "", reverse=True):
        k = _cle(a["titre"])
        if k and k not in vus:
            vus.add(k)
            uniques.append(a)
    return uniques[:maxi]


def news_action(ticker: str, nom: str, marche: str, flux: list[dict] | None = None) -> list[dict]:
    """Toutes les news récentes d'une action, toutes sources, plus récentes d'abord.

    Google News trie par pertinence : on fait donc une requête « 48 h » (les plus
    fraîches) en plus de la requête « 7 jours » (le contexte de la baisse)."""
    n = nom_court(nom)
    if marche == "Paris":
        req, langue = f'"{n}" (bourse OR action OR titre)', "fr"
    else:
        req, langue = f'"{n}" (stock OR shares)', "en"
    articles = google_news(req, langue, jours=2) + google_news(req, langue, jours=7)
    if marche == "US":
        articles += google_news(f'"{n}" bourse action', "fr", jours=7, maxi=8)
    articles += yahoo_rss(ticker) + yahoo_news(ticker) + finnhub(ticker)
    articles += [a for a in (flux or []) if mentionne(a, nom)]
    return dedoublonner(articles)


def fil_marche(marches: list[str], flux: dict[str, list[dict]] | None = None) -> dict[str, list[dict]]:
    """Grands titres des marchés : Google News + flux directs, plus récents d'abord."""
    fil = {}
    if "paris" in marches:
        fil["Paris"] = dedoublonner(google_news("Bourse de Paris CAC 40", "fr", jours=1)
                                    + (flux or {}).get("Paris", []), 20)
    if "us" in marches:
        fil["US"] = dedoublonner(google_news("stock market Wall Street", "en", jours=1)
                                 + (flux or {}).get("US", []), 20)
    return fil


# ----------------------------------------------------------------------------- explication d'un mouvement
_RX_MOUVEMENT = _rx("(bondit|bond|s'envole|flambe|grimpe|chute|plonge|s'effondre|decroche|degringole|recule|"
                    "jumps?|soars?|surges?|rall(y|ies)|plunges?|tumbles?|sinks?|falls?|drops?|slumps?|"
                    "shares? (up|down|rise|fall)|stock (up|down|rises|falls)|resultats|results|earnings|"
                    "previsions|guidance|outlook|chiffre d'affaires|revenue|upgrade|downgrade|releve|abaisse)")


def explications(articles: list[dict], maxi: int = 3, jours: float = 6) -> list[dict]:
    """Articles qui expliquent le mieux un mouvement récent : récents, tranchés (ton marqué)
    et parlant de cours, de résultats ou de recommandations, plutôt que le simple plus récent."""
    maintenant = datetime.now(timezone.utc)
    notes = []
    for a in articles:
        try:
            age = (maintenant - datetime.fromisoformat(a["date"])).total_seconds() / 86400 if a.get("date") else 3
        except ValueError:
            age = 3
        if age > jours:
            continue
        t = _sans_accents(a["titre"])
        note = abs(a.get("score", 0)) * 2 + (1.5 if _RX_MOUVEMENT.search(t) else 0) + (2 if a.get("grave") else 0)
        note += max(0, 1 - age / jours)
        fiable = any(s in (a.get("source") or "").lower() for s in SOURCES_FIABLES)
        notes.append((note + (0.5 if fiable else 0), a))
    notes.sort(key=lambda x: -x[0])
    return [a for _, a in notes[:maxi]]


# ----------------------------------------------------------------------------- synthèse
def synthese(articles: list[dict], maintenant: datetime | None = None) -> dict:
    """Agrège les articles : tonalité pondérée (récence + fiabilité de la source)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    num = den = 0.0
    graves, n2j = [], 0
    for a in articles:
        if not a["date"]:
            age = 3.0
        else:
            age = max((maintenant - datetime.fromisoformat(a["date"])).total_seconds() / 86400, 0)
        a["age_jours"] = round(age, 2)
        if age > 7:
            continue
        fiable = any(s in a["source"].lower() for s in SOURCES_FIABLES)
        w = 0.5 ** (age / 2) * (1.0 if fiable else 0.6)
        num += w * a["score"]
        den += w
        if age <= 2:
            n2j += 1
        if a["grave"] and age <= 5:
            graves.append(a)
    sent = num / den if den else 0.0
    if sent > 0.25:
        etiquette = "positif"
    elif sent < -0.25:
        etiquette = "negatif"
    else:
        etiquette = "neutre"
    if graves:
        etiquette = "grave"
    return {
        "sentiment": round(sent, 3), "etiquette": etiquette, "nb_7j": sum(a.get("age_jours", 9) <= 7 for a in articles),
        "nb_48h": n2j, "grave": bool(graves), "titre_grave": graves[0]["titre"] if graves else None,
    }
