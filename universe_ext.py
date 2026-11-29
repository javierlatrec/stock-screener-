"""
universe_ext.py — Universo ampliado del Radar
=============================================
  EE.UU.       todas las acciones de NYSE y Nasdaq (listado oficial de la SEC)
  España       Ibex 35 + mercado continuo
  Europa       Euro Stoxx 50 + DAX 40 + CAC 40
  Cripto       top 100 por capitalización (CoinGecko), sin stablecoins
  ETFs         sectoriales/temáticos + países + bonos/divisas + commodities + apalancados
  Commodities  futuros continuos

Cada activo lleva: ticker (Yahoo), nombre, mercado, índice de referencia y símbolo de TradingView.
Se regenera cada 7 días. Salida: data/universe_ext.csv
"""

import os
from datetime import datetime

import pandas as pd
import requests

DATA_DIR = "data"
OUT = os.path.join(DATA_DIR, "universe_ext.csv")
SEC_UA = os.environ.get("SEC_USER_AGENT") or "CB Scanner personal research cbscanner@proton.me"

# Índice de referencia (fuerza relativa) por mercado
BENCH = {"Acciones": "SPY", "España": "^IBEX", "Europa": "^STOXX50E", "Cripto": "BTC-USD",
         "ETFs": "SPY", "Materias primas": None}

IBEX = "ACS ACX AENA AMS ANA ANE BBVA BKT CABK CLNX COL ELE ENG FDR FER GRF IAG IBE IDR ITX LOG MAP MRL MTS NTGY PUIG RED REP ROVI SAB SAN SCYR SLR TEF UNI"
CONTINUO = ("A3M ADX AEDAS ALM ALNT AMP ART ATRY AZK BKY CAF CASH CBAV CIE CIRSA DIA DOM EBRO ECR EDR ENC ENO FAE GAM GCO GEST "
            "GRE GSJ HBX HOME IBG ISUR LDA LGT LIB LLN LRE MAKS MCM MDF MEL MVC NEA NHH NXT NYE OHLA OLE ORY PHM PRM PRS PSG "
            "PVA R4 RJF RLIA SCO TLGO TRE TRG TUB VID VIS")
EUROSTOXX = ("ADS.DE ADYEN.AS AD.AS AI.PA AIR.PA ALV.DE ABI.BR ASML.AS CS.PA BAS.DE BAYN.DE BMW.DE BNP.PA BN.PA DB1.DE "
             "DHL.DE DTE.DE ENEL.MI ENI.MI EL.PA RACE.MI IFX.DE INGA.AS ISP.MI KER.PA OR.PA MC.PA MBG.DE MUV2.DE "
             "NOKIA.HE NDA-FI.HE PRX.AS RMS.PA SAF.PA SAN.PA SAP.DE SU.PA SIE.DE STLAM.MI TTE.PA UCG.MI DG.PA "
             "VOW3.DE WKL.AS RHM.DE ENR.DE ARGX.BR")
DAX = ("ADS AIR ALV BAS BAYN BEI BMW BNR CBK CON 1COV DTG DB1 DBK DHL DTE EOAN FRE HNR1 HEI HEN3 IFX MBG MRK MTX "
       "MUV2 P911 PAH3 QIA RHM RWE SAP SRT3 SIE ENR SHL SY1 VNA VOW3 ZAL G1A")
CAC = ("AC AI AIR CS BNP EN CAP CA ACA BN DSY EDEN EL ENGI ERF RMS KER LR OR MC ML ORA RI PUB RNO SAF SGO SAN SU "
       "GLE STLAP STMPA TEP HO TTE URW VIE DG VIV")

ETF_EXTRA = {
    "Países y regiones": "EWZ FXI MCHI KWEB INDA EWJ EWG EWU EWQ EWP EWI EWW EWY EWT EWA EWC EZA TUR VNM EEM VWO VGK EFA IEMG ARGT EIDO THD EPOL KSA EWS EWH ECH EPHE",
    "Bonos y divisas": "TLT IEF SHY TIP LQD HYG JNK EMB BND AGG BIL UUP FXE FXY FXB FXF CYB",
    "Commodities": "GLD SLV GDX GDXJ SIL URA URNM LIT COPX REMX USO UNG DBA DBC CORN WEAT SOYB CPER PPLT PALL",
    "Apalancados": "TQQQ SQQQ SOXL SOXS UPRO SPXU TNA TZA LABU LABD FNGU TECL NUGT DUST UVXY SVXY BITX ETHU",
}
FUTURES = {
    "GC=F": ("Oro", "COMEX:GC1!"), "SI=F": ("Plata", "COMEX:SI1!"), "HG=F": ("Cobre", "COMEX:HG1!"),
    "PL=F": ("Platino", "NYMEX:PL1!"), "PA=F": ("Paladio", "NYMEX:PA1!"), "CL=F": ("Petróleo WTI", "NYMEX:CL1!"),
    "BZ=F": ("Petróleo Brent", "NYMEX:BB1!"), "NG=F": ("Gas natural", "NYMEX:NG1!"), "HO=F": ("Gasóleo", "NYMEX:HO1!"),
    "RB=F": ("Gasolina", "NYMEX:RB1!"), "ZC=F": ("Maíz", "CBOT:ZC1!"), "ZW=F": ("Trigo", "CBOT:ZW1!"),
    "ZS=F": ("Soja", "CBOT:ZS1!"), "ZR=F": ("Arroz", "CBOT:ZR1!"), "KC=F": ("Café", "ICEUS:KC1!"),
    "CC=F": ("Cacao", "ICEUS:CC1!"), "SB=F": ("Azúcar", "ICEUS:SB1!"), "CT=F": ("Algodón", "ICEUS:CT1!"),
    "OJ=F": ("Zumo de naranja", "ICEUS:OJ1!"), "LE=F": ("Ganado vivo", "CME:LE1!"), "HE=F": ("Cerdo", "CME:HE1!"),
}
STABLE = {"usdt", "usdc", "dai", "fdusd", "usde", "tusd", "pyusd", "usds", "bsc-usd", "busd", "usdd", "frax", "gusd",
          "usdp", "eurc", "usd1", "rlusd", "susde", "usdx", "lusd", "usdb", "usd0", "bfusd", "usdtb", "susds", "wbtc",
          "steth", "wsteth", "weth", "weeth", "cbbtc", "reth", "wbeth", "jitosol", "msol", "lbtc", "solvbtc", "bnsol"}
CRYPTO_FALLBACK = ("BTC ETH XRP BNB SOL DOGE ADA TRX LINK AVAX XLM SUI TON SHIB HBAR DOT BCH LTC UNI NEAR APT ICP PEPE "
                   "ETC AAVE XMR TAO RENDER FET ARB OP ATOM FIL IMX INJ STX VET ALGO MKR GRT SEI BONK WIF FLOKI TIA "
                   "JUP PYTH ENA ONDO LDO KAS").split()

TV_EX = {".MC": "BME", ".DE": "XETR", ".PA": "EURONEXT", ".AS": "EURONEXT", ".BR": "EURONEXT", ".MI": "MIL", ".HE": "OMXHEX"}


US_EX = {"Nasdaq": "NASDAQ", "NYSE": "NYSE"}


def tv_symbol(ticker, market, group=None):
    if ticker in FUTURES:
        return FUTURES[ticker][1]
    if ticker.endswith("-USD"):
        return "CRYPTO:" + ticker.replace("-USD", "USD")
    for suf, ex in TV_EX.items():
        if ticker.endswith(suf):
            return f"{ex}:{ticker[:-len(suf)].replace('-', '_')}"
    if market == "Acciones":
        t = ticker.replace("-", ".")
        return f"{US_EX[group]}:{t}" if group in US_EX else t
    return ticker


def us_stocks():
    js = requests.get("https://www.sec.gov/files/company_tickers_exchange.json",
                      headers={"User-Agent": SEC_UA}, timeout=60).json()
    df = pd.DataFrame(js["data"], columns=js["fields"])
    df = df[df["exchange"].isin(["Nasdaq", "NYSE"]) & df["ticker"].str.fullmatch(r"[A-Z]{1,5}")]
    df = df.drop_duplicates("ticker")
    return [{"ticker": r.ticker, "name": str(r.name).title(), "market": "Acciones", "group": r.exchange} for r in df.itertuples()]


def crypto_top100():
    try:
        rows = requests.get("https://api.coingecko.com/api/v3/coins/markets",
                            params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 130, "page": 1},
                            headers={"Accept": "application/json"}, timeout=30).json()
        out = []
        for c in rows:
            sym = str(c.get("symbol", "")).lower()
            if sym in STABLE or not sym.isalnum():
                continue
            out.append({"ticker": f"{sym.upper()}-USD", "name": c.get("name") or sym.upper(), "market": "Cripto", "group": "Top 100"})
            if len(out) >= 100:
                break
        if len(out) >= 50:
            return out
    except Exception as e:
        print(f"  ⚠️  CoinGecko no disponible ({e}): uso lista fija")
    return [{"ticker": f"{s}-USD", "name": s, "market": "Cripto", "group": "Top 50"} for s in CRYPTO_FALLBACK]


def build():
    rows = []
    try:
        rows += us_stocks()
        print(f"  EE.UU.: {len(rows)}")
    except Exception as e:
        print(f"  ⚠️  Listado SEC no disponible: {e}")
    for t in IBEX.split():
        rows.append({"ticker": f"{t}.MC", "name": t, "market": "España", "group": "Ibex 35"})
    for t in CONTINUO.split():
        rows.append({"ticker": f"{t}.MC", "name": t, "market": "España", "group": "Mercado continuo"})
    for t in EUROSTOXX.split():
        if not t.endswith(".MC"):
            rows.append({"ticker": t, "name": t, "market": "Europa", "group": "Euro Stoxx 50"})
    for t in DAX.split():
        rows.append({"ticker": f"{t}.DE", "name": t, "market": "Europa", "group": "DAX 40"})
    for t in CAC.split():
        rows.append({"ticker": f"{t}.PA", "name": t, "market": "Europa", "group": "CAC 40"})
    rows += crypto_top100()
    try:
        from sectors import ETFS
        for e in ETFS:
            rows.append({"ticker": e["ticker"], "name": e["name"], "market": "ETFs", "group": e.get("group", "Sectorial")})
    except Exception:
        pass
    for grp, txt in ETF_EXTRA.items():
        for t in txt.split():
            rows.append({"ticker": t, "name": t, "market": "ETFs", "group": grp})
    for t, (name, _) in FUTURES.items():
        rows.append({"ticker": t, "name": name, "market": "Materias primas", "group": "Futuros"})
    df = pd.DataFrame(rows).drop_duplicates("ticker")
    df["bench"] = df["market"].map(BENCH)
    df["tv"] = [tv_symbol(t, m, g) for t, m, g in zip(df["ticker"], df["market"], df["group"])]
    df["built"] = datetime.now().strftime("%Y-%m-%d")
    os.makedirs(DATA_DIR, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"✅ {OUT}: {len(df)} activos · " + " · ".join(f"{k} {v}" for k, v in df["market"].value_counts().items()))
    return df


def load(max_age_days=7):
    if os.path.exists(OUT):
        df = pd.read_csv(OUT, keep_default_na=False, na_values=[""])
        try:   # la fecha va dentro del archivo (en GitHub Actions la del disco no sirve)
            age = (datetime.now() - pd.to_datetime(df["built"].iloc[0])).days
        except Exception:
            age = 999
        if age < max_age_days and len(df) > 100:
            return df
    try:
        return build()
    except Exception as e:
        print(f"  ⚠️  No se pudo regenerar el universo ({e})")
        return pd.read_csv(OUT, keep_default_na=False, na_values=[""]) if os.path.exists(OUT) else pd.DataFrame(columns=["ticker", "name", "market", "group", "bench", "tv"])


if __name__ == "__main__":
    build()
