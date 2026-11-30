"""Stratégie « rebond sur survente » (swing, quelques jours à 2 semaines).

Idée : dans une action en tendance haussière de fond (au-dessus de sa moyenne
mobile 200 jours), un repli brutal qui pousse le RSI en zone de survente et le
cours sous la bande de Bollinger basse est souvent suivi d'un retour vers la
moyenne 20 jours. On attend une bougie de retournement pour confirmer.

Tous les réglages sont dans PARAMS : modifie-les ici.
"""
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

from indicateurs import ajouter_indicateurs


@dataclass
class Parametres:
    rsi14_max: float = 35.0          # survente si RSI14 < 35 ...
    rsi2_max: float = 10.0           # ... ou RSI2 < 10
    pctb_max: float = 0.10           # et cours sous / tout près de la bande de Bollinger basse
    fenetre_setup: int = 3           # la survente doit dater de 3 séances max
    exiger_tendance: bool = True     # cours > MM200 obligatoire pour un signal « confirmé »
    liquidite_min: float = 5e6       # valeur échangée moyenne 20 j minimale (€ ou $)
    stop_atr: float = 1.5            # stop = entrée - 1,5 x ATR
    objectif_atr_min: float = 1.0    # objectif = MM20, mais au moins entrée + 1 x ATR
    duree_max: int = 10              # sortie forcée après 10 séances (backtest)
    chute_alerte: float = -0.08      # alerte si baisse > 8 % en une séance (news ?)


PARAMS = Parametres()


def calculer_signaux(df: pd.DataFrame, p: Parametres = PARAMS) -> pd.DataFrame:
    df = ajouter_indicateurs(df)
    survente = (df["RSI14"] < p.rsi14_max) | (df["RSI2"] < p.rsi2_max)
    df["Setup"] = survente & (df["PctB"] < p.pctb_max)
    df["Setup_recent"] = df["Setup"].astype(int).rolling(p.fenetre_setup, min_periods=1).max().astype(bool)
    df["Confirmation"] = (df["Close"] > df["Close"].shift(1)) & (df["Close"] > df["Open"])
    df["Tendance"] = df["Close"] > df["SMA200"]
    df["Liquide"] = df["Valeur_echangee20"] >= p.liquidite_min
    sig = df["Setup_recent"] & df["Confirmation"] & df["Liquide"]
    if p.exiger_tendance:
        sig &= df["Tendance"]
    df["Signal"] = sig
    return df


def niveaux(close: float, atr: float, sma20: float, p: Parametres = PARAMS):
    stop = close - p.stop_atr * atr
    objectif = max(sma20, close + p.objectif_atr_min * atr)
    risque = close - stop
    rr = (objectif - close) / risque if risque > 0 else np.nan
    return stop, objectif, rr


def backtest(df: pd.DataFrame, p: Parametres = PARAMS) -> list[dict]:
    """Rejoue chaque signal passé : achat à l'ouverture suivante, sortie au stop,
    à l'objectif ou après `duree_max` séances. Un seul trade à la fois."""
    trades = []
    o, h, l, c = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    atr_, sma20 = df["ATR14"].to_numpy(), df["SMA20"].to_numpy()
    signaux = np.flatnonzero(df["Signal"].to_numpy())
    libre_a_partir_de = 0
    n = len(df)
    for i in signaux:
        if i < libre_a_partir_de or i + 1 >= n or np.isnan(atr_[i]):
            continue
        entree = o[i + 1]
        stop = entree - p.stop_atr * atr_[i]
        objectif = max(sma20[i], entree + p.objectif_atr_min * atr_[i])
        resultat, sortie, j_fin = None, None, None
        for j in range(i + 1, min(i + 1 + p.duree_max, n)):
            if l[j] <= stop:  # hypothèse prudente : le stop passe avant l'objectif
                resultat, sortie, j_fin = "stop", min(stop, o[j]), j
                break
            if h[j] >= objectif:
                resultat, sortie, j_fin = "objectif", max(objectif, o[j]), j
                break
        if resultat is None:
            j_fin = min(i + p.duree_max, n - 1)
            if j_fin == n - 1 and i + p.duree_max > n - 1:
                break  # trade encore ouvert aujourd'hui : on ne le compte pas
            resultat, sortie = "temps", c[j_fin]
        trades.append(
            {
                "date": str(df.index[i].date()),
                "resultat": resultat,
                "rendement": sortie / entree - 1,
                "duree": int(j_fin - i),
            }
        )
        libre_a_partir_de = j_fin + 1
    return trades


def stats_trades(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0, "taux_reussite": None, "rendement_moyen": None, "duree_moy": None}
    r = np.array([t["rendement"] for t in trades])
    return {
        "n": len(trades),
        "taux_reussite": float((r > 0).mean()),
        "rendement_moyen": float(r.mean()),
        "duree_moy": float(np.mean([t["duree"] for t in trades])),
    }


def _clip01(x):
    return float(min(max(x, 0.0), 1.0)) if x == x else 0.0


def analyser(ticker: str, df: pd.DataFrame, p: Parametres = PARAMS, forcer: bool = False) -> dict | None:
    """forcer=True : renvoie la fiche même sans signal (actions suivies)."""
    """Analyse une action et renvoie sa fiche (ou None si rien à signaler)."""
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < 220:
        return None
    df = calculer_signaux(df, p)
    d = df.iloc[-1]
    recent = df.iloc[-p.fenetre_setup:]

    confirme = bool(d["Signal"])
    en_formation = bool(d["Setup"]) and not bool(d["Confirmation"]) and bool(d["Liquide"])
    if not (confirme or en_formation or forcer):
        return None

    stop, objectif, rr = niveaux(d["Close"], d["ATR14"], d["SMA20"], p)
    hist = stats_trades(backtest(df, p))

    var_jour = d["Close"] / df["Close"].iloc[-2] - 1
    pire_seance = float(df["Close"].pct_change().iloc[-5:].min())
    alertes = []
    if pire_seance < p.chute_alerte:
        alertes.append(f"Chute brutale récente ({pire_seance*100:.1f} % en une séance) : vérifier la cause")
    if not d["Tendance"]:
        alertes.append("Sous la moyenne 200 jours : tendance de fond baissière")
    if d["Vol_ratio"] < 0.7:
        alertes.append("Volume faible aujourd'hui")
    if hist["n"] < 3:
        alertes.append("Peu d'historique de signaux sur cette action")

    graph = df.iloc[-130:]
    serie = lambda col: [None if pd.isna(v) else round(float(v), 4) for v in graph[col]]

    return {
        "ticker": ticker,
        "statut": "confirme" if confirme else "formation" if en_formation else "aucun",
        "technique": {
            "rsi14_min": float(recent["RSI14"].min()),
            "pctb_min": float(recent["PctB"].min()),
            "tendance": bool(d["Tendance"]),
            "mm50_sup_mm200": bool(d["SMA50"] > d["SMA200"]),
            "confirmation": bool(d["Confirmation"]),
            "vol_ratio": float(d["Vol_ratio"]),
            "vol_max_repli": float(df["Vol_ratio"].iloc[-p.fenetre_setup - 2:].max()),
            "pire_seance": pire_seance,
        },
        "date": str(df.index[-1].date()),
        "cours": round(float(d["Close"]), 4),
        "var_jour": float(var_jour),
        "rsi14": round(float(d["RSI14"]), 1),
        "rsi2": round(float(d["RSI2"]), 1),
        "pctb": round(float(d["PctB"]), 2),
        "ecart_mm200": float(d["Close"] / d["SMA200"] - 1),
        "ecart_plus_haut": float(d["Close"] / d["Plus_haut_52s"] - 1),
        "vol_ratio": round(float(d["Vol_ratio"]), 2),
        "atr_pct": float(d["ATR14"] / d["Close"]),
        "stop": round(float(stop), 4),
        "objectif": round(float(objectif), 4),
        "rr": None if rr != rr else round(float(rr), 2),
        "historique": hist,
        "alertes": alertes,
        "graph": {
            "dates": [str(x.date()) for x in graph.index],
            "close": serie("Close"), "sma20": serie("SMA20"), "sma200": serie("SMA200"),
            "bb_haut": serie("BB_haut"), "bb_bas": serie("BB_bas"), "rsi14": serie("RSI14"),
            "setup": [bool(x) for x in graph["Setup"]],
        },
    }


def backtest_global(trades_par_ticker: dict[str, list[dict]]) -> dict:
    tous = [t for ts in trades_par_ticker.values() for t in ts]
    s = stats_trades(tous)
    if tous:
        r = np.array([t["rendement"] for t in tous])
        gains, pertes = r[r > 0], r[r <= 0]
        s["gain_moyen"] = float(gains.mean()) if len(gains) else 0.0
        s["perte_moyenne"] = float(pertes.mean()) if len(pertes) else 0.0
        s["par_sortie"] = {k: sum(t["resultat"] == k for t in tous) for k in ("objectif", "stop", "temps")}
    s["parametres"] = asdict(PARAMS)
    return s
