"""Stratégies de swing trading (quelques jours à quelques semaines), données journalières.

Trois familles complémentaires :
  - rebond   : retour à la moyenne après une survente, dans une tendance haussière ;
  - cassure  : momentum, le cours franchit son plus haut de 55 séances avec du volume ;
  - pullback : repli modéré jusqu'à la moyenne 20 jours dans une tendance forte, puis reprise.

Chaque stratégie définit : quand le signal est « en formation » (Setup), quand il est
confirmé (Signal), ses niveaux de stop / objectif, sa durée maximale et sa note technique.
Le backtest est le même pour toutes : achat à l'ouverture suivante, sortie au stop, à
l'objectif ou à la durée maximale, frais déduits, un seul trade à la fois par action.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from indicateurs import ajouter_indicateurs

FRAIS_ALLER_RETOUR = 0.003   # 0,3 % par trade (courtage + écart achat/vente), déduit de chaque trade
LIQUIDITE_MIN = 5e6          # valeur échangée moyenne 20 j minimale (€ ou $)
CHUTE_ALERTE = -0.08         # alerte si baisse > 8 % en une séance
MIN_TRADES_RECO = 30         # nombre minimal de trades backtestés pour recommander une stratégie


def c01(x) -> float:
    if x is None or x != x:
        return 0.0
    return float(min(max(x, 0.0), 1.0))


def _confirmation(df):
    return (df["Close"] > df["Close"].shift(1)) & (df["Close"] > df["Open"])


def _recent(serie: pd.Series, n: int) -> pd.Series:
    return serie.astype(int).rolling(n, min_periods=1).max().astype(bool)


class Strategie:
    id = nom = court = description = style = ""
    duree_max = 10

    def signaux(self, df: pd.DataFrame) -> pd.DataFrame:
        raise NotImplementedError

    def niveaux(self, d: pd.Series) -> tuple[float, float]:
        raise NotImplementedError

    def technique(self, df: pd.DataFrame) -> dict:
        """{critère: (valeur 0-1, poids)} ; la somme des poids vaut 40."""
        raise NotImplementedError

    def pourquoi(self, df: pd.DataFrame) -> list[str]:
        return []

    def infos(self) -> dict:
        return {"id": self.id, "nom": self.nom, "court": self.court, "description": self.description,
                "style": self.style, "duree_max": self.duree_max}


# ----------------------------------------------------------------------------- rebond
class Rebond(Strategie):
    id, nom, style = "rebond", "Rebond sur survente", "Retour à la moyenne"
    court = "Achète un repli excessif dans une action en tendance haussière."
    description = ("L'action est au-dessus de sa moyenne 200 jours mais vient de chuter fortement : "
                   "RSI en survente et cours sous la bande de Bollinger basse. Le signal est confirmé "
                   "par une bougie de retournement. Objectif : le retour vers la moyenne 20 jours.")
    duree_max = 10

    def signaux(self, df):
        survente = (df["RSI14"] < 35) | (df["RSI2"] < 10)
        df["Setup"] = survente & (df["PctB"] < 0.10)
        df["Signal"] = (_recent(df["Setup"], 3) & _confirmation(df) & (df["Close"] > df["SMA200"])
                        & (df["Valeur_echangee20"] >= LIQUIDITE_MIN))
        df["Formation"] = df["Setup"] & ~_confirmation(df)
        return df

    def niveaux(self, d):
        return d["Close"] - 1.5 * d["ATR14"], max(d["SMA20"], d["Close"] + d["ATR14"])

    def technique(self, df):
        d, r = df.iloc[-1], df.iloc[-3:]
        conf = bool(_confirmation(df).iloc[-1])
        return {
            "Profondeur de la survente": (0.5 * c01((40 - r["RSI14"].min()) / 20) + 0.5 * c01((0.2 - r["PctB"].min()) / 0.4), 15),
            "Tendance de fond": ((0.6 if d["Close"] > d["SMA200"] else 0) + (0.4 if d["SMA50"] > d["SMA200"] else 0), 10),
            "Retournement": ((0.8 if conf else 0) + (0.2 if conf and d["Vol_ratio"] >= 1.2 else 0), 10),
            "Volume de capitulation": (c01(df["Vol_ratio"].iloc[-5:].max() - 1.0), 5),
        }

    def pourquoi(self, df):
        d, r = df.iloc[-1], df.iloc[-3:]
        out = [f"RSI 14 descendu à {r['RSI14'].min():.0f} (survente sous 35)"]
        if r["PctB"].min() < 0.1:
            out.append("Cours passé sous la bande de Bollinger basse")
        out.append("Au-dessus de la moyenne 200 jours" if d["Close"] > d["SMA200"] else "Sous la moyenne 200 jours")
        out.append("Bougie de retournement aujourd'hui" if _confirmation(df).iloc[-1] else "Pas encore de bougie de retournement")
        return out


# ----------------------------------------------------------------------------- cassure
class Cassure(Strategie):
    id, nom, style = "cassure", "Cassure de plus haut", "Momentum"
    court = "Achète une action qui franchit son plus haut de 3 mois avec du volume."
    description = ("L'action, en tendance haussière (MM50 au-dessus de la MM200), clôture au-dessus de "
                   "son plus haut des 55 dernières séances avec un volume au moins 1,3 fois supérieur à "
                   "la normale. Les acheteurs prennent le dessus : on vise une poursuite du mouvement.")
    duree_max = 20

    def signaux(self, df):
        tendance = (df["Close"] > df["SMA50"]) & (df["SMA50"] > df["SMA200"])
        etendu = (df["Close"] - df["SMA20"]) / df["ATR14"] > 4
        df["Setup"] = tendance & (df["Close"] >= 0.97 * df["Plus_haut_55"]) & (df["Close"] <= df["Plus_haut_55"])
        df["Signal"] = (tendance & (df["Close"] > df["Plus_haut_55"]) & (df["Vol_ratio"] >= 1.3)
                        & (df["Close"] > df["Open"]) & ~etendu & (df["Valeur_echangee20"] >= LIQUIDITE_MIN))
        df["Formation"] = df["Setup"]
        return df

    def niveaux(self, d):
        return d["Close"] - 2 * d["ATR14"], d["Close"] + 3 * d["ATR14"]

    def technique(self, df):
        d = df.iloc[-1]
        atr = d["ATR14"] or np.nan
        return {
            "Force de la cassure": (c01((d["Close"] - d["Plus_haut_55"]) / atr), 10),
            "Volume": (c01((d["Vol_ratio"] - 1) / 1.5), 15),
            "Tendance": ((0.4 if d["Close"] > d["SMA200"] else 0) + (0.3 if d["SMA50"] > d["SMA200"] else 0)
                         + (0.3 if d["Pente_SMA50"] > 0 else 0), 10),
            "Pas trop étendue": (1 - c01(((d["Close"] - d["SMA20"]) / atr - 1) / 3), 5),
        }

    def pourquoi(self, df):
        d = df.iloc[-1]
        if d["Close"] > d["Plus_haut_55"]:
            out = [f"Clôture au-dessus du plus haut de 55 séances ({d['Plus_haut_55']:.2f})"]
        else:
            out = [f"À {(1 - d['Close'] / d['Plus_haut_55']) * 100:.1f} % de son plus haut de 55 séances ({d['Plus_haut_55']:.2f})"]
        out.append(f"Volume ×{d['Vol_ratio']:.1f} par rapport à la moyenne")
        out.append("Tendance haussière : MM50 au-dessus de la MM200" if d["SMA50"] > d["SMA200"] else "Tendance de fond fragile")
        return out


# ----------------------------------------------------------------------------- pull-back
class Pullback(Strategie):
    id, nom, style = "pullback", "Pull-back en tendance", "Suivi de tendance"
    court = "Achète un repli modéré vers la moyenne 20 jours dans une tendance forte."
    description = ("L'action est en tendance haussière nette (MM20 > MM50 > MM200, MM50 en hausse). "
                   "Elle revient toucher sa moyenne 20 jours sans casser la MM50, avec un RSI modéré, "
                   "puis repart à la hausse. On achète la reprise, objectif : le dernier plus haut.")
    duree_max = 15

    def _tendance(self, df):
        return ((df["SMA20"] > df["SMA50"]) & (df["SMA50"] > df["SMA200"]) & (df["Pente_SMA50"] > 0)
                & (df["Close"] > df["SMA200"]))

    def signaux(self, df):
        touche = (df["Low"] <= df["SMA20"] * 1.01) & (df["Close"] >= df["SMA50"] * 0.98)
        df["Setup"] = self._tendance(df) & touche & (df["RSI14"] < 55) & (df["RSI14"] > 35)
        df["Signal"] = (_recent(df["Setup"], 3) & _confirmation(df) & self._tendance(df)
                        & (df["Valeur_echangee20"] >= LIQUIDITE_MIN))
        df["Formation"] = df["Setup"] & ~_confirmation(df)
        return df

    def niveaux(self, d):
        stop = min(d["Plus_bas_5"] - 0.5 * d["ATR14"], d["Close"] - d["ATR14"])
        return stop, max(d["Plus_haut_20"], d["Close"] + 1.5 * d["ATR14"])

    def technique(self, df):
        d, r = df.iloc[-1], df.iloc[-3:]
        conf = bool(_confirmation(df).iloc[-1])
        ordre = d["SMA20"] > d["SMA50"] > d["SMA200"]
        touche = bool((r["Low"] <= r["SMA20"] * 1.01).any())
        return {
            "Force de la tendance": ((0.5 if ordre else 0) + 0.5 * c01(d["Pente_SMA50"] / 0.05), 15),
            "Qualité du repli": ((0.5 if touche else 0) + 0.5 * c01(1 - abs(r["RSI14"].min() - 45) / 15), 10),
            "Reprise": ((0.8 if conf else 0) + (0.2 if conf and d["Vol_ratio"] >= 1.1 else 0), 10),
            "Repli sur volume calme": (c01((1.3 - df["Vol_ratio"].iloc[-4:-1].mean()) / 0.6), 5),
        }

    def pourquoi(self, df):
        d, r = df.iloc[-1], df.iloc[-3:]
        out = ["Tendance haussière : MM20 > MM50 > MM200" if d["SMA20"] > d["SMA50"] > d["SMA200"] else "Tendance haussière à confirmer"]
        out.append("Repli jusqu'à la moyenne 20 jours, MM50 préservée")
        out.append(f"RSI 14 à {r['RSI14'].min():.0f} : repli modéré, pas de panique")
        out.append("Reprise à la hausse aujourd'hui" if _confirmation(df).iloc[-1] else "Pas encore de reprise")
        return out


STRATEGIES: dict[str, Strategie] = {s.id: s for s in (Rebond(), Cassure(), Pullback())}


# ----------------------------------------------------------------------------- backtest
def backtest(df: pd.DataFrame, strat: Strategie) -> list[dict]:
    """df doit contenir les indicateurs et les colonnes de signaux de la stratégie."""
    trades = []
    o, h, l, c = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    signaux = np.flatnonzero(df["Signal"].fillna(False).to_numpy())
    libre, n = 0, len(df)
    for i in signaux:
        if i < libre or i + 1 >= n:
            continue
        stop0, obj0 = strat.niveaux(df.iloc[i])
        if not (stop0 == stop0 and obj0 == obj0) or stop0 >= c[i]:
            continue
        entree = o[i + 1]
        decal = entree - c[i]                     # on garde les distances calculées à la clôture
        stop, objectif = stop0 + decal, obj0 + decal
        resultat = sortie = j_fin = None
        for j in range(i + 1, min(i + 1 + strat.duree_max, n)):
            if l[j] <= stop:                      # prudence : le stop passe avant l'objectif
                resultat, sortie, j_fin = "stop", min(stop, o[j]), j
                break
            if h[j] >= objectif:
                resultat, sortie, j_fin = "objectif", max(objectif, o[j]), j
                break
        if resultat is None:
            if i + strat.duree_max > n - 1:
                break                             # trade encore ouvert : non compté
            j_fin = i + strat.duree_max
            resultat, sortie = "temps", c[j_fin]
        trades.append({"date": str(df.index[i].date()), "resultat": resultat,
                       "rendement": sortie / entree - 1 - FRAIS_ALLER_RETOUR, "duree": int(j_fin - i)})
        libre = j_fin + 1
    return trades


def stats_trades(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0, "taux_reussite": None, "rendement_moyen": None, "duree_moy": None}
    r = np.array([t["rendement"] for t in trades])
    gains, pertes = r[r > 0], r[r <= 0]
    duree = float(np.mean([t["duree"] for t in trades]))
    return {
        "n": len(trades),
        "taux_reussite": float((r > 0).mean()),
        "rendement_moyen": float(r.mean()),
        "rendement_median": float(np.median(r)),
        "gain_moyen": float(gains.mean()) if len(gains) else 0.0,
        "perte_moyenne": float(pertes.mean()) if len(pertes) else 0.0,
        "facteur_profit": float(gains.sum() / -pertes.sum()) if len(pertes) and pertes.sum() < 0 else None,
        "duree_moy": duree,
        "rendement_par_jour": float(r.mean() / max(duree, 1)),
        "par_sortie": {k: sum(t["resultat"] == k for t in trades) for k in ("objectif", "stop", "temps")},
    }


# ----------------------------------------------------------------------------- analyse
def analyser_action(ticker: str, df: pd.DataFrame, forcer: bool = False):
    """Analyse une action avec toutes les stratégies.
    Renvoie (fiches, trades_par_strategie). `forcer` : fiche neutre si aucune stratégie ne réagit."""
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < 220:
        return [], {}
    base = ajouter_indicateurs(df)
    fiches, trades = [], {}
    for sid, strat in STRATEGIES.items():
        d_s = strat.signaux(base.copy())
        trades[sid] = backtest(d_s, strat)
        d = d_s.iloc[-1]
        confirme, formation = bool(d["Signal"]), bool(d["Formation"]) and bool(d["Valeur_echangee20"] >= LIQUIDITE_MIN)
        if confirme or formation:
            fiches.append(_fiche(ticker, d_s, strat, "confirme" if confirme else "formation", trades[sid]))
    if forcer and not fiches:
        strat = STRATEGIES["rebond"]
        fiches.append(_fiche(ticker, strat.signaux(base.copy()), strat, "aucun", trades["rebond"]))
    return fiches, trades


def _fiche(ticker, df, strat: Strategie, statut, trades) -> dict:
    d = df.iloc[-1]
    stop, objectif = strat.niveaux(d)
    risque = d["Close"] - stop
    rr = (objectif - d["Close"]) / risque if risque > 0 else None
    hist = stats_trades(trades)
    pire = float(df["Close"].pct_change().iloc[-5:].min())
    alertes = []
    if pire < CHUTE_ALERTE:
        alertes.append(f"Chute brutale récente ({pire * 100:.1f} % en une séance) : vérifier la cause")
    if d["Close"] < d["SMA200"]:
        alertes.append("Sous la moyenne 200 jours : tendance de fond baissière")
    if d["Vol_ratio"] < 0.7:
        alertes.append("Volume faible aujourd'hui")
    if hist["n"] < 3:
        alertes.append("Peu d'historique de signaux de cette stratégie sur cette action")
    g = df.iloc[-130:]
    serie = lambda col: [None if pd.isna(v) else round(float(v), 4) for v in g[col]]
    return {
        "id": f"{ticker}~{strat.id}",
        "ticker": ticker,
        "strategie": strat.id,
        "statut": statut,
        "technique_parts": {k: [round(v, 3), p] for k, (v, p) in strat.technique(df).items()},
        "pourquoi": strat.pourquoi(df),
        "date": str(df.index[-1].date()),
        "cours": round(float(d["Close"]), 4),
        "var_jour": float(d["Close"] / df["Close"].iloc[-2] - 1),
        "rsi14": round(float(d["RSI14"]), 1),
        "rsi2": round(float(d["RSI2"]), 1),
        "pctb": round(float(d["PctB"]), 2),
        "ecart_mm200": float(d["Close"] / d["SMA200"] - 1),
        "vol_ratio": round(float(d["Vol_ratio"]), 2),
        "atr_pct": float(d["ATR14"] / d["Close"]),
        "stop": round(float(stop), 4),
        "objectif": round(float(objectif), 4),
        "rr": None if rr is None or rr != rr else round(float(rr), 2),
        "duree_max": strat.duree_max,
        "historique": hist,
        "alertes": alertes,
        "graph": {
            "dates": [str(x.date()) for x in g.index],
            "close": serie("Close"), "sma20": serie("SMA20"), "sma200": serie("SMA200"),
            "bb_haut": serie("BB_haut"), "bb_bas": serie("BB_bas"), "rsi14": serie("RSI14"),
            "setup": [bool(x) for x in g["Setup"].fillna(False)],
        },
    }


# ----------------------------------------------------------------------------- classement
def classement(trades: dict[tuple[str, str], list[dict]]) -> dict:
    """trades[(strategie, marché)] → statistiques et recommandation par marché.

    Règle de recommandation : parmi les stratégies avec au moins MIN_TRADES_RECO trades
    et un rendement moyen positif après frais, celle qui rapporte le plus par jour
    d'immobilisation (on compare des stratégies de durées différentes)."""
    marches = sorted({m for _, m in trades})
    out = {sid: {**s.infos(), "marches": {}, "recommandee": []} for sid, s in STRATEGIES.items()}
    for m in marches:
        meilleure, val = None, 0.0
        for sid in STRATEGIES:
            st = stats_trades(trades.get((sid, m), []))
            out[sid]["marches"][m] = st
            if st["n"] >= MIN_TRADES_RECO and st["rendement_moyen"] > 0 and st["rendement_par_jour"] > val:
                meilleure, val = sid, st["rendement_par_jour"]
        if meilleure:
            out[meilleure]["recommandee"].append(m)
    return out


def stats_globales(trades: dict[tuple[str, str], list[dict]]) -> dict:
    s = stats_trades([t for ts in trades.values() for t in ts])
    s["frais"] = FRAIS_ALLER_RETOUR
    return s
