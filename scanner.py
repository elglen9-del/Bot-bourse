"""Bot Bourse : scanner d'opportunités « rebond sur survente » + news + fondamentaux.

Usage :
    python scanner.py                      # Paris + US, ouvre le tableau de bord
    python scanner.py --marches paris      # Paris seulement
    python scanner.py --live 15            # mode direct : news toutes les 3 min, scan complet toutes les 15 min
    python scanner.py --verifier           # teste toutes les sources depuis ta connexion
    python scanner.py --sans-news          # plus rapide, sans news ni fondamentaux
    python scanner.py --demo               # données simulées (test sans internet)

Le résultat est écrit dans dashboard.html (et opportunites.csv).
"""
import argparse
import re
import copy
import json
import os
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import cache
import fondamentaux as fd
import ia
import notif
import shutil
import news as nw
import score
import journal as jr
import lundi as ld
from strategie import STRATEGIES, classement, fiche_neutre, rentabilite, stats_globales
import ecran as ec
import financiers as fi
import une
import veille
from univers import CRYPTO, DEVISES, ETF, MARCHES, construire_univers

ICI = Path(__file__).resolve().parent


# --------------------------------------------------------------------------- données de cours
def telecharger(tickers: list[str], periode: str = "3y", taille_lot: int = 100) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    donnees = {}
    lots = [tickers[i:i + taille_lot] for i in range(0, len(tickers), taille_lot)]
    for n, lot in enumerate(lots, 1):
        print(f"  Téléchargement {periode} lot {n}/{len(lots)} ({len(lot)} actions)…")
        brut = yf.download(lot, period=periode, interval="1d", auto_adjust=True,
                           group_by="ticker", threads=True, progress=False)
        for tk in lot:
            try:
                df = brut[tk] if isinstance(brut.columns, pd.MultiIndex) else brut
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(how="all")
                if len(df) > 0:
                    donnees[tk] = df
            except KeyError:
                pass
        if n < len(lots):
            time.sleep(0.5)
    return donnees


def telecharger_intraday(tickers: list[str], taille_lot: int = 100) -> dict[str, pd.DataFrame]:
    """Bougies de 15 minutes sur 5 jours (graphiques 1J / 1S de l'app). Heure de la place
    de cotation ; les cryptos (cotées en UTC) sont ramenées à l'heure de Paris."""
    import yfinance as yf

    out = {}
    lots = [tickers[i:i + taille_lot] for i in range(0, len(tickers), taille_lot)]
    for n, lot in enumerate(lots, 1):
        try:
            brut = yf.download(lot, period="5d", interval="15m", auto_adjust=True, prepost=False,
                               group_by="ticker", threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            print(f"  ! intraday lot {n} : {e}")
            continue
        for tk in lot:
            try:
                df = brut[tk] if isinstance(brut.columns, pd.MultiIndex) else brut
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
                if len(df) == 0:
                    continue
                if df.index.tz is not None and str(df.index.tz) in ("UTC", "Etc/UTC"):
                    df.index = df.index.tz_convert("Europe/Paris")
                out[tk] = df
            except KeyError:
                pass
        if n < len(lots):
            time.sleep(0.5)
    print(f"  Intraday 15 min : {len(out)}/{len(tickers)} actifs")
    return out


def intraday_demo(donnees: dict) -> dict[str, pd.DataFrame]:
    """Bougies de 15 min simulées autour des 5 dernières séances (mode démo)."""
    rng = np.random.default_rng(11)
    out = {}
    for tk, df in donnees.items():
        lignes = []
        for jour, row in df.iloc[-5:].iterrows():
            idx = pd.date_range(pd.Timestamp(jour.date()) + pd.Timedelta(hours=9), periods=34, freq="15min")
            c = row["Open"] * np.cumprod(1 + rng.normal(0, 0.002, len(idx)))
            c = c * (row["Close"] / c[-1]) ** np.linspace(0, 1, len(idx))
            o = np.r_[row["Open"], c[:-1]]
            for t, oo, cc in zip(idx, o, c):
                lignes.append((t, oo, max(oo, cc) * 1.001, min(oo, cc) * 0.999, cc, int(rng.integers(1e3, 1e5))))
        out[tk] = pd.DataFrame(lignes, columns=["t", "Open", "High", "Low", "Close", "Volume"]).set_index("t")
    return out


# --------------------------------------------------------------------------- mode démo
def donnees_demo(tickers, graine: int = 7) -> dict[str, pd.DataFrame]:
    """Séries simulées (marche aléatoire + replis injectés) pour tester sans internet."""
    rng = np.random.default_rng(graine)
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=756)
    out = {}
    for i, tk in enumerate(tickers):
        drift, vol = rng.uniform(0.0002, 0.0009), rng.uniform(0.012, 0.025)
        r = rng.normal(drift, vol, len(dates))
        for _ in range(rng.integers(4, 9)):
            k = rng.integers(220, len(dates) - 20)
            r[k:k + 4] -= vol * rng.uniform(1.2, 2.0)
            r[k + 4:k + 9] += vol * rng.uniform(0.4, 1.0)
        if i % 4 == 0:
            r[-5:-1] -= vol * 1.8
            r[-1] = abs(r[-1]) + vol * 0.8
        elif i % 7 == 0:
            r[-4:] -= vol * 1.7
        close = 100 * np.exp(np.cumsum(r))
        ouv = close / np.exp(rng.normal(0, vol / 3, len(dates)))
        if i % 4 == 0:
            ouv[-1] = close[-1] / (1 + vol * 0.6)
        haut = np.maximum(ouv, close) * (1 + np.abs(rng.normal(0, vol / 2, len(dates))))
        bas = np.minimum(ouv, close) * (1 - np.abs(rng.normal(0, vol / 2, len(dates))))
        volume = rng.lognormal(14, 0.4, len(dates))
        volume[-4:-1] *= rng.uniform(1, 2.5)
        out[tk] = pd.DataFrame({"Open": ouv, "High": haut, "Low": bas, "Close": close, "Volume": volume}, index=dates)
    return out


_DEMO_TITRES = [
    ("{n} : le titre recule après une dégradation de Jefferies", "Zonebourse"),
    ("{n} relève ses prévisions annuelles, porté par une demande solide", "Les Echos"),
    ("{n} lance un avertissement sur ses résultats, le titre plonge", "Boursorama"),
    ("{n} annonce un programme de rachat d'actions", "BFM Bourse"),
    ("{n} : les analystes restent confiants malgré le repli", "Investir"),
    ("{n} remporte un contrat majeur", "Reuters"),
    ("{n} : chiffre d'affaires inférieur aux attentes au troisième trimestre", "Boursorama"),
    ("Le secteur sous pression, {n} recule avec le marché", "Le Figaro"),
]


def news_demo(tk, nom, rng) -> list[dict]:
    maintenant = datetime.now(timezone.utc)
    choix = rng.choice(len(_DEMO_TITRES), size=rng.integers(2, 6), replace=False)
    out = []
    for j, k in enumerate(choix):
        titre, src = _DEMO_TITRES[k]
        d = maintenant - timedelta(hours=float(rng.uniform(1, 150)))
        out.append(nw._article(titre.format(n=nom), src, "https://news.google.com/", d))
    return sorted(out, key=lambda a: a["date"], reverse=True)


def fond_demo(cours, rng) -> dict:
    f = fond_demo_brut(cours, rng)
    f.update({"roe": float(rng.uniform(-0.05, 0.3)), "marge_operationnelle": float(rng.uniform(-0.05, 0.3)),
              "ratio_liquidite": float(rng.uniform(0.6, 2.5)), "tresorerie": float(rng.uniform(1e8, 5e9)),
              "dette_totale": float(rng.uniform(1e8, 8e9)), "flux_tresorerie_libre": float(rng.uniform(-2e8, 3e9)),
              "chiffre_affaires": float(rng.uniform(1e9, 5e10)), "beta": float(rng.uniform(0.6, 1.6))})
    f["sante"] = fd.sante(f)
    return f


def fond_demo_brut(cours, rng) -> dict:
    return {
        "secteur": rng.choice(["Industrie", "Technologie", "Consommation", "Santé", "Finance", "Énergie"]),
        "industrie": None, "capitalisation": float(rng.uniform(2e9, 2e11)),
        "per": float(rng.uniform(8, 35)), "per_futur": float(rng.uniform(7, 28)),
        "consensus": float(rng.uniform(1.6, 3.4)), "consensus_txt": None, "nb_analystes": float(rng.integers(4, 30)),
        "objectif_analystes": float(cours * rng.uniform(0.95, 1.35)),
        "marge_nette": float(rng.uniform(-0.03, 0.25)), "dette_capitaux": float(rng.uniform(10, 180)),
        "croissance_ca": float(rng.uniform(-0.08, 0.2)), "croissance_bpa": float(rng.uniform(-0.2, 0.3)),
        "vad_flottant": None, "rendement_dividende": float(rng.uniform(0, 0.05)),
        "prochains_resultats": (datetime.now().date() + timedelta(days=int(rng.integers(1, 80)))).isoformat(),
        "ex_dividende": None,
    }


# --------------------------------------------------------------------------- rendu
def nettoyer(o):
    """Rend le résultat compatible JSON : NaN/infini → None, types numpy → Python."""
    if isinstance(o, dict):
        return {str(k): nettoyer(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [nettoyer(v) for v in o]
    if isinstance(o, np.generic):
        o = o.item()
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
        return None
    if isinstance(o, (datetime, pd.Timestamp)):
        return o.isoformat()
    return o


def ecrire_dashboard(payload: dict, chemin: Path):
    gabarit = (ICI / "template.html").read_text(encoding="utf-8")
    txt = json.dumps(nettoyer(payload), ensure_ascii=False, allow_nan=False, default=str).replace("</", "<\\/")
    rafraichir = payload["meta"].get("news_min")
    if rafraichir:  # la page se recharge toute seule en mode direct
        gabarit = gabarit.replace("<!--__REFRESH__-->", f'<meta http-equiv="refresh" content="{rafraichir * 60}">')
    chemin.write_text(gabarit.replace("/*__DONNEES__*/null", txt), encoding="utf-8")


def ecrire_csv(resultats: list[dict], chemin: Path):
    lignes = []
    for r in resultats:
        f, s = r.get("fondamentaux") or {}, r.get("news_synthese") or {}
        lignes.append({
            "ticker": r["ticker"], "nom": r["nom"], "marche": r["marche"],
            "strategie": STRATEGIES[r["strategie"]].nom, "verdict": r["verdict"],
            "score": r["score"], "cours": r["cours"], "stop": r["stop"], "objectif": r["objectif"],
            "gain_risque": r["rr"], "rsi14": r["rsi14"], "news": s.get("etiquette"),
            "consensus_analystes": f.get("consensus"), "objectif_analystes": f.get("objectif_analystes"),
            "prochains_resultats": f.get("prochains_resultats"),
            "taux_reussite_passe": r["historique"]["taux_reussite"], "alertes": " | ".join(r["alertes"]),
        })
    pd.DataFrame(lignes).to_csv(chemin, index=False, sep=";", encoding="utf-8-sig")


def charger_validation() -> dict | None:
    """Résultats du laboratoire de recherche (règles exactes testées sur ~15 ans)."""
    try:
        return json.loads((ICI / "recherche_resultats.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- actions suivies
def charger_suivi() -> list[str]:
    """Tickers de suivi.txt (un par ligne, # pour les commentaires)."""
    f = ICI / "suivi.txt"
    if not f.exists():
        return []
    out = []
    for ligne in f.read_text(encoding="utf-8").splitlines():
        tk = ligne.split("#")[0].strip().upper()
        if tk:
            out.append(tk)
    return out


# --------------------------------------------------------------------------- web app
FICHIERS_APP = ["index.html", "sw.js", "manifest.webmanifest", "apple-touch-icon.png", "icon-192.png", "icon-512.png"]


DEVISES_FX = {"EURUSD=X": "USD", "EURJPY=X": "JPY"}   # pour convertir le portefeuille en euros


def fichier_hist(tk: str) -> str:
    return re.sub(r"[^A-Za-z0-9.\-]", "_", tk)


def ecrire_historiques(donnees: dict, dossier: Path, jours: int = 780, intraday: dict | None = None,
                       financiers: dict | None = None):
    """Un fichier par action (3 ans de bougies journalières + 5 jours en 15 min + données financières)."""
    intraday, financiers = intraday or {}, financiers or {}
    d = dossier / "hist"
    d.mkdir(parents=True, exist_ok=True)
    r = lambda x: round(float(x), 4 if abs(x) < 20 else 2)
    for tk, df in donnees.items():
        try:
            x = df.dropna(subset=["Open", "High", "Low", "Close"]).iloc[-jours:]
            obj = {"t": tk, "d": [str(i.date()) for i in x.index],
                   "o": [r(v) for v in x["Open"]], "h": [r(v) for v in x["High"]],
                   "l": [r(v) for v in x["Low"]], "c": [r(v) for v in x["Close"]],
                   "v": [int(v) if v == v else 0 for v in x["Volume"]]}
            z = intraday.get(tk)
            if z is not None and len(z):
                obj["i"] = {"d": [i.strftime("%Y-%m-%dT%H:%M") for i in z.index],
                            "o": [r(v) for v in z["Open"]], "h": [r(v) for v in z["High"]],
                            "l": [r(v) for v in z["Low"]], "c": [r(v) for v in z["Close"]],
                            "v": [int(v) if v == v else 0 for v in z["Volume"]]}
            if financiers.get(tk):
                obj["fin"] = financiers[tk]
            (d / f"{fichier_hist(tk)}.json").write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            print(f"  ! historique {tk} : {e}")


def ecrire_site(payload: dict, dossier: Path):
    """Web app iPhone : fichiers de l'app + data.json (+ version ordinateur).
    Les fichiers de l'app sont cherchés dans app/, ou à défaut à la racine du bot."""
    dossier.mkdir(parents=True, exist_ok=True)
    source = ICI / "app" if (ICI / "app" / "index.html").exists() else ICI
    manquants = [n for n in FICHIERS_APP if not (source / n).exists()]
    if "index.html" in manquants:
        raise SystemExit("ERREUR : index.html de l'app introuvable (ni dans app/, ni à la racine). Envoie-le sur GitHub.")
    if manquants:
        print(f"  ! Fichiers de l'app manquants (l'app marchera quand même) : {', '.join(manquants)}")
    for n in FICHIERS_APP:
        if (source / n).exists():
            shutil.copy2(source / n, dossier / n)
    # version téléphone plus légère : les graphiques sont chargés à la demande (dossier hist/)
    leger = {**payload, "opportunites": [{k: v for k, v in o.items() if k != "graph"} for o in payload["opportunites"]]}
    txt = json.dumps(nettoyer(leger), ensure_ascii=False, allow_nan=False, default=str, separators=(",", ":"))
    (dossier / "data.json").write_text(txt, encoding="utf-8")
    # version ordinateur = la même app, avec sa mise en page grand écran (onglets sur le côté)
    shutil.copy2(source / "index.html", dossier / "ordinateur.html")


def signal_actif(tk: str, classe: str, c: pd.Series, validation: dict | None) -> dict:
    """État de la stratégie de tendance de l'actif (règle validée par la recherche si possible)."""
    import strategies_actifs as sa
    pa = ((validation or {}).get("actifs") or {}).get("par_actif", {}).get(tk)
    if classe == "Crypto":
        regle = pa["regle"] if pa else "cassure"
    else:
        regle = "mm200"          # ETF : filtre de protection classique, affiché à titre indicatif
    etat = sa.etat_actuel(c, regle)
    st = {}
    if pa:
        st = {"regle": (pa.get("regles") or {}).get(regle, {}).get("valid"),
              "conserver": (pa.get("regles") or {}).get("conserver", {}).get("valid"),
              "depuis": pa.get("coupure")}
    valide = bool(pa and pa.get("plus_sur") and pa.get("regle") == regle)
    return {"regle": regle, "nom": sa.NOMS[regle], "description": sa.REGLES[regle], **etat,
            "valide": valide, "teste": bool(pa), "stats": st}


def mesures_actif(tk: str, info: dict, df: pd.DataFrame, validation: dict | None = None) -> dict | None:
    """Performances, tendance, indicateurs et signal d'un ETF ou d'une crypto."""
    from indicateurs import rsi
    d = df.dropna(subset=["Close"])
    if len(d) < 60:
        return None
    c = d["Close"]
    der, date_der = float(c.iloc[-1]), d.index[-1]
    perf = lambda jours: float(der / c.asof(date_der - pd.Timedelta(days=jours)) - 1) if len(c[c.index <= date_der - pd.Timedelta(days=jours)]) else None
    debut_annee = c[c.index < pd.Timestamp(date_der.year, 1, 1)]
    sma50, sma200 = c.rolling(50).mean().iloc[-1], c.rolling(200).mean().iloc[-1]
    crypto = info["marche"] == "Crypto"
    vol = float(c.pct_change().iloc[-30:].std() * np.sqrt(365 if crypto else 252))
    r14 = float(rsi(c, 14).iloc[-1])
    if sma200 == sma200 and der > sma200 and sma50 > sma200:
        tendance = "haussière"
    elif sma200 == sma200 and der < sma200 and sma50 < sma200:
        tendance = "baissière"
    else:
        tendance = "neutre"
    return {
        "ticker": tk, "nom": info["nom"], "marche": info["marche"], "type": "Crypto" if crypto else "ETF",
        "q": info.get("q"), "lg": info.get("lg", "fr"),
        "cours": round(der, 6 if der < 1 else 4), "date": str(date_der.date()),
        "var_jour": float(der / c.iloc[-2] - 1), "perf_1s": perf(7), "perf_1m": perf(30), "perf_3m": perf(91),
        "perf_1a": perf(365), "perf_ytd": float(der / debut_annee.iloc[-1] - 1) if len(debut_annee) else None,
        "rsi14": round(r14, 1), "tendance": tendance, "volatilite": vol,
        "ecart_plus_haut": float(der / c.iloc[-365:].max() - 1),
        "haut": round(float(d["High"].iloc[-1]), 6), "bas": round(float(d["Low"].iloc[-1]), 6),
        "sma5": round(float(c.iloc[-5:].mean()), 6),
        "cat": info.get("cat"), "sym": info.get("sym"),
        "signal": signal_actif(tk, "Crypto" if crypto else "ETF", c, validation),
        "spark": [round(float(v), 6) for v in c.iloc[-90:].iloc[::3]],
        "note": ("ETF américain, affiché pour le suivi : un particulier européen ne peut généralement pas "
                 "l'acheter (pas de document d'information clé). Des équivalents européens existent."
                 if info["marche"] == "ETF US" else None),
    }


# --------------------------------------------------------------------------- étape 1 : technique
def preparer(args) -> dict:
    """Cours + analyse technique de tout l'univers. Renvoie l'état réutilisé ensuite
    par les rafraîchissements de news (mode direct)."""
    debut = time.time()
    print(f"\n=== Scan complet du {datetime.now():%d/%m/%Y %H:%M} ===")
    print("1/3 Liste d'actions…")
    if args.demo:
        from univers import PARIS, US_SECOURS
        univers = {}
        if "paris" in args.marches:
            univers.update({k: {"nom": v, "marche": "Paris"} for k, v in PARIS.items()})
        if "us" in args.marches:
            univers.update({k: {"nom": v, "marche": "US"} for k, v in US_SECOURS.items()})
        import univers as U
        for cle, liste in (("allemagne", U.ALLEMAGNE), ("europe", U.EUROPE), ("japon", U.JAPON)):
            if cle in args.marches:
                univers.update({k: {"nom": v, "marche": MARCHES[cle]} for k, v in liste.items()})
    else:
        univers = construire_univers(args.marches)
    suivi = charger_suivi()
    for tk in suivi:
        if tk not in univers:
            univers[tk] = {"nom": tk, "marche": "Paris" if tk.endswith((".PA", ".AS")) else "US"}
    indices = [fd.INDICES[MARCHES[k]] for k in args.marches if MARCHES[k] in fd.INDICES]
    print(f"    {len(univers)} actions dont {len(suivi)} suivies")

    print("2/3 Cours…")
    actifs_def = {**ETF, **CRYPTO}
    tickers = list(univers) + indices + [t for t in actifs_def if t not in univers] + list(DEVISES_FX)
    if args.demo:
        donnees = donnees_demo(tickers)
    else:
        donnees = cache.charger_cours(tickers, lambda l, p: telecharger(l, p))
    ctx_marches = {}
    for m, idx in fd.INDICES.items():
        if idx in donnees and len(donnees[idx]) > 210:
            ctx_marches[m] = {"indice": fd.NOMS_INDICES[idx], **fd.contexte_indice(donnees[idx])}

    print("3/3 Analyse technique (toutes stratégies)…")
    candidats, trades, prix, radar = [], {}, {}, []
    regimes = {}
    for m, idx in fd.INDICES.items():
        if idx in donnees:
            ix = donnees[idx]["Close"].dropna()
            regimes[m] = ix > ix.rolling(200).mean()
    actifs = {"ETF": [], "Crypto": []}
    validation = charger_validation()
    for tk, df in donnees.items():
        if tk in indices:
            continue
        if tk in actifs_def and tk not in univers:
            try:
                a = mesures_actif(tk, actifs_def[tk], df, validation)
                if a:
                    actifs["Crypto" if a["marche"] == "Crypto" else "ETF"].append(a)
                    prix[tk] = [a["nom"], a["marche"], a["cours"], a["var_jour"], a["haut"], a["bas"], a["date"], a["sma5"],
                                a["perf_1s"]]
            except Exception as e:  # noqa: BLE001
                print(f"  ! {tk} ignoré : {e}")
            continue
        info = univers.get(tk, {"nom": tk, "marche": "?"})
        try:  # dernier cours de chaque action (pour « Mes positions » dans l'app)
            d = df.dropna(subset=["Close"])
            prix[tk] = [info["nom"], info["marche"], round(float(d["Close"].iloc[-1]), 4),
                        round(float(d["Close"].iloc[-1] / d["Close"].iloc[-2] - 1), 5),
                        round(float(d["High"].iloc[-1]), 4), round(float(d["Low"].iloc[-1]), 4),
                        str(d.index[-1].date()), round(float(d["Close"].iloc[-5:].mean()), 4),
                        round(float(d["Close"].iloc[-1] / d["Close"].iloc[-6] - 1), 5) if len(d) > 6 else None]
        except Exception:  # noqa: BLE001
            pass
        try:  # radar : mouvements des 5 dernières séances
            d = df.dropna(subset=["Close", "Open"]).iloc[-30:]
            if len(d) >= 21:
                prev = d["Close"].shift(1)
                vm = d["Volume"].iloc[-25:-5].mean() if len(d) >= 25 else d["Volume"].iloc[:-5].mean()
                cinq = d.iloc[-5:]
                valeur = float((d["Close"] * d["Volume"]).iloc[-20:].mean())
                radar.append({
                    "ticker": tk, "nom": info["nom"], "marche": info["marche"],
                    "cours": round(float(d["Close"].iloc[-1]), 4),
                    "var_jour": float(d["Close"].iloc[-1] / d["Close"].iloc[-2] - 1),
                    "var_5j": float(d["Close"].iloc[-1] / d["Close"].iloc[-6] - 1),
                    "var_10j": float(d["Close"].iloc[-1] / d["Close"].iloc[-11] - 1),
                    "gap_max": float((cinq["Open"] / prev.iloc[-5:] - 1).max()),
                    "vol_max": float(cinq["Volume"].max() / vm) if vm else None,
                    "liquide": valeur >= 5e6,
                })
        except Exception:  # noqa: BLE001
            pass

    # ---- écran de suivi (toutes les actions) ; fiches détaillées pour la liste de suivi
    try:
        tableau = ec.construire(donnees, {tk: v for tk, v in univers.items() if tk in donnees}, demo=args.demo,
                                 indices=fd.INDICES)
        print(f"    Écran de suivi : {len(tableau['lignes'])} actions ({round(time.time() - debut)} s)")
        from collections import Counter
        iset = tableau["cols"].index("set")
        print(f"    Setups swing : {dict(Counter(r[iset] or 'aucun' for r in tableau['lignes']))}")
        print("    Météo : " + ", ".join(f"{m} {v['meteo']['statut']}" for m, v in tableau["respiration"].items()))
        notif._MARCHES.update({tk: v["marche"] for tk, v in univers.items()})
    except Exception as e:  # noqa: BLE001
        print(f"  ! écran : {e}")
        tableau = None
    fiches = []
    for tk in suivi:
        if tk in donnees:
            f = fiche_neutre(tk, donnees[tk])
            if f:
                f.update(univers.get(tk, {"nom": tk, "marche": "?"}))
                fiches.append(f)
    for fiche in fiches:
        idx = fd.INDICES.get(fiche["marche"])
        fiche["suivi"] = True
        fiche["_rs"] = fd.force_relative(donnees[fiche["ticker"]], donnees[idx]) if idx in donnees else None
        candidats.append(fiche)

    liq = [r for r in radar if r["liquide"] and r["var_5j"] == r["var_5j"]]
    hausses = sorted(liq, key=lambda r: -r["var_5j"])[:20]
    baisses = sorted(liq, key=lambda r: r["var_5j"])[:15]
    hausses_j = sorted(liq, key=lambda r: -r["var_jour"])[:20]
    baisses_j = sorted(liq, key=lambda r: r["var_jour"])[:15]
    hausses_2s = sorted(liq, key=lambda r: -r["var_10j"])[:20]
    journal = jr.charger(None if args.demo else os.environ.get("APP_URL"))
    jr.mettre_a_jour(journal, donnees)
    return {
        "candidats": candidats, "ctx": ctx_marches, "global": stats_globales(trades), "ecran": tableau,
        "strategies": classement(trades, validation), "prix": prix,
        "radar": {"hausses": hausses, "baisses": baisses, "hausses_j": hausses_j, "baisses_j": baisses_j,
                  "hausses_2s": hausses_2s}, "actifs": actifs,
        "recherche_actifs": {k: v for k, v in ((validation or {}).get("actifs") or {}).items() if k in ("rotation", "date")}, "journal": journal, "donnees": donnees,
        "nb_analysees": len(donnees) - len(indices) - sum(len(v) for v in actifs.values()), "scan_le": datetime.now(),
    }


# --------------------------------------------------------------------------- étape 2 : news + score
def publier(etat: dict, args) -> Path:
    """News (toujours fraîches), fondamentaux (cache 12 h), score, verdict, dashboard."""
    debut = time.time()
    print(f"--- News et score ({datetime.now():%H:%M:%S}) ---")
    nw.reinitialiser_stats()
    rng = np.random.default_rng(int(time.time()) % 1000)
    candidats = [copy.deepcopy(f) for f in etat["candidats"]]

    flux, fil = {}, {}
    if not args.sans_news and not args.demo:
        flux = nw.flux_directs(args.marches)          # une seule fois pour tous les candidats

    def enrichir(f):
        if args.sans_news:
            return f, None, []
        if args.demo:
            return f, fond_demo(f["cours"], rng), news_demo(f["ticker"], f["nom"], rng)
        fond, arts = None, []
        try:
            fond = cache.fondamentaux(f["ticker"], fd.recuperer)
        except Exception as e:  # noqa: BLE001
            print(f"  ! Fondamentaux {f['ticker']} : {e}")
        try:
            arts = nw.news_action(f["ticker"], f["nom"], f["marche"], flux.get(f["marche"]))
        except Exception as e:  # noqa: BLE001
            print(f"  ! News {f['ticker']} : {e}")
        return f, fond, arts

    uniques = list({f["ticker"]: f for f in candidats}.values())   # une seule recherche par action
    deja = {f["ticker"] for f in uniques}
    radar = copy.deepcopy(etat.get("radar", {"hausses": [], "baisses": []}))
    for k in ("hausses_j", "baisses_j", "hausses_2s"):
        radar.setdefault(k, [])
    tous_radar = radar["hausses"] + radar["baisses"] + radar["hausses_j"] + radar["baisses_j"] + radar["hausses_2s"]
    radar_tk = list({r["ticker"]: r for r in tous_radar if r["ticker"] not in deja}.values())

    def news_seules(r):
        if args.sans_news:
            return r["ticker"], []
        if args.demo:
            return r["ticker"], news_demo(r["ticker"], r["nom"], rng)
        try:
            return r["ticker"], nw.news_action(r["ticker"], r["nom"], r["marche"], flux.get(r["marche"]))
        except Exception:  # noqa: BLE001
            return r["ticker"], []
    with ThreadPoolExecutor(1 if args.demo else 8) as ex:
        par_ticker = {f["ticker"]: (fond, arts) for f, fond, arts in ex.map(enrichir, uniques)}
    enrichis = [(f, *par_ticker[f["ticker"]]) for f in candidats]
    with ThreadPoolExecutor(1 if args.demo else 8) as ex:
        news_radar = dict(ex.map(news_seules, radar_tk))
    # ---- news des ETF et cryptos (une requête par thème, partagée entre actifs du même thème)
    actifs = copy.deepcopy(etat.get("actifs", {"ETF": [], "Crypto": []}))
    themes = {}
    for a in actifs["ETF"] + actifs["Crypto"]:
        if a.get("q"):
            themes.setdefault((a["q"], a["lg"]), []).append(a)

    def news_theme(cle):
        q, lg = cle
        if args.sans_news:
            return cle, []
        if args.demo:
            return cle, news_demo("", q, rng)
        try:
            return cle, nw.google_news(q, lg, jours=4, maxi=12)
        except Exception:  # noqa: BLE001
            return cle, []
    with ThreadPoolExecutor(1 if args.demo else 8) as ex:
        news_themes = dict(ex.map(news_theme, list(themes)))
    for cle, liste in themes.items():
        arts = news_themes.get(cle, [])
        nw.synthese(arts)
        for a in liste:
            a["news"] = [dict(x) for x in (nw.explications(arts, 3) or arts[:2])]

    analyses_radar = {}
    if ia.actif() and not args.demo:
        tete = radar["hausses"][:6] + radar["baisses"][:4] + radar["hausses_j"][:4] + radar["baisses_j"][:4]
        tous = {r["ticker"]: par_ticker.get(r["ticker"], (None, []))[1] or news_radar.get(r["ticker"], []) for r in tete}
        for a_list in tous.values():
            nw.synthese(a_list)   # calcule l'âge des articles
        pseudo = list({r["ticker"]: {**r, "statut": "radar"} for r in tete}.values())
        analyses_radar = ia.analyser(pseudo, tous, maxi=10)
    for r in tous_radar:
        if analyses_radar.get(r["ticker"], {}).get("explication"):
            r["explication_ia"] = analyses_radar[r["ticker"]]["explication"]
        arts = par_ticker.get(r["ticker"], (None, []))[1] or news_radar.get(r["ticker"], [])
        if arts:
            s_r = nw.synthese(arts)
            r["news"] = [dict(a) for a in nw.explications(arts, 3)] or [dict(a) for a in arts[:2]]
            r["etiquette"] = s_r["etiquette"]
    if not args.sans_news:
        if args.demo:
            fil = {m: news_demo("", n, rng) for m, n in (("Paris", "Le CAC 40"), ("US", "Wall Street"))
                   if m.lower() in args.marches}
        else:
            fil = nw.fil_marche(args.marches, flux)
            cache.enregistrer_fondamentaux({tk: fond for tk, (fond, _) in par_ticker.items()})
    nb_nouv = cache.marquer_nouveautes([a for _, a in par_ticker.values()] + list(fil.values()), nw._cle) \
        if not args.sans_news else 0

    syntheses = {tk: nw.synthese(arts) for tk, (_, arts) in par_ticker.items()} if not args.sans_news else {}
    analyses = {} if args.sans_news or args.demo else ia.analyser(candidats, {tk: a for tk, (_, a) in par_ticker.items()})
    resultats = []
    for f, fond, arts in enrichis:
        try:
            synth = dict(syntheses[f["ticker"]]) if f["ticker"] in syntheses else None
            if synth:
                synth["nb_nouveaux"] = sum(a.get("nouveau", False) for a in arts)
                a_ia = analyses.get(f["ticker"])
                synth["source"] = "mots-clés"
                if a_ia:  # l'analyse IA, plus fine, remplace celle par mots-clés
                    synth.update({"sentiment": a_ia["sentiment"], "grave": a_ia["grave"], "ia": a_ia, "source": "IA"})
                    if a_ia["grave"]:
                        synth["titre_grave"] = a_ia.get("explication") or a_ia.get("resume") or synth.get("titre_grave")
                    synth["etiquette"] = ("grave" if a_ia["grave"] else "positif" if a_ia["sentiment"] > 0.25
                                          else "negatif" if a_ia["sentiment"] < -0.25 else "neutre")
            f["fondamentaux"], f["news"], f["news_synthese"] = fond, [dict(a) for a in arts[:6]], synth
            ex = nw.explications(arts, 1)
            ia_ex = (synth or {}).get("ia", {}).get("explication") if synth else None
            f["explication"] = ia_ex or (f"{ex[0]['titre']} ({ex[0]['source']})" if ex else None)
            edge = rentabilite(etat["strategies"], f["strategie"], f["marche"])
            score.calculer(f, etat["ctx"].get(f["marche"]), f.pop("_rs", None), fond, synth, edge)
            resultats.append(f)
        except Exception as e:  # noqa: BLE001
            print(f"  ! {f['ticker']} ignoré au calcul du score : {type(e).__name__}: {e}")
    ordre = {"forte": 0, "opportunite": 1, "attendre": 2, "surveiller": 3, "eviter": 4, "neutre": 5}
    resultats.sort(key=lambda r: (ordre[r["verdict_code"]], -r["score"]))

    journal = etat["journal"]
    nb_j = jr.enregistrer(journal, resultats)
    if nb_j:
        print(f"  {nb_j} nouveau(x) signal(aux) ajouté(s) au suivi réel")
    jr.sauvegarder(journal)
    strategies = {sid: {**v, "reel": r} for (sid, v), r in
                  zip(etat["strategies"].items(), [jr.resume(journal)[k] for k in etat["strategies"]])}

    maintenant = datetime.now(timezone.utc)
    sources = []
    for nom, s in sorted(nw.STATS.items()):
        age = None
        if s["plus_recent"]:
            age = round((maintenant - datetime.fromisoformat(s["plus_recent"])).total_seconds() / 60)
        sources.append({"nom": nom, "ok": s["ok"], "echecs": s["echecs"], "articles": s["articles"],
                        "age_min": age, "erreur": s["erreur"]})

    liste_lundi = None
    if not args.sans_news:
        try:
            quand = datetime.fromisoformat(args.maintenant).replace(tzinfo=ld.PARIS) if args.maintenant else None
            liste_lundi = ld.construire(etat["prix"], etat["donnees"], resultats, flux, args.demo, quand)
            if liste_lundi:
                print(f"  Liste du lundi ({liste_lundi['mode']}) : {len(liste_lundi['hausses'])} à la hausse, "
                      f"{len(liste_lundi['baisses'])} à la baisse")
        except Exception as e:  # noqa: BLE001
            print(f"  ! liste du lundi : {e}")

    a_la_une, veille_par, nouveaux = [], {}, []
    if not args.sans_news:
        try:
            a_la_une = une.construire(flux, args.demo)
            print(f"  À la une : {len(a_la_une)} sujets ({sum(x['important'] for x in a_la_une)} importants)")
        except Exception as e:  # noqa: BLE001
            print(f"  ! fil à la une : {e}")
        try:
            tks = [t for t in veille.liste(None if args.demo else os.environ.get("NTFY_TOPIC"), charger_suivi()) if t in etat["prix"]]
            noms = {t: (etat["prix"][t][0], etat["prix"][t][1]) for t in tks}
            if args.demo:
                veille_par = {t: news_demo(t, noms[t][0], rng)[:4] for t in tks}
            else:
                veille_par, nouveaux = veille.collecter(tks, noms)
        except Exception as e:  # noqa: BLE001
            print(f"  ! veille de ta liste : {e}")

    payload = {
        "une": a_la_une, "veille": veille_par,
        "opportunites": resultats, "global": etat["global"], "marches": etat["ctx"], "fil": fil,
        "poids": score.POIDS, "sources": sources, "strategies": strategies, "prix": etat["prix"],
        "fx": {c: round(float(etat["donnees"][t]["Close"].dropna().iloc[-1]), 5) for t, c in DEVISES_FX.items() if t in etat["donnees"]},
        "devises": DEVISES, "radar": radar, "lundi": liste_lundi, "ecran": etat.get("ecran"), "actifs": actifs, "recherche_actifs": etat.get("recherche_actifs"),
        "journal": [e for e in journal if e["statut"] in ("en_attente", "en_cours")][-60:]
                   + [e for e in journal if e["statut"] not in ("en_attente", "en_cours")][-40:],
        "meta": {
            "genere_le": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "genere_iso": datetime.now(timezone.utc).isoformat(),
            "scan_le": etat["scan_le"].strftime("%H:%M"),
            "news_le": datetime.now().strftime("%H:%M:%S"),
            "nb_analysees": etat["nb_analysees"], "nb_nouvelles": nb_nouv,
            "marches": args.marches, "demo": args.demo, "live": args.live,
            "news_min": args.news_min if args.live else 0, "avec_news": not args.sans_news,
        },
    }
    sortie = Path(args.sortie)
    ecrire_dashboard(payload, sortie)
    ecrire_csv(resultats, sortie.with_name("opportunites.csv"))
    if args.site:
        ecrire_site(payload, Path(args.site))
        if args.demo:
            intra = intraday_demo(etat["donnees"])
        elif args.sans_intraday:
            intra = {}
        else:
            try:
                intra = telecharger_intraday(list(etat["donnees"]))
            except Exception as e:  # noqa: BLE001
                print(f"  ! intraday indisponible : {e}")
                intra = {}
        actions = [t for t, v in etat["prix"].items() if v[1] in MARCHES.values() or v[1] in ("Paris", "US", "Allemagne", "Europe", "Japon")]
        try:
            fin = fi.completer(actions, demo=args.demo)
        except Exception as e:  # noqa: BLE001
            print(f"  ! données financières : {e}")
            fin = {}
        ecrire_historiques(etat["donnees"], Path(args.site), intraday=intra, financiers=fin)
        (Path(args.site) / "journal.json").write_text(
            json.dumps(nettoyer({"entrees": journal}), ensure_ascii=False), encoding="utf-8")
    if not args.demo and not args.maintenant:   # pas de notification pendant un test à date simulée
        n = notif.notifier(resultats, nw._cle, os.environ.get("APP_URL"), actifs["ETF"] + actifs["Crypto"], liste_lundi,
                            None, strategies, etat.get("ecran"), radar, nouveaux)
        if n:
            print(f"  {n} notification(s) envoyée(s) sur l'iPhone")

    print("  Stratégies retenues (tournoi 2011-2026, frais compris) :")
    for sid, st in strategies.items():
        for m, v in st.get("validation", {}).items():
            a, r_ = v.get("valid") or {}, (v.get("reference") or {}).get("valid") or {}
            if a.get("cagr") is not None:
                print(f"    {st['nom']:<34} {m:<9} 2019-2026 : {a['cagr'] * 100:5.1f} %/an, pire baisse {a['max_dd'] * 100:5.1f} % "
                      f"(référence {r_.get('cagr', 0) * 100:5.1f} %/an, {r_.get('max_dd', 0) * 100:5.1f} %)"
                      + ("  ← validée" if v.get("validee") else ""))
    for r in resultats[:12]:
        print(f"  {r['score']:>3}/100  {r['ticker']:<9} {r['nom'][:24]:<24} {r['strategie']:<9} {r['verdict']}")
    ko = [s["nom"] for s in sources if s["ok"] == 0]
    print(f"  {sum(s['articles'] for s in sources)} articles collectés · {nb_nouv} nouveaux"
          + (f" · sources sans réponse : {', '.join(ko)}" if ko else ""))
    print(f"Tableau de bord : {sortie}  ({round(time.time() - debut)} s)")
    return sortie


# --------------------------------------------------------------------------- diagnostic
def verifier(args):
    """Teste chaque source depuis ta connexion et affiche la fraîcheur des news."""
    print("Vérification des sources (quelques secondes)…\n")
    nw.reinitialiser_stats()
    ok_cours = {}
    for tk in ("MC.PA", "AAPL", "^FCHI"):
        t0 = time.time()
        try:
            df = telecharger([tk], "5d")
            der = df[tk].index[-1].date() if tk in df else None
            ok_cours[tk] = (der is not None, f"dernière séance {der}" if der else "aucune donnée", time.time() - t0)
        except Exception as e:  # noqa: BLE001
            ok_cours[tk] = (False, str(e)[:80], time.time() - t0)
    try:
        f = fd.recuperer("MC.PA")
        ok_fond = (f.get("consensus") is not None or f.get("per") is not None, f"PER {f.get('per')}, consensus {f.get('consensus')}")
    except Exception as e:  # noqa: BLE001
        ok_fond = (False, str(e)[:80])
    nw.flux_directs(["paris", "us"])
    nw.news_action("MC.PA", "LVMH", "Paris")
    nw.news_action("AAPL", "Apple", "US")

    print("COURS (Yahoo Finance)")
    for tk, (ok, txt, d) in ok_cours.items():
        print(f"  {'OK ' if ok else 'ÉCHEC'}  {tk:<7} {txt}  ({d:.1f} s)")
    print(f"\nFONDAMENTAUX\n  {'OK ' if ok_fond[0] else 'ÉCHEC'}  LVMH : {ok_fond[1]}")
    print("\nNEWS                              statut   articles   news la plus récente")
    maintenant = datetime.now(timezone.utc)
    for nom, s in sorted(nw.STATS.items()):
        if s["plus_recent"]:
            m = (maintenant - datetime.fromisoformat(s["plus_recent"])).total_seconds() / 60
            age = f"il y a {m:.0f} min" if m < 120 else f"il y a {m / 60:.1f} h"
        else:
            age = "–"
        statut = "OK" if s["ok"] and not s["echecs"] else "partiel" if s["ok"] else "ÉCHEC"
        print(f"  {nom:<32} {statut:<8} {s['articles']:>6}     {age}"
              + (f"\n      → {s['erreur']}" if statut != "OK" and s["erreur"] else ""))
    if "FINNHUB_API_KEY" not in os.environ:
        print("\n  (Finnhub non activé : clé gratuite sur finnhub.io, puis variable FINNHUB_API_KEY)")
    print("\nUne source en ÉCHEC est ignorée sans bloquer le bot. Tu peux retirer ou remplacer\n"
          "son adresse dans FLUX_DIRECTS en haut de news.py.")


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Scanner d'opportunités « rebond sur survente »")
    ap.add_argument("--marches", nargs="+", default=list(MARCHES), choices=list(MARCHES))
    ap.add_argument("--demo", action="store_true", help="données simulées, sans internet")
    ap.add_argument("--maintenant", help="test : date et heure de Paris simulées, ex. 2026-12-07T08:00")
    ap.add_argument("--sans-intraday", action="store_true", help="sans bougies de 15 min (graphiques 1J / 1S)")
    ap.add_argument("--sans-news", action="store_true", help="sans news ni fondamentaux (plus rapide)")
    ap.add_argument("--live", type=int, default=0, metavar="MIN",
                    help="mode direct : scan complet (cours + technique) toutes les MIN minutes")
    ap.add_argument("--news-min", type=int, default=3, metavar="MIN",
                    help="en mode direct, rafraîchit les news toutes les MIN minutes (défaut 3)")
    ap.add_argument("--verifier", action="store_true", help="teste les sources de données et de news")
    ap.add_argument("--sortie", default=str(ICI / "dashboard.html"))
    ap.add_argument("--site", metavar="DOSSIER", help="génère aussi la web app iPhone dans ce dossier")
    ap.add_argument("--pas-ouvrir", action="store_true", help="ne pas ouvrir le navigateur")
    args = ap.parse_args()

    if args.verifier:
        return verifier(args)

    etat = preparer(args)
    sortie = publier(etat, args)
    if not args.pas_ouvrir:
        webbrowser.open(sortie.resolve().as_uri())
    if not args.live:
        return
    prochain_scan = time.time() + args.live * 60
    print(f"\nMode direct : news toutes les {args.news_min} min, scan complet toutes les {args.live} min."
          " Ctrl+C pour arrêter.")
    try:
        while True:
            time.sleep(max(min(args.news_min * 60, prochain_scan - time.time()), 5))
            if time.time() >= prochain_scan:
                etat = preparer(args)
                prochain_scan = time.time() + args.live * 60
            publier(etat, args)
    except KeyboardInterrupt:
        print("\nArrêt du mode direct.")


if __name__ == "__main__":
    sys.exit(main())
