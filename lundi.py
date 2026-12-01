"""Liste du lundi : les actions à surveiller à l'ouverture après le week-end.

Entre la clôture du vendredi et l'ouverture du lundi, les nouvelles s'accumulent et se
répercutent d'un coup à l'ouverture (gros écarts, ou « gaps »). On ne peut pas attraper le
bond lui-même, mais on peut être prêt : la liste repère, depuis la clôture du vendredi,

  - les actions citées dans une nouvelle forte (bonne ou mauvaise) du week-end ;
  - le lundi à partir de 10 h (heure de Paris), les actions américaines qui bougent
    fortement en pré-marché (avant l'ouverture de Wall Street à 15 h 30).

Après l'ouverture de chaque marché, la liste affiche l'écart réellement constaté.

Calendrier (heure de Paris) :
  vendredi 22 h → lundi 9 h   : liste « avant l'ouverture » (Paris, Francfort, Europe)
  lundi 9 h → 15 h 30         : Europe ouverte, US encore en pré-marché
  lundi 15 h 30 → 23 h        : tout est ouvert, on affiche les écarts constatés
Trade Republic (LS Exchange) cote de 7 h 30 à 23 h, actions US comprises.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import news as nw

PARIS = ZoneInfo("Europe/Paris")
OUVERTURE = {"Paris": (9, 0), "Allemagne": (9, 0), "Europe": (9, 0), "US": (15, 30)}  # heure de Paris
SEUIL_GAP = 0.05          # règle Gap du bot : ouverture à +5 % avec un fort volume
SEUIL_PREMARCHE = 0.03
MAXI = 16

# Recherches larges du week-end (Google News, 3 derniers jours) : mouvements, opérations, résultats
REQUETES = [
    ("action (bondit OR s'envole OR flambe OR chute OR plonge OR décroche)", "fr"),
    ("(OPA OR rachat OR acquisition OR fusion) bourse action", "fr"),
    ("(résultats OR prévisions OR avertissement) action bourse", "fr"),
    ("shares (jump OR soar OR surge OR plunge OR tumble) weekend", "en"),
    ("(acquisition OR merger OR takeover OR buyout) agreement shares", "en"),
    ("(FDA approval OR guidance OR downgrade OR upgrade) stock", "en"),
    ("premarket movers Monday stocks", "en"),
]


# Noms d'entreprises qui sont aussi des mots courants : on exige alors le symbole, ex. « (TGT) »
GENERIQUES = {"target", "block", "match", "global", "general", "public", "progressive", "discover", "booking",
              "united", "american", "first", "energy", "health", "international", "national", "capital", "realty",
              "trust", "focus", "fair", "visa", "sage", "next", "best", "ball", "bath", "edge", "core", "spirit",
              "carrier", "equity", "insight", "power", "solar", "natural", "southern", "eastern", "western",
              "pool", "graham", "brown", "gold", "life", "texas", "york", "deutsche", "france", "japan", "europe",
              "elevance", "coherent", "illumina", "ameren", "nordson", "exelon", "crown", "dover", "masco", "lear",
              "wolfspeed", "ally", "amazon", "vertex", "mosaic", "teradyne", "intuitive", "danaher", "universal"} - {
              "amazon", "vertex", "illumina", "elevance", "danaher", "exelon", "teradyne"}


def mode(maintenant: datetime | None = None) -> str | None:
    """'avant' (week-end / lundi avant ouverture), 'ouverture' (lundi après 15 h 30) ou None."""
    t = (maintenant or datetime.now(PARIS)).astimezone(PARIS)
    j, h = t.weekday(), t.hour + t.minute / 60
    if (j == 4 and h >= 22) or j in (5, 6) or (j == 0 and h < 15.5):
        return "avant"
    if j == 0:
        return "ouverture"
    return None


def cloture_vendredi(maintenant: datetime | None = None) -> datetime:
    t = (maintenant or datetime.now(PARIS)).astimezone(PARIS)
    v = t - timedelta(days=(t.weekday() - 4) % 7)
    return v.replace(hour=17, minute=30, second=0, microsecond=0)


def _ouvert(marche: str, t: datetime) -> bool:
    h, m = OUVERTURE.get(marche, (9, 0))
    return t.weekday() == 0 and (t.hour, t.minute) >= (h, m)


def collecter(univers: dict[str, list], flux: dict[str, list[dict]] | None = None, demo: bool = False) -> list[dict]:
    """Articles du week-end + flux directs, rattachés aux actions de l'univers qu'ils citent."""
    if demo:
        return []
    arts = []
    for req, langue in REQUETES:
        arts += nw.google_news(req, langue, jours=3, maxi=40)
    for liste in (flux or {}).values():
        arts += liste
    arts = nw.dedoublonner(arts, 400)
    depuis = cloture_vendredi()
    recents = []
    for a in arts:
        try:
            d = datetime.fromisoformat(a["date"]) if a.get("date") else None
        except ValueError:
            d = None
        if d and d.tzinfo is None:
            d = d.replace(tzinfo=ZoneInfo("UTC"))
        if d and d >= depuis - timedelta(hours=1):
            recents.append(a)
    # index des noms : un nom court trop générique (moins de 4 lettres) est ignoré
    noms = {}
    for tk, p in univers.items():
        if p[1] not in OUVERTURE:
            continue
        n = nw._sans_accents(nw.nom_court(p[0]))
        if len(n) >= 4 and n not in GENERIQUES:
            noms.setdefault(n, tk)
    symboles = {tk.split(".")[0].lower(): tk for tk, p in univers.items() if p[1] == "US" and len(tk) >= 2}
    motif = re.compile(r"(?<![a-z0-9])(" + "|".join(sorted(map(re.escape, noms), key=len, reverse=True)) + r")(?![a-z0-9])") if noms else None
    lies = []
    for a in recents:
        t = nw._sans_accents(a["titre"])
        trouves = {noms[m] for m in set(motif.findall(t))} if motif else set()
        # symbole entre parenthèses ou après un dollar : « (TGT) », « $TGT », « NYSE: TGT »
        for sym in re.findall(r"(?:\(|\$|(?:nyse|nasdaq)\s*:\s*)([a-z]{1,5})\)?", t):
            if sym in symboles:
                trouves.add(symboles[sym])
        lies += [(tk, a) for tk in trouves]
    return lies


def premarche_us(tickers: list[str]) -> dict[str, float]:
    """Variation en pré-marché (dernier cours avant 15 h 30 / clôture de vendredi), actions US."""
    import yfinance as yf

    out = {}
    lots = [tickers[i:i + 100] for i in range(0, len(tickers), 100)]
    for lot in lots:
        try:
            brut = yf.download(lot, period="5d", interval="5m", prepost=True, auto_adjust=False,
                               group_by="ticker", threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            print(f"  ! pré-marché : {e}")
            continue
        for tk in lot:
            try:
                df = (brut[tk] if isinstance(brut.columns, pd.MultiIndex) else brut)["Close"].dropna()
                if df.empty:
                    continue
                idx = df.index.tz_convert("America/New_York")
                jour = idx[-1].date()
                avant = df[(idx.date == jour) & ((idx.hour < 9) | ((idx.hour == 9) & (idx.minute < 30)))]
                veille = df[(idx.date < jour) & (((idx.hour == 15) & (idx.minute >= 55)) | (idx.hour == 16) & (idx.minute == 0))]
                if len(avant) and len(veille):
                    out[tk] = round(float(avant.iloc[-1] / veille.iloc[-1] - 1), 5)
            except Exception:  # noqa: BLE001
                pass
    return out


def _plan(marche: str, sens: int, ouvert: bool) -> str:
    tr = "Sur Trade Republic, l'action se négocie dès 7 h 30"
    if sens < 0:
        return ("Mauvaise nouvelle : à éviter pour l'instant. Si la chute est forte et que la nouvelle n'est pas grave, "
                "surveiller un éventuel rebond sur survente dans les jours suivants.")
    if marche == "US":
        return ("Wall Street ouvre à 15 h 30. Un gros écart à l'ouverture n'est pas un signal d'achat en soi : "
                "dans le tournoi des stratégies, acheter les gaps ne survit pas aux frais. Sers-toi de la liste pour "
                f"être prêt, pas pour acheter dans la précipitation. {tr}, mais avant 15 h 30 le prix suit le "
                "pré-marché avec un écart achat/vente plus large : ordre à cours limité, et évite les 5 premières minutes.")
    return ("Ouverture à 9 h. À surveiller, pas un signal d'achat : dans le tournoi des stratégies, acheter les gaps ne survit pas aux frais. "
            f"{tr} ; avant 9 h les prix sont moins fiables, préfère un ordre à cours limité.")


def construire(univers: dict[str, list], donnees: dict, opportunites: list[dict], flux=None, demo=False,
               maintenant: datetime | None = None) -> dict | None:
    t = (maintenant or datetime.now(PARIS)).astimezone(PARIS)
    m = mode(t)
    if not m:
        return None
    lies = collecter(univers, flux, demo)
    par = {}
    for tk, a in lies:
        par.setdefault(tk, []).append(a)

    pm = {}
    if not demo and t.weekday() == 0 and 10 <= t.hour + t.minute / 60 < 15.5:
        us = [tk for tk, p in univers.items() if p[1] == "US"]
        pm = premarche_us(us)
        print(f"  Pré-marché US : {len(pm)} actions")

    if demo:   # quelques exemples simulés pour tester l'app
        import random
        r = random.Random(3)
        choix = r.sample([tk for tk, p in univers.items() if p[1] in OUVERTURE], 9)
        for i, tk in enumerate(choix):
            nom = univers[tk][0]
            titre = [f"{nom} annonce un rachat géant, le titre attendu en forte hausse",
                     f"{nom} relève ses prévisions annuelles", f"{nom} : avertissement sur les résultats, le titre va plonger",
                     f"{nom} shares jump after FDA approval", f"{nom} agrees to be acquired"][i % 5]
            par[tk] = [{"titre": titre, "source": "Démo", "url": "", "date": (t - timedelta(hours=10 + i)).isoformat()}]
        for tk in r.sample([tk for tk, p in univers.items() if p[1] == "US"], 4):
            pm[tk] = round(r.choice([1, -1]) * r.uniform(0.03, 0.12), 4)

    opp = {}
    for o in opportunites:
        if o["ticker"] not in opp or o.get("score", 0) > opp[o["ticker"]].get("score", 0):
            opp[o["ticker"]] = o

    elements = []
    for tk in set(par) | {k for k, v in pm.items() if abs(v) >= SEUIL_PREMARCHE}:
        p = univers.get(tk)
        if not p:
            continue
        arts = nw.dedoublonner(par.get(tk, []), 6)
        tons = [nw.tonalite(a["titre"], a.get("resume", "")) for a in arts]
        ton = sum(x["score"] for x in tons) / len(tons) if tons else 0
        grave = any(x["grave"] for x in tons)
        v_pm = pm.get(tk)
        if not arts and v_pm is None:
            continue
        if arts and abs(ton) < 0.15 and not grave and (v_pm is None or abs(v_pm) < SEUIL_PREMARCHE):
            continue    # nouvelle trop neutre pour faire bouger le titre
        sens = -1 if grave or (v_pm is not None and v_pm < 0 and abs(v_pm) >= SEUIL_PREMARCHE) or (v_pm is None and ton < 0) else 1
        score = abs(ton) * (1 + 0.3 * min(len({a.get("source") for a in arts}), 4)) + (abs(v_pm) * 20 if v_pm else 0) + (1 if grave else 0)
        marche = p[1]
        el = {"ticker": tk, "nom": p[0], "marche": marche, "sens": sens, "score": round(score, 3),
              "cloture": p[2], "premarche": v_pm, "grave": grave,
              "articles": [{**a, "ton": round(x["score"], 2)} for a, x in zip(arts[:3], tons[:3])],
              "plan": _plan(marche, sens, _ouvert(marche, t)), "gap_valide": marche == "US"}
        if tk in opp:
            el["id"] = opp[tk]["id"]
            el["verdict"] = opp[tk].get("verdict_code")
        if _ouvert(marche, t):   # écart constaté à l'ouverture du jour
            df = donnees.get(tk)
            try:
                if df is not None and len(df) > 1 and df.index[-1].date() == t.date():
                    o_, c_prev = float(df["Open"].iloc[-1]), float(df["Close"].iloc[-2])
                    vol = float(df["Volume"].iloc[-1]); vmoy = float(df["Volume"].iloc[-21:-1].mean() or 0)
                    el["ouverture"] = round(o_ / c_prev - 1, 5)
                    el["var_jour"] = round(float(df["Close"].iloc[-1]) / c_prev - 1, 5)
                    el["signal_gap"] = marche == "US" and el["ouverture"] >= SEUIL_GAP
                    el["volume_x"] = round(vol / vmoy, 1) if vmoy else None
            except Exception:  # noqa: BLE001
                pass
        elements.append(el)
    elements.sort(key=lambda e: -e["score"])
    hausses = [e for e in elements if e["sens"] > 0][:MAXI]
    baisses = [e for e in elements if e["sens"] < 0][:MAXI // 2]
    return {"mode": m, "genere": t.isoformat(timespec="minutes"), "depuis": cloture_vendredi(t).isoformat(timespec="minutes"),
            "us_ouvert": _ouvert("US", t), "europe_ouverte": _ouvert("Paris", t),
            "premarche_dispo": bool(pm), "hausses": hausses, "baisses": baisses}
