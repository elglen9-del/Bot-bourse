"""Indicateurs techniques calculés à partir d'un DataFrame OHLCV journalier.

Colonnes attendues : Open, High, Low, Close, Volume (index = dates).
"""
import numpy as np
import pandas as pd


def rsi(close: pd.Series, periode: int = 14) -> pd.Series:
    """RSI de Wilder."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    perte = -delta.clip(upper=0)
    moy_gain = gain.ewm(alpha=1 / periode, min_periods=periode, adjust=False).mean()
    moy_perte = perte.ewm(alpha=1 / periode, min_periods=periode, adjust=False).mean()
    rs = moy_gain / moy_perte.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.fillna(100.0).where(moy_gain.notna())


def atr(df: pd.DataFrame, periode: int = 14) -> pd.Series:
    """Average True Range (Wilder)."""
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / periode, min_periods=periode, adjust=False).mean()


def ajouter_indicateurs(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    c = df["Close"]
    df["SMA20"] = c.rolling(20).mean()
    df["SMA50"] = c.rolling(50).mean()
    df["SMA200"] = c.rolling(200).mean()
    ecart = c.rolling(20).std(ddof=0)
    df["BB_haut"] = df["SMA20"] + 2 * ecart
    df["BB_bas"] = df["SMA20"] - 2 * ecart
    largeur = (df["BB_haut"] - df["BB_bas"]).replace(0, np.nan)
    df["PctB"] = (c - df["BB_bas"]) / largeur
    df["RSI14"] = rsi(c, 14)
    df["RSI2"] = rsi(c, 2)
    df["ATR14"] = atr(df, 14)
    df["Vol_moy20"] = df["Volume"].rolling(20).mean()
    df["Vol_ratio"] = df["Volume"] / df["Vol_moy20"].replace(0, np.nan)
    df["Plus_haut_52s"] = df["High"].rolling(252, min_periods=60).max()
    df["Valeur_echangee20"] = (c * df["Volume"]).rolling(20).mean()
    df["Plus_haut_55"] = df["High"].rolling(55).max().shift(1)   # plus haut des 55 séances précédentes
    df["Plus_haut_20"] = df["High"].rolling(20).max().shift(1)
    df["Plus_bas_5"] = df["Low"].rolling(5).min()
    df["Pente_SMA50"] = df["SMA50"] / df["SMA50"].shift(10) - 1
    return df
