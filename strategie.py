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
SEUIL_VALIDATION = 0.001     # gain moyen minimal par trade (après frais) sur CHAQUE période : marge de sécurité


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
    sortie = "Vente au stop, à l'objectif ou à la durée maximale."
    duree_max = 10
    sortie_mm5 = False   # True : sortie à la clôture dès que le cours repasse au-dessus de la MM5
    sortie_sous_mm10 = False  # True : sortie à la clôture dès que le cours passe sous sa MM10 (suivi de tendance)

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
                "style": self.style, "duree_max": self.duree_max, "sortie": self.sortie, "sortie_mm5": self.sortie_mm5,
                "sortie_sous_mm10": self.sortie_sous_mm10}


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


# ----------------------------------------------------------------------------- repli court RSI 2
class Rsi2(Strategie):
    id, nom, style = "rsi2", "Repli court (RSI 2)", "Retour à la moyenne, très court terme"
    court = "Achète 1 à 3 jours de baisse dans une action solide, revend au premier rebond."
    description = ("Validée par la recherche sur 15 ans (réglée sur 2011-2018, vérifiée sur 2019-2026). "
                   "Conditions : marché en tendance haussière (indice au-dessus de sa MM200), action au-dessus "
                   "de sa MM200 et en hausse sur 12 mois, et RSI 2 jours sous 5 (baisse courte et brutale). "
                   "On achète à l'ouverture suivante et on revend dès que le cours repasse au-dessus de sa "
                   "moyenne 5 jours. Gains petits mais fréquents : très sensible aux frais de courtage.")
    sortie = ("Vendre à la clôture dès que le cours repasse au-dessus de sa moyenne 5 jours ; "
              "stop de protection à −3 ATR ; au plus tard après 10 séances.")
    duree_max = 10
    sortie_mm5 = True

    def signaux(self, df):
        mom = df["Close"] / df["Close"].shift(252) - 1
        base = (df["Close"] > df["SMA200"]) & (mom > 0) & df["Regime"] & (df["Valeur_echangee20"] >= LIQUIDITE_MIN)
        df["Mom12"] = mom
        df["Setup"] = base & (df["RSI2"] < 5)
        df["Signal"] = df["Setup"]
        df["Formation"] = base & (df["RSI2"] >= 5) & (df["RSI2"] < 15)
        return df

    def niveaux(self, d):
        sma5 = d.get("SMA5", np.nan)
        return d["Close"] - 3 * d["ATR14"], max(sma5 if sma5 == sma5 else d["Close"], d["Close"] + 0.5 * d["ATR14"])

    def technique(self, df):
        d = df.iloc[-1]
        return {
            "Intensité du repli": (c01((10 - d["RSI2"]) / 10), 15),
            "Force sur 12 mois": (c01(d["Mom12"] / 0.3), 10),
            "Tendance de fond": ((0.5 if d["Close"] > d["SMA200"] else 0) + (0.5 if d["SMA50"] > d["SMA200"] else 0), 10),
            "Volatilité modérée": (1 - c01((d["ATR14"] / d["Close"] - 0.015) / 0.03), 5),
        }

    def pourquoi(self, df):
        d = df.iloc[-1]
        out = [f"RSI 2 jours à {d['RSI2']:.0f} (" + ("sous 5 : repli court et brutal" if d["RSI2"] < 5 else "proche du seuil de 5") + ")",
               f"Action en hausse de {d['Mom12'] * 100:.0f} % sur 12 mois, au-dessus de sa MM200",
               "Marché en tendance haussière (indice au-dessus de sa MM200)" if d["Regime"] else "Marché sous sa MM200"]
        return out


# ----------------------------------------------------------------------------- gap sur résultats
class Gap(Strategie):
    id, nom, style = "gap", "Gap sur résultats", "Dérive post-annonce (momentum)"
    court = "Achète le lendemain d'un bond sur très fort volume (résultats, annonce), pour la suite du mouvement."
    description = ("Après une très bonne surprise (résultats, relèvement des prévisions…), une action ouvre en "
                   "forte hausse sur un volume exceptionnel et tient son gain dans la journée. Les études montrent "
                   "que ces actions ont tendance à continuer de monter pendant plusieurs semaines (« dérive "
                   "post-annonce »). On achète à l'ouverture du lendemain ; si le cours revient sous le plus bas "
                   "du jour du bond, l'annonce est « digérée » et on sort.")
    def __init__(self, seuil=0.05, vol=3.0, duree=20, sortie_mm10=False, tendance=False, ident="gap"):
        self.seuil, self.vol, self.duree_max, self.sortie_sous_mm10, self.tendance = seuil, vol, duree, sortie_mm10, tendance
        self.id = ident
        self.sortie = (f"Stop sous le plus bas du jour du bond ; sortie dès que le cours clôture sous sa moyenne "
                       f"10 jours, au plus tard après {duree} séances." if sortie_mm10 else
                       f"Stop sous le plus bas du jour du bond ; sortie après {duree} séances.")

    def signaux(self, df):
        prev = df["Close"].shift(1)
        rng = (df["High"] - df["Low"]).replace(0, np.nan)
        gap = (df["Open"] / prev - 1 >= self.seuil) & (df["Close"] / prev - 1 >= self.seuil)
        tient = (df["Close"] - df["Low"]) / rng >= 0.5
        cond = gap & tient & (df["Vol_ratio"] >= self.vol) & (df["Valeur_echangee20"] >= LIQUIDITE_MIN)
        if self.tendance:
            cond &= df["Close"] > df["SMA200"]
        df["Setup"] = cond
        df["Signal"] = cond
        # bond des 5 séances précédentes, cours toujours au-dessus du plus bas du jour du bond
        bas_bond = df["Low"].where(cond).ffill(limit=5)
        recent = cond.shift(1, fill_value=False).astype(int).rolling(5, min_periods=1).max().astype(bool)
        df["Formation"] = recent & ~cond & (df["Close"] > bas_bond)
        return df

    def niveaux(self, d):
        stop = min(d["Low"] - 0.5 * d["ATR14"], d["Close"] - d["ATR14"])
        return stop, d["Close"] + 3 * d["ATR14"]

    def technique(self, df):
        if not df["Signal"].iloc[-1] and df["Setup"].iloc[-6:].any():
            df = df.iloc[: int(np.flatnonzero(df["Setup"].to_numpy())[-1]) + 1]   # note du jour du bond
        d = df.iloc[-1]
        prev = df["Close"].iloc[-2]
        rng = (d["High"] - d["Low"]) or np.nan
        return {
            "Ampleur du bond": (c01((d["Close"] / prev - 1) / 0.15), 15),
            "Volume exceptionnel": (c01((d["Vol_ratio"] - 2) / 6), 10),
            "Tenue dans la journée": (c01((d["Close"] - d["Low"]) / rng), 10),
            "Tendance de fond": ((0.5 if d["Close"] > d["SMA200"] else 0) + (0.5 if d["SMA50"] > d["SMA200"] else 0), 5),
        }

    def pourquoi(self, df):
        d = df.iloc[-1]
        prev = df["Close"].iloc[-2]
        if not d["Signal"]:
            i = int(np.flatnonzero(df["Setup"].to_numpy())[-1])
            b, p0 = df.iloc[i], df["Close"].iloc[i - 1]
            return [f"Bond de {(b['Close'] / p0 - 1) * 100:+.1f} % le {df.index[i].strftime('%d/%m')} sur volume ×{b['Vol_ratio']:.1f}",
                    f"Le signal d'achat était à l'ouverture suivante ; cours depuis : {(d['Close'] / b['Close'] - 1) * 100:+.1f} %",
                    "Toujours au-dessus du plus bas du jour du bond : la dynamique tient"]
        return [f"Bond de {(d['Close'] / prev - 1) * 100:+.1f} % (ouverture {(d['Open'] / prev - 1) * 100:+.1f} %)",
                f"Volume ×{d['Vol_ratio']:.1f} par rapport à la moyenne",
                "Le cours a tenu son gain dans la séance (clôture dans la moitié haute)"]


STRATEGIES: dict[str, Strategie] = {s.id: s for s in (Gap(), Rsi2(), Rebond(), Cassure(), Pullback())}


# ----------------------------------------------------------------------------- backtest
def backtest(df: pd.DataFrame, strat: Strategie) -> list[dict]:
    """df doit contenir les indicateurs et les colonnes de signaux de la stratégie."""
    trades = []
    o, h, l, c = (df[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    sma5 = df["Close"].rolling(5).mean().to_numpy()
    sma10 = df["Close"].rolling(10).mean().to_numpy()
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
            if strat.sortie_mm5:
                if c[j] > sma5[j]:
                    resultat, sortie, j_fin = "objectif", c[j], j
                    break
            elif strat.sortie_sous_mm10:
                if j > i + 1 and c[j] < sma10[j]:
                    resultat, sortie, j_fin = "objectif" if c[j] > entree else "temps", c[j], j
                    break
            elif h[j] >= objectif:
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
def analyser_action(ticker: str, df: pd.DataFrame, forcer: bool = False, regime: pd.Series | None = None):
    """Analyse une action avec toutes les stratégies.
    Renvoie (fiches, trades_par_strategie). `forcer` : fiche neutre si aucune stratégie ne réagit."""
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < 220:
        return [], {}
    base = ajouter_indicateurs(df)
    base["SMA5"] = base["Close"].rolling(5).mean()
    base["Regime"] = (regime.reindex(base.index, method="ffill").fillna(False).astype(bool)
                      if regime is not None else True)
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
        "sortie": strat.sortie,
        "sortie_mm5": strat.sortie_mm5,
        "sortie_sous_mm10": strat.sortie_sous_mm10,
        "sma5": None if pd.isna(d.get("SMA5", np.nan)) else round(float(d["SMA5"]), 4),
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
def classement(trades: dict[tuple[str, str], list[dict]], validation: dict | None = None) -> dict:
    """Statistiques par stratégie et par marché, et recommandation.

    Avec les résultats de la recherche (recherche_resultats.json, règles exactes sur ~15 ans) :
    une stratégie est validée sur un marché si elle gagne au moins SEUIL_VALIDATION par trade
    après frais à la fois sur l'entraînement (2011-2018) et sur la validation (2019 → aujourd'hui),
    avec au moins 100 trades en validation ; on recommande la plus rentable en validation.
    Sans ces résultats : règle de repli sur le backtest des 3 dernières années."""
    marches = sorted({m for _, m in trades})
    val = (validation or {}).get("bot", {})
    out = {sid: {**s.infos(), "marches": {}, "validation": {}, "recommandee": [],
                 "date_validation": (validation or {}).get("date")} for sid, s in STRATEGIES.items()}
    for m in marches:
        meilleure, score_m = None, 0.0
        for sid in STRATEGIES:
            st = stats_trades(trades.get((sid, m), []))
            out[sid]["marches"][m] = st
            v = val.get(sid, {}).get(m)
            if v:
                out[sid]["validation"][m] = v
                tr, va = v.get("train", {}), v.get("valid", {})
                ok = (va.get("n", 0) >= 100 and (va.get("moy") or 0) >= SEUIL_VALIDATION
                      and (tr.get("moy") or 0) >= SEUIL_VALIDATION)
                crit = va.get("moy") or 0
            elif not val:
                ok = st["n"] >= MIN_TRADES_RECO and (st["rendement_moyen"] or 0) > 0
                crit = st.get("rendement_par_jour") or 0
            else:
                ok, crit = False, 0
            if ok and crit > score_m:
                meilleure, score_m = sid, crit
        if meilleure:
            out[meilleure]["recommandee"].append(m)
    return out


def rentabilite(classe: dict, sid: str, marche: str) -> dict | None:
    """{"n", "rendement_moyen"} de référence pour juger une stratégie sur un marché :
    la validation longue si elle existe, sinon le backtest 3 ans."""
    s = classe.get(sid, {})
    vv = s.get("validation", {}).get(marche, {})
    v, t = vv.get("valid"), vv.get("train", {})
    if v and v.get("n"):
        validee = (v["n"] >= 100 and (v.get("moy") or 0) >= SEUIL_VALIDATION
                   and (t.get("moy") or 0) >= SEUIL_VALIDATION)
        return {"n": v["n"], "rendement_moyen": v.get("moy"), "source": "validation 2019-2026", "validee": validee}
    b = s.get("marches", {}).get(marche)
    if b and b.get("n"):
        return {"n": b["n"], "rendement_moyen": b.get("rendement_moyen"), "source": "backtest 3 ans"}
    return None


def stats_globales(trades: dict[tuple[str, str], list[dict]]) -> dict:
    s = stats_trades([t for ts in trades.values() for t in ts])
    s["frais"] = FRAIS_ALLER_RETOUR
    return s
