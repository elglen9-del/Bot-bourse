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

ALLEMAGNE = {  # DAX 40
    "SAP.DE": "SAP", "SIE.DE": "Siemens", "ALV.DE": "Allianz", "DTE.DE": "Deutsche Telekom",
    "MBG.DE": "Mercedes-Benz", "BMW.DE": "BMW", "BAS.DE": "BASF", "BAYN.DE": "Bayer",
    "MUV2.DE": "Munich Re", "IFX.DE": "Infineon", "DBK.DE": "Deutsche Bank", "ADS.DE": "Adidas",
    "DHL.DE": "DHL Group", "RWE.DE": "RWE", "EOAN.DE": "E.ON", "VOW3.DE": "Volkswagen",
    "HEN3.DE": "Henkel", "MRK.DE": "Merck KGaA", "BEI.DE": "Beiersdorf", "CBK.DE": "Commerzbank",
    "DB1.DE": "Deutsche Börse", "FRE.DE": "Fresenius", "HNR1.DE": "Hannover Re", "MTX.DE": "MTU Aero Engines",
    "P911.DE": "Porsche", "PAH3.DE": "Porsche SE", "RHM.DE": "Rheinmetall", "SHL.DE": "Siemens Healthineers",
    "SY1.DE": "Symrise", "VNA.DE": "Vonovia", "ZAL.DE": "Zalando", "CON.DE": "Continental",
    "ENR.DE": "Siemens Energy", "HEI.DE": "Heidelberg Materials", "DTG.DE": "Daimler Truck",
    "BNR.DE": "Brenntag", "SRT3.DE": "Sartorius", "QIA.DE": "Qiagen", "G1A.DE": "GEA Group", "FME.DE": "Fresenius Medical Care",
}

EUROPE = {  # grandes valeurs de la zone euro hors France et Allemagne
    "ASML.AS": "ASML", "INGA.AS": "ING", "AD.AS": "Ahold Delhaize", "PHIA.AS": "Philips",
    "ADYEN.AS": "Adyen", "PRX.AS": "Prosus", "WKL.AS": "Wolters Kluwer", "HEIA.AS": "Heineken",
    "ISP.MI": "Intesa Sanpaolo", "UCG.MI": "UniCredit", "ENEL.MI": "Enel", "ENI.MI": "Eni",
    "RACE.MI": "Ferrari", "G.MI": "Generali", "SAN.MC": "Banco Santander", "IBE.MC": "Iberdrola",
    "ITX.MC": "Inditex", "BBVA.MC": "BBVA", "NOKIA.HE": "Nokia", "NDA-FI.HE": "Nordea",
    "KBC.BR": "KBC", "ABI.BR": "AB InBev", "UCB.BR": "UCB", "KNEBV.HE": "Kone",
}

JAPON = {  # grandes valeurs de la Bourse de Tokyo
    "7203.T": "Toyota", "6758.T": "Sony", "9984.T": "SoftBank Group", "8306.T": "Mitsubishi UFJ",
    "6861.T": "Keyence", "9432.T": "NTT", "8035.T": "Tokyo Electron", "6098.T": "Recruit",
    "4063.T": "Shin-Etsu Chemical", "9983.T": "Fast Retailing", "7974.T": "Nintendo",
    "8058.T": "Mitsubishi Corp", "8001.T": "Itochu", "8031.T": "Mitsui & Co", "6501.T": "Hitachi",
    "4502.T": "Takeda", "6367.T": "Daikin", "7267.T": "Honda", "8316.T": "Sumitomo Mitsui FG",
    "8411.T": "Mizuho", "6902.T": "Denso", "4568.T": "Daiichi Sankyo", "6954.T": "Fanuc",
    "7741.T": "Hoya", "4519.T": "Chugai Pharma", "6273.T": "SMC", "6981.T": "Murata",
    "9433.T": "KDDI", "2914.T": "Japan Tobacco", "4661.T": "Oriental Land", "6594.T": "Nidec",
    "7751.T": "Canon", "8766.T": "Tokio Marine", "6702.T": "Fujitsu", "6503.T": "Mitsubishi Electric",
    "4901.T": "Fujifilm", "6146.T": "Disco", "6857.T": "Advantest", "7011.T": "Mitsubishi Heavy",
    "6752.T": "Panasonic", "9022.T": "JR Central", "8801.T": "Mitsui Fudosan", "4543.T": "Terumo",
    "6762.T": "TDK", "5108.T": "Bridgestone", "7733.T": "Olympus", "4452.T": "Kao", "2802.T": "Ajinomoto",
    "8002.T": "Marubeni", "8053.T": "Sumitomo Corp", "6723.T": "Renesas", "7182.T": "Japan Post Bank",
}

# ----- ETF et cryptos (onglet dédié de l'app ; non analysés par les stratégies actions)
# q : requête pour les news, lg : langue
ETF = {
    "CW8.PA": {"cat": "Monde", "sym": "CW8", "nom": "Amundi MSCI World", "marche": "ETF Paris", "q": "MSCI World bourse", "lg": "fr"},
    "EWLD.PA": {"cat": "Monde", "sym": "EWLD", "nom": "Amundi PEA MSCI World", "marche": "ETF Paris", "q": "MSCI World bourse", "lg": "fr"},
    "WPEA.PA": {"cat": "Monde", "sym": "WPEA", "nom": "iShares MSCI World PEA", "marche": "ETF Paris", "q": "MSCI World bourse", "lg": "fr"},
    "ESE.PA": {"cat": "États-Unis", "sym": "ESE", "nom": "BNP Paribas Easy S&P 500", "marche": "ETF Paris", "q": "S&P 500 Wall Street", "lg": "fr"},
    "PSP5.PA": {"cat": "États-Unis", "sym": "PSP5", "nom": "Amundi PEA S&P 500", "marche": "ETF Paris", "q": "S&P 500 Wall Street", "lg": "fr"},
    "PUST.PA": {"cat": "Technologie", "sym": "PUST", "nom": "Amundi PEA Nasdaq-100", "marche": "ETF Paris", "q": "Nasdaq bourse", "lg": "fr"},
    "PAEEM.PA": {"cat": "Émergents", "sym": "PAEEM", "nom": "Amundi PEA Marchés émergents", "marche": "ETF Paris", "q": "marchés émergents bourse", "lg": "fr"},
    "CAC.PA": {"cat": "France et Europe", "sym": "CAC", "nom": "Amundi CAC 40", "marche": "ETF Paris", "q": "CAC 40", "lg": "fr"},
    "MEUD.PA": {"cat": "France et Europe", "sym": "MEUD", "nom": "Amundi Stoxx Europe 600", "marche": "ETF Paris", "q": "Stoxx 600 bourses européennes", "lg": "fr"},
    "SPY": {"cat": "États-Unis", "sym": "SPY", "nom": "SPDR S&P 500", "marche": "ETF US", "q": "S&P 500 stocks", "lg": "en"},
    "QQQ": {"cat": "Technologie", "sym": "QQQ", "nom": "Invesco Nasdaq-100", "marche": "ETF US", "q": "Nasdaq stocks", "lg": "en"},
    "IWM": {"cat": "États-Unis", "sym": "IWM", "nom": "iShares Russell 2000", "marche": "ETF US", "q": "small caps Russell 2000", "lg": "en"},
    "VWO": {"cat": "Émergents", "sym": "VWO", "nom": "Vanguard Marchés émergents", "marche": "ETF US", "q": "emerging markets stocks", "lg": "en"},
    "GLD": {"cat": "Or et obligations", "sym": "GLD", "nom": "SPDR Gold (or)", "marche": "ETF US", "q": "cours de l'or", "lg": "fr"},
    "TLT": {"cat": "Or et obligations", "sym": "TLT", "nom": "iShares obligations US 20 ans+", "marche": "ETF US", "q": "Treasury yields bonds", "lg": "en"},
    "SMH": {"cat": "Technologie", "sym": "SMH", "nom": "VanEck Semi-conducteurs", "marche": "ETF US", "q": "semiconductor stocks", "lg": "en"},
    "XLE": {"cat": "Énergie", "sym": "XLE", "nom": "Énergie US (XLE)", "marche": "ETF US", "q": "oil stocks energy sector", "lg": "en"},
}
CRYPTO = {
    "BTC-EUR": {"cat": "Majeures", "sym": "BTC", "nom": "Bitcoin", "marche": "Crypto", "q": "Bitcoin", "lg": "fr"},
    "ETH-EUR": {"cat": "Majeures", "sym": "ETH", "nom": "Ethereum", "marche": "Crypto", "q": "Ethereum", "lg": "fr"},
    "SOL-EUR": {"cat": "Plateformes", "sym": "SOL", "nom": "Solana", "marche": "Crypto", "q": "Solana crypto", "lg": "fr"},
    "XRP-EUR": {"cat": "Paiements", "sym": "XRP", "nom": "XRP", "marche": "Crypto", "q": "XRP Ripple", "lg": "fr"},
    "BNB-EUR": {"cat": "Plateformes", "sym": "BNB", "nom": "BNB", "marche": "Crypto", "q": "BNB Binance coin", "lg": "en"},
    "ADA-EUR": {"cat": "Plateformes", "sym": "ADA", "nom": "Cardano", "marche": "Crypto", "q": "Cardano ADA crypto", "lg": "en"},
    "DOGE-EUR": {"cat": "Mèmes", "sym": "DOGE", "nom": "Dogecoin", "marche": "Crypto", "q": "Dogecoin", "lg": "fr"},
    "AVAX-EUR": {"cat": "Plateformes", "sym": "AVAX", "nom": "Avalanche", "marche": "Crypto", "q": "Avalanche AVAX crypto", "lg": "en"},
    "LINK-EUR": {"cat": "Infrastructure", "sym": "LINK", "nom": "Chainlink", "marche": "Crypto", "q": "Chainlink crypto", "lg": "en"},
    "DOT-EUR": {"cat": "Plateformes", "sym": "DOT", "nom": "Polkadot", "marche": "Crypto", "q": "Polkadot crypto", "lg": "en"},
}

MARCHES = {"paris": "Paris", "us": "US", "allemagne": "Allemagne", "europe": "Europe", "japon": "Japon"}
DEVISES = {"Paris": "€", "Allemagne": "€", "Europe": "€", "US": "$", "Japon": "¥",
           "ETF Paris": "€", "ETF US": "$", "Crypto": "€"}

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


def sp400() -> dict:
    """Valeurs moyennes américaines (S&P MidCap 400), ex. Abercrombie & Fitch."""
    try:
        return _wiki_table("https://en.wikipedia.org/wiki/List_of_S%26P_400_companies", "Symbol", "Security")
    except Exception as e:  # noqa: BLE001
        print(f"  ! Liste S&P 400 indisponible ({e})")
        return {"ANF": "Abercrombie & Fitch"}


def nasdaq100() -> dict:
    try:
        return _wiki_table("https://en.wikipedia.org/wiki/Nasdaq-100", "Ticker", "Company")
    except Exception as e:  # noqa: BLE001
        print(f"  ! Liste Nasdaq-100 indisponible ({e})")
        return {}


def construire_univers(marches: list[str]) -> dict[str, dict]:
    """Renvoie {ticker: {"nom": ..., "marche": "Paris" | "US" | "Allemagne" | "Europe" | "Japon"}}."""
    univers = {}
    for cle, liste in (("allemagne", ALLEMAGNE), ("europe", EUROPE), ("japon", JAPON)):
        if cle in marches:
            for tk, nom in liste.items():
                univers[tk] = {"nom": nom, "marche": MARCHES[cle]}
    if "paris" in marches:
        for tk, nom in PARIS.items():
            univers[tk] = {"nom": nom, "marche": "Paris"}
    if "us" in marches:
        us = sp500()
        us.update({k: v for k, v in sp400().items() if k not in us})
        us.update({k: v for k, v in nasdaq100().items() if k not in us})
        for tk, nom in us.items():
            univers[tk] = {"nom": nom, "marche": "US"}
    return univers
