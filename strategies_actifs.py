"""Stratégies pour les ETF et les cryptos (moyen terme, objectif : limiter les grosses chutes).

Deux familles, utilisées à l'identique par le laboratoire (recherche_actifs.py) et par le bot :
  - signaux par actif : être investi seulement quand une règle de tendance est vérifiée,
    sinon rester en liquidités (filtre MM200, MM100, MM50, croisement MM50/MM200, cassure 20/10) ;
  - rotation : à intervalle régulier, ne garder que le ou les actifs les plus forts d'un panier,
    à condition que leur tendance soit positive, sinon liquidités.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FRAIS = {"ETF": 0.0015, "Crypto": 0.0025}      # coût d'un ordre (courtage + écart), par changement de position
ANNEE = {"ETF": 252, "Crypto": 365}

REGLES = {
    "mm200": "Investi quand le cours est au-dessus de sa moyenne 200 jours",
    "mm100": "Investi quand le cours est au-dessus de sa moyenne 100 jours",
    "mm50": "Investi quand le cours est au-dessus de sa moyenne 50 jours",
    "croisement": "Investi quand la moyenne 50 jours est au-dessus de la moyenne 200 jours",
    "cassure": "Achat quand le cours dépasse son plus haut de 20 jours, vente sous son plus bas de 10 jours",
}
NOMS = {"mm200": "Filtre MM200", "mm100": "Filtre MM100", "mm50": "Filtre MM50",
        "croisement": "Croisement MM50/MM200", "cassure": "Cassure 20/10 jours", "conserver": "Conserver"}


def position(close: pd.Series, regle: str) -> pd.Series:
    """1 = investi, 0 = liquidités, décidé à la clôture du jour (appliqué le lendemain)."""
    c = close
    if regle in ("mm200", "mm100", "mm50"):
        n = int(regle[2:])
        return (c > c.rolling(n).mean()).astype(float).where(c.rolling(n).mean().notna(), 0.0)
    if regle == "croisement":
        m50, m200 = c.rolling(50).mean(), c.rolling(200).mean()
        return (m50 > m200).astype(float).where(m200.notna(), 0.0)
    if regle == "cassure":
        haut, bas = c.rolling(20).max().shift(1), c.rolling(10).min().shift(1)
        pos, etat = [], 0.0
        for v, h, b in zip(c.to_numpy(), haut.to_numpy(), bas.to_numpy()):
            if etat == 0 and h == h and v > h:
                etat = 1.0
            elif etat == 1 and b == b and v < b:
                etat = 0.0
            pos.append(etat)
        return pd.Series(pos, index=c.index)
    return pd.Series(1.0, index=c.index)           # conserver


def rendements(close: pd.Series, pos: pd.Series, frais: float) -> pd.Series:
    r = close.pct_change().fillna(0)
    p = pos.shift(1).fillna(0)
    return p * r - p.diff().abs().fillna(0) * frais


def stats(r: pd.Series, annee: int, pos: pd.Series | None = None) -> dict:
    r = r.dropna()
    if len(r) < annee // 2:
        return {"jours": len(r)}
    cum = (1 + r).cumprod()
    ans = len(r) / annee
    cagr = cum.iloc[-1] ** (1 / ans) - 1
    vol = r.std() * np.sqrt(annee)
    dd = float((cum / cum.cummax() - 1).min())
    out = {"jours": len(r), "cagr": float(cagr), "vol": float(vol),
           "sharpe": float(r.mean() * annee / vol) if vol else None, "max_dd": dd}
    if pos is not None:
        p = pos.reindex(r.index).fillna(0)
        out["expo"] = float(p.mean())
        out["changements_an"] = float(p.diff().abs().sum() / ans)
    return out


def etat_actuel(close: pd.Series, regle: str) -> dict:
    """Position du jour et date du dernier changement."""
    p = position(close.dropna(), regle)
    if not len(p):
        return {}
    actuel = int(p.iloc[-1])
    chg = p.diff().fillna(0)
    idx = chg[chg != 0].index
    depuis = str(idx[-1].date()) if len(idx) else None
    prix_chg = float(close.loc[idx[-1]]) if len(idx) else None
    return {"investi": bool(actuel), "depuis": depuis, "prix_depuis": prix_chg,
            "change_aujourdhui": bool(len(idx) and idx[-1] == p.index[-1])}


# ----------------------------------------------------------------------------- rotation
def dates_rebalancement(index: pd.DatetimeIndex, frequence: str) -> list:
    s = pd.Series(index, index=index)
    cle = index.to_period("M") if frequence == "mois" else index.to_period("W")
    return list(s.groupby(cle).max().values)


def rotation(closes: pd.DataFrame, look: int = 126, n: int = 1, frequence: str = "mois",
             filtre: int | None = 200, frais: float = 0.0015):
    """Renvoie (rendements quotidiens, historique des choix {date: [tickers]})."""
    rets = closes.pct_change().fillna(0)
    mom = closes / closes.shift(look) - 1
    tend = closes > closes.rolling(filtre).mean() if filtre else pd.DataFrame(True, index=closes.index, columns=closes.columns)
    reb = set(pd.DatetimeIndex(dates_rebalancement(closes.index, frequence)))
    poids = pd.Series(0.0, index=closes.columns)
    out, choix = [], {}
    for t in closes.index:
        r = float((poids * rets.loc[t]).sum())
        if t in reb:
            m = mom.loc[t][tend.loc[t] & (mom.loc[t] > 0)].dropna()
            sel = list(m.nlargest(n).index)
            nouveaux = pd.Series(0.0, index=closes.columns)
            if sel:
                nouveaux[sel] = 1.0 / n
            r -= float((nouveaux - poids).abs().sum()) * frais
            poids = nouveaux
            choix[str(t.date())] = sel
        elif poids.sum() > 0:   # les poids dérivent avec les cours (la part en liquidités ne bouge pas)
            liquide = 1 - poids.sum()
            v = poids * (1 + rets.loc[t])
            poids = v / (liquide + v.sum())
        out.append((t, r))
    return pd.Series(dict(out)).sort_index(), choix
