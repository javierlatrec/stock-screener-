"""
radar_web.py — Datos de la web Radar (docs/app/index.html)
==========================================================
Una vez por semana (sábado) calcula todo lo que enseña la web y lo deja en docs/app/data.json:
  · MERCADOS: índices, sectores (ETF), materias primas, divisas y cripto — variación, tendencia (media 40 semanas)
    y estado del indicador MF+ASH en SEMANAL y MENSUAL (fase de la onda, ASH, última ENTRADA).
  · EMPRESAS (EE. UU. + España + Europa con > 1 M$/día): precio, variaciones, subida 12 meses, MF+ASH semanal y
    mensual, NOTA DE SALUD 0-100 (SEC: crecimiento de ventas, beneficios, flujo de caja, caja y dilución) y
    OPINIÓN DE ANALISTAS (Yahoo: recomendación media, nº de analistas, precio objetivo).
  · BOLA DE NIEVE: cartera de 8 (calidad + momentum, revisión ene/abr/jul/oct), estado en docs/data/cartera_estado.json.
  · AMPLITUD: % de acciones sobre su media de 40 semanas (pánico < 35%).
El resto (noticias, macro, miedo/codicia, insiders, resultados) lo lee la web de docs/data/intel.json (escaneo diario).
Uso: python radar_web.py · FUND=1 (refresca la SEC antes) · TEST=1 (precios falsos, sin internet)
"""
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd

import indicator_lab as IL
import mfash_lab as MF
import strategies_lab as L

OUT = os.path.join("docs", "app", "data.json")
STATE = os.path.join("docs", "data", "cartera_estado.json")
N, BUF = 6, 18
REVIEW_MONTHS = (1, 4, 7, 10)
MERCADOS = [
    ("Índices", [("^GSPC", "S&P 500", "SP:SPX"), ("^NDX", "Nasdaq 100", "NASDAQ:NDX"), ("^DJI", "Dow Jones", "DJ:DJI"),
                 ("^RUT", "Russell 2000", "TVC:RUT"), ("^IBEX", "IBEX 35", "BME:IBC"), ("^STOXX50E", "Euro Stoxx 50", "TVC:SX5E"),
                 ("^GDAXI", "DAX", "XETR:DAX"), ("^FTSE", "FTSE 100", "TVC:UKX"), ("^N225", "Nikkei 225", "TVC:NI225"),
                 ("^HSI", "Hang Seng", "TVC:HSI"), ("^BVSP", "Bovespa", "BMFBOVESPA:IBOV")]),
    ("Temáticos", [("UFO", "Espacial", "UFO"), ("SMH", "Semiconductores", "SMH"), ("XBI", "Biotecnología", "XBI"),
                   ("IGV", "Software", "IGV"), ("CIBR", "Ciberseguridad", "CIBR"), ("QTUM", "Computación cuántica", "QTUM"),
                   ("BOTZ", "Robótica e IA", "BOTZ"), ("NLR", "Nuclear y uranio", "NLR"), ("TAN", "Solar", "TAN"),
                   ("LIT", "Litio y baterías", "LIT"), ("GDX", "Mineras de oro", "GDX"), ("SIL", "Mineras de plata", "SIL"),
                   ("COPX", "Mineras de cobre", "COPX"), ("XOP", "Petroleras", "XOP"), ("ITA", "Defensa", "ITA"),
                   ("KRE", "Bancos regionales", "KRE"), ("ARKF", "Fintech", "ARKF"), ("WGMI", "Mineras de bitcoin", "WGMI"),
                   ("KWEB", "Internet China", "KWEB"), ("ITB", "Constructoras de viviendas", "ITB"), ("JETS", "Aerolíneas", "JETS"),
                   ("IHI", "Dispositivos médicos", "IHI"), ("MSOS", "Cannabis", "MSOS"), ("HERO", "Videojuegos", "HERO"),
                   ("ARKK", "Innovación (ARK)", "ARKK")]),
    ("Sectores", [("XLK", "Tecnología", "XLK"), ("XLC", "Comunicaciones", "XLC"), ("XLY", "Consumo discrecional", "XLY"),
                  ("XLF", "Financiero", "XLF"), ("XLV", "Salud", "XLV"), ("XLI", "Industria", "XLI"),
                  ("XLE", "Energía", "XLE"), ("XLB", "Materiales", "XLB"), ("XLP", "Consumo básico", "XLP"),
                  ("XLU", "Utilities", "XLU"), ("XLRE", "Inmobiliario", "XLRE"), ("IWM", "Pequeñas empresas", "IWM")]),
    ("Materias primas y bonos", [("GC=F", "Oro", "COMEX:GC1!"), ("SI=F", "Plata", "COMEX:SI1!"), ("HG=F", "Cobre", "COMEX:HG1!"),
                                 ("CL=F", "Petróleo WTI", "NYMEX:CL1!"), ("NG=F", "Gas natural", "NYMEX:NG1!"),
                                 ("URA", "Uranio (ETF)", "AMEX:URA"), ("^TNX", "Bono EE. UU. 10 años", "TVC:US10Y"),
                                 ("TLT", "Bonos largos (TLT)", "NASDAQ:TLT")]),
    ("Divisas y volatilidad", [("DX-Y.NYB", "Dólar (DXY)", "TVC:DXY"), ("EURUSD=X", "Euro / dólar", "FX:EURUSD"),
                               ("^VIX", "VIX (miedo)", "TVC:VIX")]),
    ("Cripto", [("BTC-USD", "Bitcoin", "BITSTAMP:BTCUSD"), ("ETH-USD", "Ethereum", "BITSTAMP:ETHUSD"),
                ("SOL-USD", "Solana", "COINBASE:SOLUSD"), ("XRP-USD", "XRP", "BITSTAMP:XRPUSD")]),
]

# principales acciones de cada ETF (aproximado, para ver dentro de cada grupo)
HOLD = {
    "UFO": "RKLB ASTS PL LUNR RDW IRDM VSAT GSAT SATS BKSY SPCE MNTS LMT NOC BA",
    "SMH": "NVDA TSM AVGO AMD ASML QCOM TXN MU AMAT LRCX KLAC INTC ADI MRVL NXPI",
    "XBI": "VRTX REGN AMGN GILD BIIB ALNY INCY EXEL SRPT CRSP NTLA BEAM MRNA BMRN NBIX UTHR INSM",
    "IGV": "MSFT ORCL CRM ADBE NOW INTU PLTR PANW CRWD SNOW DDOG WDAY ADSK FTNT APP",
    "CIBR": "CRWD PANW FTNT ZS OKTA CHKP NET S CYBR QLYS TENB RPD VRNS",
    "QTUM": "IONQ RGTI QBTS QUBT IBM HON GOOGL NVDA",
    "BOTZ": "NVDA ISRG TER SYM PATH ROK ZBRA ABBNY SERV",
    "NLR": "CCJ UEC NXE UUUU DNN LEU OKLO SMR BWXT CEG VST",
    "TAN": "FSLR ENPH SEDG RUN NXT ARRY CSIQ SHLS",
    "LIT": "ALB SQM LAC PLL QS ENVX TSLA",
    "GDX": "NEM AEM GOLD WPM FNV KGC AU GFI AGI EQX",
    "SIL": "PAAS AG HL CDE WPM FSM SVM",
    "COPX": "FCX SCCO TECK HBM ERO",
    "XOP": "XOM CVX COP EOG OXY DVN FANG APA CTRA",
    "ITA": "LMT RTX NOC GD LHX BA HII TXT AXON KTOS",
    "KRE": "ZION CFG RF HBAN KEY FITB WAL EWBC",
    "ARKF": "PYPL XYZ SOFI AFRM HOOD COIN UPST NU",
    "WGMI": "MARA RIOT CLSK CIFR IREN HUT WULF BITF MSTR COIN",
    "KWEB": "BABA PDD JD BIDU NTES TCOM BILI",
    "ITB": "DHI LEN PHM NVR TOL KBH",
    "JETS": "DAL UAL AAL LUV ALK JBLU",
    "IHI": "ISRG ABT SYK BSX MDT EW DXCM",
    "MSOS": "TLRY CGC ACB CRON SNDL",
    "HERO": "RBLX TTWO EA U NTES",
    "ARKK": "TSLA COIN ROKU PLTR CRSP HOOD SHOP RBLX",
    "XLK": "NVDA MSFT AAPL AVGO ORCL AMD PLTR CRM CSCO IBM",
    "XLC": "META GOOGL NFLX TMUS DIS VZ T CMCSA",
    "XLY": "AMZN TSLA HD MCD BKNG TJX LOW SBUX NKE",
    "XLF": "BRK-B JPM V MA BAC WFC GS MS AXP",
    "XLV": "LLY JNJ ABBV UNH ABT MRK TMO ISRG AMGN",
    "XLI": "GE CAT RTX UBER GEV BA HON UNP ETN",
    "XLE": "XOM CVX COP WMB EOG KMI SLB PSX",
    "XLB": "LIN SHW ECL APD NEM FCX CTVA NUE",
    "XLP": "WMT COST PG KO PEP PM MO MDLZ",
    "XLU": "NEE SO CEG DUK VST AEP SRE D",
    "XLRE": "PLD AMT WELL EQIX SPG DLR O PSA",
}


def senal(I, eventos=False):
    """Vigilar/comprar/vender como en el panel: ASH cruza 0 = vigilar; ASH fuerte + MF subiendo = comprar (o vender al revés)."""
    a, mf = I["ash"].values, I["mf"].values
    st, idx = None, None
    ev = []
    for i in range(4, len(a)):
        if a[i - 1] <= 0 < a[i]:
            st, idx = "VC", i
        elif a[i - 1] >= 0 > a[i]:
            st, idx = "VV", i
        elif st in ("VC", None) and a[i] >= MF.P["fmin"] and mf[i] > mf[i - 3]:
            st, idx = "C", i
        elif st in ("VV", None) and a[i] <= -MF.P["fmin"] and mf[i] < mf[i - 3]:
            st, idx = "V", i
        if idx == i:
            ev.append((i, st))
    if eventos:
        return ev
    return (st, int(len(a) - 1 - idx)) if st else (None, None)


def serie(g, I, n):
    """Datos para el gráfico propio de la web: fechas, precio (velas), Money Flow, ASH y señales."""
    g, k0 = g.iloc[-n:], max(0, len(g) - n)
    sig = lambda v: float(f"{v:.4g}") if np.isfinite(v) else None
    out = {"d": [int(x.strftime("%y%m%d")) for x in g.index], "o": [sig(v) for v in g["o"]], "h": [sig(v) for v in g["h"]],
           "l": [sig(v) for v in g["l"]], "c": [sig(v) for v in g["c"]],
           "mf": [r(v, 1) for v in I["mf"].values[k0:]], "a": [r(v, 1) for v in I["ash"].values[k0:]]}
    out["ev"] = [[i - k0, s_] for i, s_ in senal(I, True) if i >= k0]
    out["en"] = [int(i - k0) for i in np.where(I["ent"].values)[0] if i >= k0]
    return out


def log(*a):
    print(*a, flush=True)


def r(x, k=2):
    try:
        x = float(x)
        return None if not math.isfinite(x) else round(x, k)
    except Exception:
        return None


# ─────────────── universo y negocio ───────────────
def universe():
    u = pd.read_csv("data/universe_ext.csv")
    u = u[u["market"].isin(["Acciones", "España", "Europa"]) & u["ticker"].notna()].copy()
    u["t"] = np.where(u["market"] == "Acciones", u["ticker"].astype(str).str.replace(".", "-", regex=False), u["ticker"].astype(str))
    pr = pd.read_csv("data/profiles.csv") if os.path.exists("data/profiles.csv") else pd.DataFrame(columns=["ticker"])
    pr["ticker"] = pr["ticker"].astype(str).str.replace(".", "-", regex=False)
    return u, pr.drop_duplicates("ticker").set_index("ticker")


def salud():
    """Nota 0-100 con los últimos datos publicados a la SEC (solo EE. UU.)."""
    import rockets_research as RR
    ff = RR.fund_features()
    ff["filed"] = pd.to_datetime(ff["filed"])
    ff = ff[ff["filed"] <= pd.Timestamp.today()].sort_values("filed").groupby("ticker").tail(1)
    ff = ff[ff["filed"] >= pd.Timestamp.today() - pd.Timedelta(days=200)].set_index("ticker")
    clip = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1)
    g = clip(ff["rev_yoy"].fillna(0), -0.05, 0.40) * 30                          # crecimiento
    p = clip(ff["nm"].fillna(-1), -0.15, 0.25) * 25                              # beneficio
    c = clip(ff["ocf_m"].fillna(-1), -0.10, 0.25) * 20                           # flujo de caja
    k = np.where(ff["ocf_ttm"].fillna(-1) >= 0, 1.0, clip(ff["runway_y"].fillna(0), 0.5, 3)) * 10   # colchón de caja
    d = clip(-ff["dil"].fillna(0), -0.15, 0.0) * 15                              # sin diluir
    ff["nota"] = (g + p + c + k + d).round(0)
    ff["calidad"] = (ff.nm > 0) & (ff.rev_yoy > 0.10) & (ff.dil.fillna(0) < 0.05)
    return ff


def analistas(tick):
    """Recomendación media de Yahoo (1 compra fuerte … 5 venta), nº analistas y objetivo medio."""
    import yfinance as yf

    def one(t):
        for k in range(2):
            try:
                i = yf.Ticker(t).info
                return t, {"m": r(i.get("recommendationMean"), 2), "k": i.get("recommendationKey"),
                           "n": i.get("numberOfAnalystOpinions"), "obj": r(i.get("targetMeanPrice"))}
            except Exception:
                time.sleep(2 + 3 * k)
        return t, None

    out = {}
    with ThreadPoolExecutor(6) as ex:
        for t, a in ex.map(one, tick):
            if a and a.get("m"):
                out[t] = a
    return out


# ─────────────── indicador por activo ───────────────
def estado(I, g, ent_max):
    mf = float(I["mf"].iloc[-1])
    fase = "V" if mf >= 0 else ("R" if bool(I["rec"].iloc[-1]) else "X")            # Verde / Recupera / rojo (X)
    a, a1 = float(I["ash"].iloc[-1]), float(I["ash"].iloc[-2])
    ash = "VF" if (a >= MF.P["fmin"] and a > a1) else ("V" if a > 0 else ("RF" if a <= -MF.P["fmin"] else "R"))

    def last(flag):
        idx = np.where(I[flag].values)[0]
        return int(len(g) - 1 - idx[-1]) if len(idx) else None
    e, ep = last("ent"), last("plus")
    i = np.where(I["ent"].values)[0]
    sg, sn = senal(I)
    return {"f": fase, "a": ash, "mf": r(mf, 1), "e": e, "ep": ep, "sg": sg, "sn": sn,
            "epx": r(g["c"].iloc[i[-1]]) if len(i) else None, "nueva": e is not None and e <= ent_max}


def ficha(df):
    gw, gm = L.bars(df, "W-FRI"), L.bars(df, "ME")
    if len(gw) < 90:
        return None
    c = df["Close"]
    ma40 = gw["c"].rolling(40).mean().iloc[-1]
    px = float(c.iloc[-1])
    x = {"p": r(px, 4 if px < 2 else 2), "d1": r(c.iloc[-1] / c.iloc[-2] - 1, 4), "w": r(gw["c"].iloc[-1] / gw["c"].iloc[-2] - 1, 4),
         "m1": r(px / c.iloc[-22] - 1, 4) if len(c) > 22 else None, "y": r(px / c.iloc[-253] - 1, 4) if len(c) > 253 else None,
         "ma": bool(px >= ma40) if np.isfinite(ma40) else None, "dm": r(px / ma40 - 1, 4) if np.isfinite(ma40) else None,
         }
    Iw = MF.indicator(gw)
    x["W"] = estado(Iw, gw, 4)
    x["ch"] = {"W": serie(gw, Iw, 156)}
    if len(gm) >= 90:
        Im = MF.indicator(gm)
        x["M"] = estado(Im, gm, 2)
        x["ch"]["M"] = serie(gm, Im, 108)
    # rendimientos y caída desde máximos
    dd = lambda n: r(px / c.iloc[-n - 1] - 1, 4) if len(c) > n else None
    x["m3"], x["m6"], x["y3"], x["y5"] = dd(63), dd(126), dd(756), dd(1260)
    h5 = float(df["High"].iloc[-1260:].max())
    x["dd5"] = r(px / h5 - 1, 4) if h5 > 0 else None
    l5 = float(df["Low"].iloc[-1260:].min())
    x["up5"] = r(px / l5 - 1, 4) if l5 > 0 else None
    mm = c.resample("ME").last().dropna()
    if len(mm) and mm.index[-1] > c.index[-1]:
        mm = mm.iloc[:-1]
    x["r12"] = r(mm.iloc[-2] / mm.iloc[-13] - 1, 4) if len(mm) >= 13 else None
    x["ma10m"] = bool(mm.iloc[-1] >= mm.iloc[-10:].mean()) if len(mm) >= 10 else None
    hi, lo = float(df["High"].iloc[-252:].max()), float(df["Low"].iloc[-252:].min())
    x["h52"], x["l52"] = r(px / hi - 1, 4), r(px / lo - 1, 4)
    x["dv"] = float((c * df["Volume"]).iloc[-20:].mean())
    v = gw["c"].iloc[-52:].values
    lo, hi = np.nanmin(v), np.nanmax(v)
    x["sp"] = [int(round((a - lo) / (hi - lo) * 99)) if hi > lo else 50 for a in v]      # forma del último año (0-99)
    return x


# ─────────────── bola de nieve ───────────────
def bola(rows, qual):
    state = {"hold": [], "revision": None, "historial": []}
    if os.path.exists(STATE):
        with open(STATE) as f:
            state = json.load(f)
    ok = {t: x for t, x in rows.items() if t in qual and x["dv"] >= 5e6 and (x["p"] or 0) >= 3 and x.get("r12") is not None}
    rank = sorted(ok, key=lambda t: -ok[t]["r12"])
    pos = {t: i + 1 for i, t in enumerate(rank)}
    today = date.today()
    ym = f"{today.year}-{today.month:02d}"
    entran, salen = [], []
    if state.get("v") != 2:                          # cartera montada antes de la regla de la media 40s: se rehace bien
        state = {"hold": [], "revision": None, "historial": state.get("historial", []), "v": 2}
    if len(state["hold"]) > N:                       # si cambia el tamaño de la cartera, se quedan las mejor clasificadas
        state["hold"] = sorted(state["hold"], key=lambda h: pos.get(h["t"], 999))[:N]
    if (not state["hold"]) or (today.month in REVIEW_MONTHS and state.get("revision") != ym):
        keep = [h for h in state["hold"] if pos.get(h["t"], 999) <= BUF and rows.get(h["t"], {}).get("ma10m", False)]
        salen = [h["t"] for h in state["hold"] if h not in keep]
        kt = {h["t"] for h in keep}
        # solo entran las que están sobre su media de 40 semanas (prueba 2015-2026: +27%/año frente a +26%, caída −40% frente a −45%)
        entran = [t for t in rank if t not in kt and rows[t].get("ma")][:N - len(keep)]
        state["hold"] = keep + [{"t": t, "desde": str(today), "pe": rows[t]["p"]} for t in entran]
        state["revision"] = ym
        state["historial"] = (state.get("historial", []) + [{"fecha": str(today), "entran": entran, "salen": salen}])[-24:]
    m = next(mm for mm in [*REVIEW_MONTHS, *[x + 12 for x in REVIEW_MONTHS]]
             if mm > today.month or (mm == today.month and state["revision"] != ym))
    prox = f"{today.year + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}"
    with open(STATE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    return {"cartera": [{"t": h["t"], "desde": h.get("desde"), "pe": h.get("pe", h.get("precio_entrada"))} for h in state["hold"]],
            "ranking": rank[:BUF], "revision": state["revision"], "proxima": prox,
            "historial": state.get("historial", [])[-8:]}


# ─────────────── directivos (OpenInsider, 90 días) ───────────────
def directivos():
    import re
    from io import StringIO

    import requests
    base = ("http://openinsider.com/screener?s=&o=&pl=&ph=&ll=&lh=&fd=90&fdr=&td=0&tdr=&fdlyl=&fdlyh=&daysago="
            "&{x}=1&vl=10&vh=&ocl=&och=&sic1=-1&sicl=100&sich=9999&grp=0&nfl=&nfh=&nil=&nih=&nol=&noh=&v2l=&v2h="
            "&oc2l=&oc2h=&sortcol=0&cnt=5000&page=1")
    money = lambda v: float(re.sub(r"[^0-9.\-]", "", str(v)) or 0)
    out = {}
    for x, tipo in (("xp", "Compra"), ("xs", "Venta")):
        try:
            html = requests.get(base.format(x=x), headers={"User-Agent": "Mozilla/5.0"}, timeout=60).text
            df = pd.read_html(StringIO(html), attrs={"class": "tinytable"})[0]
        except Exception as e:
            log(f"   ⚠️ OpenInsider {tipo}: {str(e)[:80]}")
            continue
        df.columns = [re.sub(r"\s+", " ", str(c).replace("\xa0", " ")).strip() for c in df.columns]
        for _, rw in df.iterrows():
            t = str(rw.get("Ticker", "")).strip().replace(".", "-")
            if not t:
                continue
            v = abs(money(rw.get("Value")))
            o = out.setdefault(t, {"res": {"b": 0, "bv": 0.0, "s": 0, "sv": 0.0}, "ops": []})
            k = "b" if tipo == "Compra" else "s"
            o["res"][k] += 1
            o["res"][k + "v"] += v
            o["ops"].append({"d": str(rw.get("Trade Date", ""))[:10], "q": str(rw.get("Insider Name", "")).strip()[:40],
                             "c": str(rw.get("Title", "")).strip()[:30], "t": tipo, "v": round(v), "p": money(rw.get("Price"))})
    for o in out.values():
        o["res"]["bv"], o["res"]["sv"] = round(o["res"]["bv"]), round(o["res"]["sv"])
        o["ops"] = sorted(o["ops"], key=lambda z: z["d"], reverse=True)[:8]
    return out


TRAD = os.path.join("data", "traducciones.json.gz")


def traducir(textos):
    """Descripciones al español (Google Translate gratis), con caché para no repetir cada semana."""
    import gzip
    import hashlib
    try:
        cache = json.load(gzip.open(TRAD, "rt", encoding="utf-8"))
    except Exception:
        cache = {}
    key = lambda t: hashlib.md5(t.encode()).hexdigest()[:16]
    falta = list({key(t): t for t in textos if t and key(t) not in cache}.items())

    def uno(kt):
        k, t = kt
        try:
            import requests
            j = requests.get("https://translate.googleapis.com/translate_a/single",
                             params={"client": "gtx", "sl": "en", "tl": "es", "dt": "t", "q": t}, timeout=20).json()
            return k, "".join(seg[0] for seg in j[0] if seg and seg[0])
        except Exception:
            return k, None
    t0 = time.time()
    with ThreadPoolExecutor(6) as ex:
        for k, es in ex.map(uno, falta):
            if es:
                cache[k] = es
    log(f"Traducciones nuevas: {len(falta)} en {time.time() - t0:.0f}s (caché {len(cache)})")
    try:
        with gzip.open(TRAD, "wt", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        pass
    return lambda t: cache.get(key(t)) if t else None


def fname(t):
    import re
    return re.sub(r"[^A-Za-z0-9_-]", "_", t) + ".json"


def guardar_ch(t, x):
    d = os.path.join("docs", "app", "f")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fname(t)), "w") as f:
        json.dump(x, f, ensure_ascii=False, separators=(",", ":"), default=float)


def detalles(empresas, PR, INS, CH=None):
    """Un archivo pequeño por acción (docs/app/f/TICKER.json): descripción, 8 trimestres y directivos."""
    d = os.path.join("docs", "app", "f")
    os.makedirs(d, exist_ok=True)
    q = pd.DataFrame()
    if os.path.exists("data/rk_fund.csv.gz"):
        q = pd.read_csv("data/rk_fund.csv.gz", usecols=["ticker", "end", "filed", "rev", "ni", "ocf", "gp"])
        q = q[pd.to_datetime(q["filed"]) <= pd.Timestamp.today()].sort_values("end").groupby("ticker").tail(8)
        q = {t: g for t, g in q.groupby("ticker")}
    sumario = lambda t: PR.loc[t]["summary"][:900] if t in PR.index and isinstance(PR.loc[t].get("summary"), str) else None
    es = traducir([sumario(e["t"]) for e in empresas])
    n = 0
    for e in empresas:
        t = e["t"]
        x = {}
        if sumario(t):
            x["s"] = es(sumario(t)) or sumario(t)
            if es(sumario(t)):
                x["es"] = 1
            if isinstance(PR.loc[t].get("website"), str):
                x["web"] = PR.loc[t]["website"]
        if isinstance(q, dict) and t in q:
            g = q[t]
            x["q"] = [[str(a)[:7], r(b / 1e6, 1), r(c / 1e6, 1), r(dd / 1e6, 1), r(ee / 1e6, 1)]
                      for a, b, c, dd, ee in zip(g["end"], g["rev"], g["ni"], g["gp"], g["ocf"])]
        if t in INS:
            x["ins"] = INS[t]["ops"]
        if CH and t in CH:
            x["ch"] = CH[t]
        if x:
            guardar_ch(t, x)
            n += 1
    log(f"Fichas de detalle: {n}")


def bot_name():
    tok = os.environ.get("TELEGRAM_TOKEN")
    if not tok:
        return None
    try:
        import requests
        return requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=20).json()["result"]["username"]
    except Exception:
        return None


# ─────────────── principal ───────────────
def run():
    test = os.environ.get("TEST") == "1"
    if os.environ.get("FUND") == "1" and not test:
        import rockets_research as RR
        RR.build_fund()
    U, PR = universe()
    F = salud()
    qual = set(F.index[F["calidad"]])
    L.START = str(date.today().replace(year=date.today().year - 9))
    mk_t = [t for _, items in MERCADOS for t, _, _ in items]
    st_t = sorted(set(map(str, U["t"])))
    log(f"Mercados {len(mk_t)} · empresas {len(st_t)} · con nota SEC {len(F)} · calidad {len(qual)}")
    if test:
        fk = list(IL.fake_prices().values())
        get = lambda ts: {t: fk[i % len(fk)] for i, t in enumerate(ts[:60])}
    else:
        get = L.load_prices
    # mercados
    CH = {}
    mpx = get(mk_t)
    mercados = []
    for grupo, items in MERCADOS:
        lst = []
        for t, nombre, tv in items:
            if t in mpx:
                try:
                    x = ficha(mpx[t])
                    if x:
                        x.pop("dv", None)
                        guardar_ch(t, {"ch": x.pop("ch")})
                        lst.append({"t": t, "n": nombre, "tv": tv, **x, **({"h": HOLD[t].split()} if t in HOLD else {})})
                except Exception as e:
                    log(f"   ⚠️ {t}: {e}")
        mercados.append({"g": grupo, "items": lst})
    # empresas (por lotes para no llenar la memoria)
    meta = U.set_index("t")
    rows = {}
    for k in range(0, len(st_t), 400):
        px = get(st_t[k:k + 400]) if not test else (get(st_t) if k == 0 else {})
        for t, df in px.items():
            try:
                x = ficha(df)
                if x and x["dv"] >= 1e6 and (x["p"] or 0) >= 1:
                    CH[t] = x.pop("ch")
                    rows[t] = x
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:80]}")
        log(f"   {min(k + 400, len(st_t))}/{len(st_t)} · válidas {len(rows)}")
    us = [x for t, x in rows.items() if meta.loc[t, "market"] == "Acciones" if t in meta.index] if not test else list(rows.values())
    amplitud = float(np.mean([x["ma"] for x in us if x["ma"] is not None])) if us else None
    B = bola(rows, qual)
    INS = {} if test else directivos()
    log(f"Directivos: {len(INS)} empresas con compras o ventas en 90 días")
    empresas = []
    for t, x in rows.items():
        m = meta.loc[t] if t in meta.index else None
        pf = PR.loc[t] if t in PR.index else None
        g_ = lambda k: (pf[k] if pf is not None and k in pf.index and pd.notna(pf[k]) else None)
        s, ind = g_("sector") or "", g_("industry") or ""
        e = {"t": t, "n": (m["name"] if m is not None else t), "mk": (m["market"] if m is not None else ""),
             "tv": (m["tv"] if m is not None and isinstance(m["tv"], str) else t), "s": s, "i": ind, **x}
        e.pop("dv", None)
        e["liq"] = r(x["dv"] / 1e6, 1)
        if t in F.index:
            f = F.loc[t]
            e["q"] = {"nota": int(f["nota"]), "v": r(f["rev_yoy"], 3), "nm": r(f["nm"], 3), "gm": r(f["gm"], 3),
                      "fc": r(f["ocf_m"], 3), "caja": r(f["runway_y"], 1), "dil": r(f["dil"], 3), "cal": bool(f["calidad"])}
        if g_("rec_mean"):
            obj = g_("target_mean")
            e["an"] = {"m": r(g_("rec_mean"), 2), "k": g_("rec_key"), "n": int(g_("n_analysts") or 0), "obj": r(obj),
                       "up": r(obj / x["p"] - 1, 3) if obj and x["p"] else None}
        mc = g_("market_cap")
        fcf = g_("fcf")
        # fundamentales de la ficha (porcentajes en %, como en Yahoo)
        f = {"mc": r((mc or 0) / 1e9, 2) or None, "per": r(g_("pe"), 1), "perf": r(g_("pe_fwd"), 1), "ps": r(g_("ps"), 1),
             "eve": r(g_("ev_ebitda"), 1), "de": r(g_("debt_eq"), 0), "roe": r(g_("roe"), 1), "cr": r(g_("current_ratio"), 2),
             "rg": r(g_("rev_growth"), 1), "eg": r(g_("eps_growth"), 1), "gm": r(g_("gross_margin"), 1), "om": r(g_("op_margin"), 1),
             "pm": r(g_("profit_margin"), 1), "fcfy": r(fcf / mc * 100, 1) if fcf and mc else None,
             "sh": r(g_("short_pct_float"), 1), "dtc": r(g_("days_to_cover"), 1), "shc": r((g_("short_change") or 0) * 100, 1) if g_("short_change") is not None else None,
             "inst": r(g_("inst_pct"), 0), "ins": r(g_("insider_pct"), 1), "beta": r(g_("beta"), 2),
             "pais": g_("country"), "mon": g_("currency"), "res": g_("next_earnings"),
             "dy": r(g_("div_rate") / x["p"] * 100, 2) if g_("div_rate") and x["p"] else None,
             "dy5": r(g_("div_yield5"), 2), "pay": r((g_("payout") or 0) * 100, 0) if g_("payout") is not None else None}
        e["f"] = {k: v for k, v in f.items() if v is not None}
        if "q" not in e and (f["rg"] is not None or f["pm"] is not None):
            # nota aproximada con los datos de Yahoo (empresas sin datos de la SEC: España, Europa…)
            cl = lambda v, a, b: 0 if v is None else min(max((v - a) / (b - a), 0), 1)
            nota = (cl(f["rg"], -5, 40) * 30 + cl(f["pm"], -15, 25) * 25 + (20 if (fcf or 0) > 0 else 0)
                    + (10 if (f["de"] or 0) < 150 else 4) + 8)
            e["q"] = {"nota": int(round(nota)), "v": r((f["rg"] or 0) / 100, 3) if f["rg"] is not None else None,
                      "nm": r((f["pm"] or 0) / 100, 3) if f["pm"] is not None else None, "gm": r((f["gm"] or 0) / 100, 3) if f["gm"] is not None else None,
                      "fc": None, "caja": None, "dil": None, "cal": False, "aprox": True}
        if t in INS:
            e["ins"] = INS[t]["res"]
        empresas.append(e)
    detalles(empresas, PR, INS, CH)
    out = {"generado": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "amplitud": r(amplitud, 3), "bot": bot_name(),
           "mercados": mercados, "empresas": empresas, "bola": B}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"), default=float)
    log(f"✅ {OUT}: {len(empresas)} empresas · {sum(len(g['items']) for g in mercados)} mercados · "
        f"{os.path.getsize(OUT) / 1e6:.1f} MB · bola {[h['t'] for h in B['cartera']]} · amplitud {amplitud}")


if __name__ == "__main__":
    run()
