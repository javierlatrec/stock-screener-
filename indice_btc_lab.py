"""
indice_btc_lab.py — Sistemas para UN solo mercado (Nasdaq/S&P y Bitcoin), en largo y en corto, contra comprar y mantener
=====================================================================================================================
Mercados: QQQ y SPY (equivalen a los futuros MNQ/MES) en diario desde 1999 y en 1h (últimos 2 años);
          BTC (Binance) en 1h, 4h y diario desde 2017.
Sistemas (posición -1/0/+1, se opera al cierre de la vela y cuenta desde la siguiente):
  TEND_n      precio sobre su media de n → largo; debajo → fuera (o corto)
  TSMOM_n     rentabilidad de las últimas n velas > 0 → largo; < 0 → fuera (o corto)
  ST          Supertrend (10, 3): sigue su dirección
  DONCH_n     ruptura de máximos/mínimos de n velas, sale con la ruptura contraria de n/2
  RSI2        compra caídas (RSI2 < 10) sobre la media de 200 hasta cerrar sobre la media de 5; corto al revés
  TEND+RSI2   largo en tendencia (media 200) y además compra caídas cuando está debajo con RSI2 < 5
  NNFX        tu estrategia: Supertrend (10, 2) + ASH fuerte a favor, stop 1,5 ATR, sale al girar el Supertrend
Cada uno en "largos" (largo o fuera) y "ambos" (largo o corto).
Se elige con ENTRENO (índice 1999-2014, BTC 2017-2022) y se comprueba en PRUEBA (índice 2015→, BTC 2023→).
Comparación justa: además del resultado tal cual, se escala cada sistema a la MISMA volatilidad que comprar y
mantener (como usar algo de apalancamiento) y se compara la rentabilidad y la caída.
Costes por cambio de posición: índice 0,02 %, BTC 0,07 %. Informe: docs/lab/indice_btc.html
"""
import json
import os
import time

import numpy as np
import pandas as pd

import scalp_lab as SL

OUT = os.path.join("data", "indice_btc_lab.json")
HTML = os.path.join("docs", "lab", "indice_btc.html")
COSTE = {"QQQ": 0.0002, "SPY": 0.0002, "BTC": 0.0007}
CORTE = {"QQQ": "2015-01-01", "SPY": "2015-01-01", "BTC": "2023-01-01"}


def log(*a):
    print(*a, flush=True)


# ─── datos ───────────────────────────────────────────────────────────
def yf_bars(t, per, iv, start=None):
    import yfinance as yf
    x = yf.download(t, period=None if start else per, start=start, interval=iv, auto_adjust=True, progress=False)
    if isinstance(x.columns, pd.MultiIndex):
        x.columns = x.columns.get_level_values(0)
    x = x.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c", "Volume": "v"})[["o", "h", "l", "c", "v"]].dropna()
    x.index = pd.DatetimeIndex(x.index).tz_localize(None) if x.index.tz is not None else pd.DatetimeIndex(x.index)
    return x


def datos(test):
    D = {}
    if test:
        f = SL.falsos()
        b = f["BTCUSDT"]
        D[("BTC", "1h")] = SL.velas(b, "1h")
        D[("BTC", "4h")] = SL.velas(b, "4h")
        D[("BTC", "1d")] = SL.velas(b, "1D")
        q = SL.velas(f["ETHUSDT"], "1D")
        D[("QQQ", "1d")] = q
        D[("SPY", "1d")] = SL.velas(f["SOLUSDT"], "1D")
        D[("QQQ", "1h")] = SL.velas(f["ETHUSDT"], "1h").iloc[-3500:]
        return D
    b = SL.bajar("BTCUSDT", "1h", "2017-08")
    if b is not None:
        D[("BTC", "1h")] = b
        D[("BTC", "4h")] = SL.velas(b, "4h")
        D[("BTC", "1d")] = SL.velas(b, "1D")
    for t in ("QQQ", "SPY"):
        try:
            D[(t, "1d")] = yf_bars(t, None, "1d", start="1999-03-10")
            D[(t, "1h")] = yf_bars(t, "730d", "60m")
        except Exception as e:
            log(f"⚠️ {t}: {e}")
    return D


# ─── indicadores ─────────────────────────────────────────────────────
def rsi(c, n):
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.maximum(d, 0)).ewm(alpha=1 / n, adjust=False).mean().values
    dn = pd.Series(np.maximum(-d, 0)).ewm(alpha=1 / n, adjust=False).mean().values
    return 100 - 100 / (1 + up / np.where(dn == 0, 1e-12, dn))


def sma(c, n):
    return pd.Series(c).rolling(n).mean().values


# ─── sistemas: devuelven posición objetivo al cierre de cada vela ────
def p_tend(g, n, corto):
    c = g["c"].values
    m = sma(c, n)
    return np.where(c > m, 1, -1 if corto else 0) * np.isfinite(m)


def p_tsmom(g, n, corto):
    c = g["c"].values
    r = c / np.r_[np.full(n, np.nan), c[:-n]] - 1
    return np.where(r > 0, 1, -1 if corto else 0) * np.isfinite(r)


def p_st(g, corto, f=3.0):
    d, _ = SL.supertrend(g, 10, f)
    return np.where(d == 1, 1, -1 if corto else 0)


def p_donch(g, n, corto):
    c, h, l = g["c"].values, g["h"].values, g["l"].values
    hh = pd.Series(h).rolling(n).max().shift(1).values
    ll = pd.Series(l).rolling(n).min().shift(1).values
    hx = pd.Series(h).rolling(n // 2).max().shift(1).values
    lx = pd.Series(l).rolling(n // 2).min().shift(1).values
    p = np.zeros(len(c))
    for i in range(1, len(c)):
        p[i] = p[i - 1]
        if p[i] == 1 and c[i] < lx[i]:
            p[i] = 0
        if p[i] == -1 and c[i] > hx[i]:
            p[i] = 0
        if c[i] > hh[i]:
            p[i] = 1
        elif corto and c[i] < ll[i]:
            p[i] = -1
    return p


def p_rsi2(g, corto):
    c = g["c"].values
    r, m200, m5 = rsi(c, 2), sma(c, 200), sma(c, 5)
    p = np.zeros(len(c))
    for i in range(1, len(c)):
        p[i] = p[i - 1]
        if p[i] == 1 and c[i] > m5[i]:
            p[i] = 0
        if p[i] == -1 and c[i] < m5[i]:
            p[i] = 0
        if p[i] == 0 and np.isfinite(m200[i]):
            if c[i] > m200[i] and r[i] < 10:
                p[i] = 1
            elif corto and c[i] < m200[i] and r[i] > 90:
                p[i] = -1
    return p


def p_tend_rsi2(g, corto):
    """En tendencia (sobre la media 200) siempre largo; debajo, solo compra caídas extremas (RSI2 < 5) hasta la media 5;
    con corto: debajo de la media 200 corto salvo en esas caídas extremas."""
    c = g["c"].values
    r, m200, m5 = rsi(c, 2), sma(c, 200), sma(c, 5)
    p = np.zeros(len(c))
    rebote = False
    for i in range(1, len(c)):
        if not np.isfinite(m200[i]):
            continue
        if c[i] > m200[i]:
            p[i], rebote = 1, False
            continue
        if rebote and c[i] > m5[i]:
            rebote = False
        if r[i] < 5:
            rebote = True
        p[i] = 1 if rebote else (-1 if corto else 0)
    return p


def p_nnfx(g, corto):
    o, h, l, c = (g[k].values for k in "ohlc")
    n = len(c)
    d, _ = SL.supertrend(g, 10, 2.0)
    A = SL.atr(g, 14)
    dd = np.diff(c, prepend=c[0])
    bu, be = 0.5 * (np.abs(dd) + dd), 0.5 * (np.abs(dd) - dd)
    sb, se = SL.ema(SL.ema(bu, 16), 4), SL.ema(SL.ema(be, 16), 4)
    df_ = np.abs(sb - se)
    up_s = (df_ > se) & np.r_[False, df_[:-1] < se[:-1]]
    dn_s = (df_ > sb) & np.r_[False, df_[:-1] < sb[:-1]]
    p = np.zeros(n)
    stop = np.nan
    for i in range(1, n):
        p[i] = p[i - 1]
        if p[i] == 1 and (l[i] <= stop or d[i] == -1):
            p[i] = 0
        if p[i] == -1 and (h[i] >= stop or d[i] == 1):
            p[i] = 0
        if p[i] == 0:
            if d[i] == 1 and up_s[i]:
                p[i], stop = 1, c[i] - 1.5 * A[i]
            elif corto and d[i] == -1 and dn_s[i]:
                p[i], stop = -1, c[i] + 1.5 * A[i]
    return p


def sistemas(tf, mk):
    k = {"1d": 1, "4h": 6, "1h": 24 if mk == "BTC" else 7}[tf]        # para que las medias equivalgan a días
    S = {}
    for corto in (False, True):
        lado = "ambos" if corto else "largos"
        for n in (50, 100, 200):
            S[f"TEND_{n}d {lado}"] = lambda g, n=n, c=corto: p_tend(g, n * k, c)
        for n in (20, 60, 120):
            S[f"TSMOM_{n}d {lado}"] = lambda g, n=n, c=corto: p_tsmom(g, n * k, c)
        S[f"ST {lado}"] = lambda g, c=corto: p_st(g, c)
        for n in (20, 55):
            S[f"DONCH_{n} {lado}"] = lambda g, n=n, c=corto: p_donch(g, n, c)
        S[f"RSI2 {lado}"] = lambda g, c=corto: p_rsi2(g, c)
        S[f"TEND+RSI2 {lado}"] = lambda g, c=corto: p_tend_rsi2(g, c)
        S[f"NNFX {lado}"] = lambda g, c=corto: p_nnfx(g, c)
    return S


# ─── rendimiento ─────────────────────────────────────────────────────
def rets(g, pos, coste):
    r = g["c"].pct_change().fillna(0).values
    pos = np.nan_to_num(pos)
    pnl = np.r_[0, pos[:-1]] * r - np.abs(np.diff(pos, prepend=0)) * coste
    return pd.Series(pnl, index=g.index)


def anual(idx):
    s = pd.Series(1, index=idx).resample("D").sum()
    return 365.25 * len(idx) / max(1, (idx[-1] - idx[0]).days)


def metricas(r, bpy):
    r = r.dropna()
    if len(r) < 50 or r.std() == 0:
        return {}
    eq = (1 + r).cumprod()
    años = len(r) / bpy
    vol = r.std() * np.sqrt(bpy)
    return {"cagr": round(float(eq.iloc[-1] ** (1 / años) - 1), 3), "maxdd": round(float((eq / eq.cummax() - 1).min()), 3),
            "sharpe": round(float(r.mean() / r.std() * np.sqrt(bpy)), 2), "vol": round(float(vol), 3)}


def escalar(r, vol_obj, bpy, maxlev=3.0):
    v = r.std() * np.sqrt(bpy)
    return r * min(maxlev, vol_obj / v) if v > 0 else r


def curva(r):
    eq = (1 + r).cumprod().resample("W").last().dropna()
    return [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in eq.items()]


def informe(bloques):
    os.makedirs(os.path.dirname(HTML), exist_ok=True)
    data = json.dumps(bloques, ensure_ascii=False)
    html = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Índice y Bitcoin</title><script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>body{font-family:-apple-system,system-ui,sans-serif;background:#0f1a24;color:#e6edf3;margin:0 auto;padding:18px;max-width:1100px}
h1{font-size:24px}h2{font-size:18px;margin-top:28px}p{color:#9fb0c0;font-size:14px}.c{background:#17232f;border-radius:14px;padding:14px;margin:12px 0}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:6px;border-bottom:1px solid #26374a;text-align:right}td:first-child,th:first-child{text-align:left}
.g{color:#3ecf8e}.b{color:#f2555a}</style></head><body><h1>Índice y Bitcoin: sistemas contra comprar y mantener</h1>
<p>Generado GEN. Las curvas de los sistemas están escaladas a la misma volatilidad que comprar y mantener (comparación justa). Con comisiones.</p><div id="z"></div>
<script>const B=DATA;const P=v=>v==null?'—':(v*100).toFixed(1)+' %';const col=['#9fb0c0','#e8833a','#3b82f6','#3ecf8e','#c084fc'];
B.forEach((b,k)=>{const d=document.createElement('div');d.innerHTML=`<h2>${b.titulo}</h2><div class="c"><canvas id="c${k}" height="120"></canvas></div><div class="c"><table>
<tr><th>Sistema</th><th>Rent./año</th><th>Caída máx.</th><th>Sharpe</th><th>Sharpe entreno</th><th>Sharpe prueba</th></tr>${b.filas.map(f=>`<tr><td>${f.n}</td><td class="${f.m.cagr>0?'g':'b'}">${P(f.m.cagr)}</td><td class="b">${P(f.m.maxdd)}</td><td>${f.m.sharpe}</td><td>${f.e??'—'}</td><td>${f.p??'—'}</td></tr>`).join('')}</table></div>`;
document.getElementById('z').appendChild(d);const lab=b.series[0].curva.map(c=>c[0]);
new Chart(document.getElementById('c'+k),{type:'line',data:{labels:lab,datasets:b.series.map((s,i)=>{const m=new Map(s.curva);return {label:s.n,data:lab.map(x=>m.has(x)?(m.get(x)-1)*100:null),borderColor:col[i%col.length],borderWidth:i?2:1.5,pointRadius:0,spanGaps:true}})},
options:{scales:{x:{ticks:{color:'#9fb0c0',maxTicksLimit:10}},y:{type:'logarithmic',ticks:{color:'#9fb0c0'},grid:{color:'#26374a'}}},plugins:{legend:{labels:{color:'#e6edf3',boxWidth:12}}}}});});
</script></body></html>""".replace("DATA", data).replace("GEN", time.strftime("%Y-%m-%d %H:%M"))
    with open(HTML, "w") as f:
        f.write(html)


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    D = datos(test)
    log(f"Datos: {[(k, len(v)) for k, v in D.items()]} ({time.time() - t0:.0f}s)")
    res, bloques, mejores = {}, [], {}
    for (mk, tf), g in D.items():
        if len(g) < 400:
            continue
        bpy = anual(g.index) if tf != "1d" else (252 if mk != "BTC" else 365)
        corte = pd.Timestamp(CORTE[mk]) if tf == "1d" or mk == "BTC" else g.index[len(g) // 2]
        bh = g["c"].pct_change().fillna(0)
        vol_bh = bh.std() * np.sqrt(bpy)
        m_bh = {"todo": metricas(bh, bpy), "entreno": metricas(bh[bh.index < corte], bpy), "prueba": metricas(bh[bh.index >= corte], bpy)}
        log(f"\n══════ {mk} {tf} — comprar y mantener: {m_bh['todo']} | prueba {m_bh['prueba']} ══════")
        filas = []
        for nombre, fn in sistemas(tf, mk).items():
            try:
                pos = fn(g)
            except Exception as e:
                log(f"   ⚠️ {nombre}: {str(e)[:100]}")
                continue
            r = rets(g, pos, COSTE[mk])
            # escala calculada SOLO con el entreno (no mira el futuro)
            v_e = r[r.index < corte].std() * np.sqrt(bpy)
            k = min(3.0, vol_bh / v_e) if v_e > 0 else 1.0
            rs = r * k
            f = {"n": nombre, "expo": round(float(np.mean(np.abs(np.nan_to_num(pos)) > 0)), 2), "lev": round(k, 2),
                 "tal_cual": metricas(r, bpy), "todo": metricas(rs, bpy),
                 "entreno": metricas(rs[rs.index < corte], bpy), "prueba": metricas(rs[rs.index >= corte], bpy), "_r": rs}
            filas.append(f)
        filas.sort(key=lambda f: -(f["entreno"].get("sharpe") or -9))
        for f in filas[:10]:
            e, p, t = f["entreno"], f["prueba"], f["todo"]
            log(f"{f['n']:22s} expo {f['expo']:.0%} x{f['lev']} | ENTRENO sharpe {e.get('sharpe')} cagr {e.get('cagr')} dd {e.get('maxdd')} "
                f"| PRUEBA sharpe {p.get('sharpe')} cagr {p.get('cagr')} dd {p.get('maxdd')} | tal cual {f['tal_cual'].get('cagr')} dd {f['tal_cual'].get('maxdd')}")
        buenos = [f for f in filas if (f["entreno"].get("sharpe") or 0) > max(0.3, m_bh["entreno"].get("sharpe") or 0)
                  and (f["prueba"].get("sharpe") or 0) > max(0.3, m_bh["prueba"].get("sharpe") or 0)]
        log(f"→ baten a comprar y mantener en ENTRENO y PRUEBA: {[f['n'] for f in buenos]}")
        top = filas[:4]
        bloques.append({"titulo": f"{mk} {tf}", "series": [{"n": "Comprar y mantener", "curva": curva(bh)}] + [{"n": f["n"], "curva": curva(f["_r"])} for f in top],
                        "filas": [{"n": "Comprar y mantener", "m": m_bh["todo"], "e": m_bh["entreno"].get("sharpe"), "p": m_bh["prueba"].get("sharpe")}] +
                                 [{"n": f"{f['n']} (x{f['lev']})", "m": f["todo"], "e": f["entreno"].get("sharpe"), "p": f["prueba"].get("sharpe")} for f in filas[:10]]})
        if buenos:
            mejores[(mk, tf)] = buenos[0]
        res[f"{mk} {tf}"] = {"comprar_mantener": m_bh, "sistemas": [{k: v for k, v in f.items() if k != "_r"} for f in filas], "baten_bh": [f["n"] for f in buenos]}
    # cartera: mejor del Nasdaq diario + mejor de BTC (diario o 4h), mitad y mitad de riesgo
    combo = [mejores.get(("QQQ", "1d")), mejores.get(("BTC", "1d")) or mejores.get(("BTC", "4h"))]
    combo = [c for c in combo if c is not None]
    if len(combo) == 2:
        R = pd.concat([c["_r"].resample("D").apply(lambda x: (1 + x).prod() - 1) for c in combo], axis=1, sort=True)
        R = R[R.index >= max(c["_r"].index[0] for c in combo)].fillna(0)
        rc = R.mean(axis=1) * 1.3
        m = metricas(rc, 365)
        log(f"\nCARTERA {[c['n'] for c in combo]}: {m}")
        res["cartera"] = {"sistemas": [c["n"] for c in combo], "metricas": m}
        bloques.insert(0, {"titulo": "Cartera: Nasdaq + Bitcoin", "series": [{"n": "Cartera", "curva": curva(rc)}], "filas": [{"n": " + ".join(c["n"] for c in combo), "m": m}]})
    informe(bloques)
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()
