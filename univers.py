"""Listes d'actions à scanner (tickers au format Yahoo Finance).

Paris : suffixe .PA. Les listes sont modifiables librement : un ticker
inconnu ou délisté est simplement ignoré au moment du scan.
"""
import io

import pandas as pd
import requests

PARIS = {
    # CAC 40 et grandes valeurs
    "AC.PA": "Accor", "AI.PA": "Air Liquide", "AIR.PA": "Airbus", "MT.AS": "ArcelorMittal",
    "CS.PA": "AXA", "BNP.PA": "BNP Paribas", "EN.PA": "Bouygues", "BVI.PA": "Bureau Veritas",
    "CAP.PA": "Capgemini", "CA.PA": "Carrefour", "ACA.PA": "Crédit Agricole", "BN.PA": "Danone",
    "DSY.PA": "Dassault Systèmes", "EDEN.PA": "Edenred", "ENGI.PA": "Engie",
    "EL.PA": "EssilorLuxottica", "ERF.PA": "Eurofins Scientific", "RMS.PA": "Hermès",
    "KER.PA": "Kering", "OR.PA": "L'Oréal", "LR.PA": "Legrand", "MC.PA": "LVMH",
    "ML.PA": "Michelin", "ORA.PA": "Orange", "RI.PA": "Pernod Ricard", "PUB.PA": "Publicis",
    "RNO.PA": "Renault", "SAF.PA": "Safran", "SGO.PA": "Saint-Gobain", "SAN.PA": "Sanofi",
    "SU.PA": "Schneider Electric", "GLE.PA": "Société Générale", "STLAP.PA": "Stellantis",
    "STMPA.PA": "STMicroelectronics", "TEP.PA": "Teleperformance", "HO.PA": "Thales",
    "TTE.PA": "TotalEnergies", "URW.PA": "Unibail-Rodamco-Westfield", "VIE.PA": "Veolia",
    "DG.PA": "Vinci",
    # Autres valeurs du SBF 120
    "ALO.PA": "Alstom", "AF.PA": "Air France-KLM", "AMUN.PA": "Amundi", "AKE.PA": "Arkema",
    "BIM.PA": "bioMérieux", "BOL.PA": "Bolloré", "COFA.PA": "Coface", "DIM.PA": "Sartorius Stedim",
    "FGR.PA": "Eiffage", "ELIS.PA": "Elis", "RF.PA": "Eurazeo", "FR.PA": "Valeo",
    "GET.PA": "Getlink", "GTT.PA": "GTT", "IPN.PA": "Ipsen", "NK.PA": "Imerys",
    "NEX.PA": "Nexans", "OVH.PA": "OVHcloud", "RXL.PA": "Rexel", "SCR.PA": "SCOR",
    "SPIE.PA": "Spie", "SOI.PA": "Soitec", "SW.PA": "Sodexo", "TFI.PA": "TF1",
    "UBI.PA": "Ubisoft", "VK.PA": "Vallourec", "VIV.PA": "Vivendi", "AYV.PA": "Ayvens",
    "ERA.PA": "Eramet", "SK.PA": "SEB", "FDJ.PA": "FDJ United", "COV.PA": "Covivio",
    "LI.PA": "Klépierre", "GFC.PA": "Gecina", "DBG.PA": "Derichebourg", "TRI.PA": "Trigano",
    "VIRP.PA": "Virbac", "IPS.PA": "Ipsos", "RCO.PA": "Rémy Cointreau", "WLN.PA": "Worldline",
    "EXENS.PA": "Exosens", "CARM.PA": "Carmila", "MERY.PA": "Mercialys", "SESG.PA": "SES",
}

# Secours si la liste S&P 500 ne peut pas être téléchargée
US_SECOURS = {
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia", "AMZN": "Amazon", "GOOGL": "Alphabet",
    "META": "Meta", "TSLA": "Tesla", "AVGO": "Broadcom", "JPM": "JPMorgan Chase", "V": "Visa",
    "MA": "Mastercard", "UNH": "UnitedHealth", "XOM": "Exxon Mobil", "JNJ": "Johnson & Johnson",
    "PG": "Procter & Gamble", "HD": "Home Depot", "COST": "Costco", "ABBV": "AbbVie",
    "LLY": "Eli Lilly", "MRK": "Merck", "PEP": "PepsiCo", "KO": "Coca-Cola", "ADBE": "Adobe",
    "CRM": "Salesforce", "NFLX": "Netflix", "AMD": "AMD", "INTC": "Intel", "ORCL": "Oracle",
    "CSCO": "Cisco", "QCOM": "Qualcomm", "TXN": "Texas Instruments", "NKE": "Nike",
    "DIS": "Disney", "MCD": "McDonald's", "WMT": "Walmart", "BAC": "Bank of America",
    "GS": "Goldman Sachs", "CAT": "Caterpillar", "BA": "Boeing", "GE": "GE Aerospace",
    "UBER": "Uber", "PYPL": "PayPal", "SBUX": "Starbucks", "PFE": "Pfizer", "TMO": "Thermo Fisher",
}

_UA = {"User-Agent": "Mozilla/5.0 (bot-bourse scanner)"}


def _wiki_table(url: str, col_ticker: str, col_nom: str) -> dict:
    html = requests.get(url, headers=_UA, timeout=20).text
    alt_tk = [col_ticker, "Ticker", "Symbol", "Ticker symbol"]
    alt_nom = [col_nom, "Company", "Security", "Company name"]
    for t in pd.read_html(io.StringIO(html)):
        ck = next((c for c in alt_tk if c in t.columns), None)
        cn = next((c for c in alt_nom if c in t.columns), None)
        if ck and cn and len(t) > 50:
            col_ticker, col_nom = ck, cn
            return {
                str(tk).replace(".", "-").strip(): str(nom).strip()
                for tk, nom in zip(t[col_ticker], t[col_nom])
            }
    raise ValueError("table introuvable")


def sp500() -> dict:
    try:
        return _wiki_table("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", "Symbol", "Security")
    except Exception as e:  # noqa: BLE001
        print(f"  ! Liste S&P 500 indisponible ({e}) : liste de secours utilisée")
        return dict(US_SECOURS)


def nasdaq100() -> dict:
    try:
        return _wiki_table("https://en.wikipedia.org/wiki/Nasdaq-100", "Ticker", "Company")
    except Exception as e:  # noqa: BLE001
        print(f"  ! Liste Nasdaq-100 indisponible ({e})")
        return {}


def construire_univers(marches: list[str]) -> dict[str, dict]:
    """Renvoie {ticker: {"nom": ..., "marche": "Paris" | "US"}}."""
    univers = {}
    if "paris" in marches:
        for tk, nom in PARIS.items():
            univers[tk] = {"nom": nom, "marche": "Paris"}
    if "us" in marches:
        us = sp500()
        us.update({k: v for k, v in nasdaq100().items() if k not in us})
        for tk, nom in us.items():
            univers[tk] = {"nom": nom, "marche": "US"}
    return univers
