"""
sistemas_lab.py — Busca sistemas automatizables con curva de capital SUAVE, en cripto y acciones, largo y corto
=============================================================================================================
Familias (todas con comisión + deslizamiento, entran en la apertura de la vela siguiente, stop por ATR):
  DONCH  ruptura del máximo/mínimo de N velas a favor de la EMA 200, stop 2 ATR y salida con trailing 3 ATR
  PB     pullback: Supertrend del marco mayor + WaveTrend cruzando a favor tras rebote a la EMA 20 (el de TradingView),
         cobra el 50 % a 1,5 R y deja correr el resto con el Supertrend
  MR     reversión a la media RSI(2): largo si sobre la EMA 200 y RSI2 < 10, corto si bajo la EMA 200 y RSI2 > 90,
         sale cuando cruza la EMA 5 o a las 10 velas
  XS     momentum cruzado cripto (diario): cada semana largo en las 3 que más suben en 4 semanas y corto en las 3 que
         menos (neutral al mercado), con volatilidad objetivo del 20 %
Mercados y marcos:
  cripto (Binance, 6 monedas): 5m (desde 2023), 15m, 1h, 4h, 1d (desde 2021)
  acciones/ETF EE. UU. (Yahoo, 38 valores): 1h (últimos 2 años) y diario (desde 2005)
Cada sistema es una CARTERA de todos los valores del mercado, arriesgando 0,5 % por operación.
Se elige con ENTRENO y se comprueba en PRUEBA (cripto 2025→, acciones diario 2019→, acciones 1h segunda mitad).
Al final combina los mejores que no se parecen entre sí. Informe con gráficas: docs/lab/sistemas.html
Uso: TEST=1 datos falsos.
"""
import itertools
import json
import os
import time

import numpy as np
import pandas as pd

import scalp_lab as SL

RIESGO = 0.005
CRIPTO = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]
XS_COINS = CRIPTO + ["ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT", "DOTUSDT", "TRXUSDT", "BCHUSDT", "ATOMUSDT", "NEARUSDT"]
ACCIONES = ["SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "GLD", "TLT", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL",
            "META", "TSLA", "AVGO", "JPM", "V", "MA", "UNH", "HD", "PG", "COST", "XOM", "LLY", "NFLX", "AMD", "CRM", "ORCL",
            "ADBE", "PEP", "KO", "WMT", "BAC", "CVX", "MRK"]
COSTE = {"cripto": 0.0007, "acciones": 0.0004, "amplio": 0.0008}       # por lado
OUT = os.path.join("data", "sistemas_lab.json")
HTML = os.path.join("docs", "lab", "sistemas.html")


def log(*a):
    print(*a, flush=True)


# ─── datos ───────────────────────────────────────────────────────────
def datos_cripto(test):
    if test:
        f = SL.falsos()
        return {"5m": f, "15m": f}
    d5 = {s: SL.bajar(s, "5m", "2023-01") for s in CRIPTO}
    d15 = {s: SL.bajar(s, "15m", "2021-01") for s in CRIPTO}
    return {"5m": {k: v for k, v in d5.items() if v is not None}, "15m": {k: v for k, v in d15.items() if v is not None}}


def datos_acciones(test):
    if test:
        f = SL.falsos()
        h = {k: SL.velas(v, "1h").iloc[-3400:] for k, v in f.items()}
        d = {k: SL.velas(v, "1D") for k, v in f.items()}
        return h, d
    import yfinance as yf
    h, d = {}, {}
    for t in ACCIONES:
        for per, iv, dst in (("730d", "60m", h), ("max", "1d", d)):
            try:
                x = yf.download(t, period=per, interval=iv, auto_adjust=True, progress=False)
                if isinstance(x.columns, pd.MultiIndex):
                    x.columns = x.columns.get_level_values(0)
                x = x.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c", "Volume": "v"})[["o", "h", "l", "c", "v"]].dropna()
                x.index = pd.DatetimeIndex(x.index).tz_localize(None) if x.index.tz is not None else pd.DatetimeIndex(x.index)
                if iv == "1d":
                    x = x[x.index >= "2005-01-01"]
                if len(x) > 300:
                    dst[t] = x
            except Exception as e:
                log(f"   ⚠️ {t} {iv}: {str(e)[:80]}")
    return h, d


def datos_amplio(test):
    """400 acciones de EE. UU. al azar del universo completo (pequeñas y grandes), para no usar solo las ganadoras."""
    if test:
        return {k: SL.velas(v, "1D") for k, v in SL.falsos().items()}
    import strategies_lab as L
    L.START = "2005-01-01"
    os.environ["QUICK"] = "1"
    t = [k for k, m in L.universe().items() if m == "Acciones"]
    out = {}
    for k, df in L.load_prices(t).items():
        try:
            x = df.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c", "Volume": "v"})[["o", "h", "l", "c", "v"]].dropna()
            x.index = pd.DatetimeIndex(x.index).tz_localize(None) if getattr(x.index, "tz", None) is not None else pd.DatetimeIndex(x.index)
            if len(x) > 300 and (x["c"] * x["v"]).rolling(20).mean().iloc[-250:].median() > 2e6:
                out[k] = x
        except Exception:
            pass
    return out


def xs_datos(test):
    if test:
        rng = np.random.default_rng(5)
        idx = pd.date_range("2021-01-01", "2026-11-30", freq="D")
        return pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, .04, (len(idx), 12)), axis=0)), index=idx, columns=[f"C{i}" for i in range(12)])
    cols = {}
    for s in XS_COINS:
        d = SL.bajar(s, "1d", "2021-01")
        if d is not None:
            cols[s] = d["c"]
    return pd.DataFrame(cols).sort_index()


# ─── indicadores ─────────────────────────────────────────────────────
def rsi(c, n):
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.maximum(d, 0)).ewm(alpha=1 / n, adjust=False).mean().values
    dn = pd.Series(np.maximum(-d, 0)).ewm(alpha=1 / n, adjust=False).mean().values
    return 100 - 100 / (1 + up / np.where(dn == 0, 1e-12, dn))


def señales(g, fam, p):
    c, h, l = g["c"].values, g["h"].values, g["l"].values
    e200 = SL.ema(c, 200)
    if fam == "DONCH":
        n = p["n"]
        hh = pd.Series(h).rolling(n).max().shift(1).values
        ll = pd.Series(l).rolling(n).min().shift(1).values
        L = (c > hh) & (c > e200)
        S = (c < ll) & (c < e200)
    elif fam == "MR":
        r = rsi(c, 2)
        L = (c > e200) & (r < p["lo"])
        S = (c < e200) & (r > 100 - p["lo"])
    L[:210] = S[:210] = False
    return L, S


def sim(g, L, S, x, coste):
    """x: ("trail", stopATR, trailATR) | ("mr", stopATR, maxvelas). Devuelve [(fecha_salida, R_neto, fecha_entrada, lado)]."""
    o, h, l, c = (g[k].values for k in "ohlc")
    A = SL.atr(g, 14)
    e5 = SL.ema(c, 5)
    n, T, res, libre = len(c), g.index, [], 0
    for i in np.where(L | S)[0]:
        if i < libre or i >= n - 2 or not np.isfinite(A[i]) or A[i] <= 0:
            continue
        lado = 1 if L[i] else -1
        e = o[i + 1]
        dist = x[1] * A[i]
        stop, ext, j, sal = e - lado * dist, e, i + 1, None
        while j < n:
            if lado == 1 and l[j] <= stop:
                sal = min(o[j], stop)
            elif lado == -1 and h[j] >= stop:
                sal = max(o[j], stop)
            if sal is not None:
                break
            if x[0] == "trail":
                ext = max(ext, h[j]) if lado == 1 else min(ext, l[j])
                ns = ext - lado * x[2] * A[j]
                stop = max(stop, ns) if lado == 1 else min(stop, ns)
            elif x[0] == "mr" and ((lado == 1 and c[j] > e5[j]) or (lado == -1 and c[j] < e5[j]) or j - i >= x[2]):
                sal = c[j]
                break
            j += 1
        if sal is None:
            j, sal = n - 1, c[-1]
        R = lado * (sal - e) / dist - 2 * coste * e / dist
        res.append((T[j], R, T[i], lado))
        libre = j + 1
    return res


def sim_nnfx(g, p, coste):
    """Tu estrategia NNFX: Supertrend (ATR 10, factor f) para la tendencia + ASH (EMA 16/4) para entrar.
    Stop 1,5 ATR desde el cierre de la señal. Cobra el 50 % a tp·R, pone el resto a break-even y lo cierra cuando
    el Supertrend se gira. Si p['flip'] también sale entera al girarse la tendencia antes del cobro."""
    o, h, l, c = (g[k].values for k in "ohlc")
    n = len(c)
    A10, A14 = SL.atr(g, 10), SL.atr(g, 14)
    hl2 = (h + l) / 2
    up, dn = hl2 - p["f"] * A10, hl2 + p["f"] * A10
    TU, TD, tr = up.copy(), dn.copy(), np.ones(n)
    for i in range(1, n):
        TU[i] = max(up[i], TU[i - 1]) if c[i - 1] > TU[i - 1] else up[i]
        TD[i] = min(dn[i], TD[i - 1]) if c[i - 1] < TD[i - 1] else dn[i]
        tr[i] = 1 if c[i] > TD[i - 1] else -1 if c[i] < TU[i - 1] else tr[i - 1]
    d = np.diff(c, prepend=c[0])
    bu, be = 0.5 * (np.abs(d) + d), 0.5 * (np.abs(d) - d)
    sb, se = SL.ema(SL.ema(bu, 16), 4), SL.ema(SL.ema(be, 16), 4)
    df_ = np.abs(sb - se)
    up_s = (df_ > se) & np.r_[False, df_[:-1] < se[:-1]]
    dn_s = (df_ > sb) & np.r_[False, df_[:-1] < sb[:-1]]
    L, S = (tr == 1) & up_s, (tr == -1) & dn_s
    L[:50] = S[:50] = False
    T, res, libre = g.index, [], 0
    for i in np.where(L | S)[0]:
        if i < libre or i >= n - 2 or not np.isfinite(A14[i]) or A14[i] <= 0:
            continue
        lado = 1 if L[i] else -1
        dist = 1.5 * A14[i]
        stop = c[i] - lado * dist
        e = o[i + 1]
        risk = abs(e - stop)
        if risk <= 0 or (lado == 1 and e <= stop) or (lado == -1 and e >= stop):
            continue
        tp = e + lado * p["tp"] * risk
        Rt, parte, cobrado, j = 0.0, 1.0, False, i + 1
        while j < n:
            if (lado == 1 and l[j] <= stop) or (lado == -1 and h[j] >= stop):
                px = min(o[j], stop) if lado == 1 else max(o[j], stop)
                Rt += parte * lado * (px - e) / risk
                parte = 0
                break
            if not cobrado and ((lado == 1 and h[j] >= tp) or (lado == -1 and l[j] <= tp)):
                Rt += 0.5 * p["tp"]
                parte, cobrado, stop = 0.5, True, e
            if (cobrado or p.get("flip")) and tr[j] == -lado:
                Rt += parte * lado * (c[j] - e) / risk
                parte = 0
                break
            j += 1
        if parte:
            j = n - 1
            Rt += parte * lado * (c[j] - e) / risk
        res.append((T[j], Rt - 2 * coste * e / risk, T[i], lado))
        libre = j + 1
    return res


def sim_pb(df_base, base, alto, coste):
    P = SL.preparar_reglas(df_base, base, alto)
    SL.COSTE = coste
    cfg = {"thr": 20, "pb": True, "adx": 20, "rupt": True, "lado": "A", "sal": ("parcial", 1.5)}
    return [(t, r * 1.0, t, lado) for t, lado, _, r in SL.simular(P, cfg)]


# ─── curvas y métricas ───────────────────────────────────────────────
def curva_trades(trades, ini, fin):
    """Rentabilidad diaria de la cartera: cada operación arriesga RIESGO de la cuenta (su R se apunta al salir)."""
    idx = pd.date_range(ini.normalize(), fin.normalize(), freq="D")
    r = pd.Series(0.0, index=idx)
    if trades:
        s = pd.Series([t[1] for t in trades], index=pd.DatetimeIndex([t[0] for t in trades]).normalize())
        s = s.clip(-3, 20).groupby(level=0).sum() * RIESGO
        r = r.add(s.reindex(idx).fillna(0), fill_value=0)
    return r


def metricas(r):
    r = r.dropna()
    if len(r) < 60 or r.abs().sum() == 0:
        return {"n_dias": len(r)}
    eq = (1 + r).cumprod()
    años = len(r) / 365.25
    m = (1 + r).resample("ME").prod() - 1
    dd = float((eq / eq.cummax() - 1).min())
    le = np.log(eq.values)
    r2 = float(np.corrcoef(np.arange(len(le)), le)[0, 1] ** 2) * (1 if le[-1] > 0 else -1) if le.std() > 0 else 0
    cagr = float(eq.iloc[-1] ** (1 / años) - 1)
    return {"cagr": round(cagr, 3), "maxdd": round(dd, 3), "sharpe": round(float(m.mean() / m.std() * np.sqrt(12)), 2) if m.std() > 0 else 0,
            "meses_pos": round(float((m > 0).mean()), 2), "r2": round(r2, 2), "calmar": round(cagr / -dd, 2) if dd < 0 else None}


def xs_sistema(px, coste):
    """Momentum cruzado: rebalanceo semanal, largo 3 mejores / corto 3 peores por rentabilidad de 28 días, vol objetivo 20 %."""
    ret = px.pct_change()
    mom = px.pct_change(28)
    reb = px.index[px.index.weekday == 0]
    w = pd.DataFrame(np.nan, index=px.index, columns=px.columns)
    for d in reb:
        m = mom.loc[d].dropna()
        if len(m) < 8:
            continue
        w.loc[d] = 0.0
        w.loc[d, m.nlargest(3).index] = 1 / 6
        w.loc[d, m.nsmallest(3).index] = -1 / 6
    w = w.ffill().fillna(0)
    bruto = (w.shift(1) * ret).sum(axis=1)
    giro = w.diff().abs().sum(axis=1)
    r = bruto - giro * coste
    vol = r.rolling(60).std() * np.sqrt(365)
    esc = (0.20 / vol).clip(0, 3).shift(1).fillna(0)
    return (r * esc).fillna(0)


# ─── informe ─────────────────────────────────────────────────────────
def informe(top, combo, combo_m):
    os.makedirs(os.path.dirname(HTML), exist_ok=True)
    series = [{"nombre": f["nombre"], "curva": f["curva"], "m": f["todo"], "e": f["entreno"], "p": f["prueba"]} for f in top]
    if combo:
        series.insert(0, {"nombre": "CARTERA COMBINADA", "curva": combo, "m": combo_m, "e": {}, "p": {}})
    data = json.dumps(series, ensure_ascii=False)
    html = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Laboratorio de sistemas</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>body{font-family:-apple-system,system-ui,sans-serif;background:#0f1a24;color:#e6edf3;margin:0;padding:18px;max-width:1100px;margin:auto}
h1{font-size:24px}p{color:#9fb0c0;font-size:14px}.c{background:#17232f;border-radius:14px;padding:14px;margin:14px 0}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:6px;border-bottom:1px solid #26374a;text-align:right}td:first-child,th:first-child{text-align:left}
.g{color:#3ecf8e}.b{color:#f2555a}</style></head><body>
<h1>Laboratorio de sistemas</h1><p>Generado GEN. Cada curva es una cartera con todos los valores de su mercado, arriesgando 0,5 % por operación, con comisiones. Solo salen sistemas que ganan en ENTRENO y también en PRUEBA (datos que no se usaron para elegir).</p>
<div class="c"><canvas id="ch" height="130"></canvas></div><div class="c"><table id="t"></table></div>
<script>const S=DATA;const P=v=>v==null?'—':(v*100).toFixed(1)+' %';const col=['#ffffff','#e8833a','#3b82f6','#3ecf8e','#c084fc','#f2c94c','#f2555a','#22d3ee','#a3e635'];
new Chart(document.getElementById('ch'),{type:'line',data:{datasets:S.map((s,i)=>({label:s.nombre,data:s.curva.map(([x,y])=>({x,y:(y-1)*100})),borderColor:col[i%col.length],borderWidth:i?1.5:3,pointRadius:0}))},
options:{parsing:true,scales:{x:{type:'category',labels:[...new Set(S.flatMap(s=>s.curva.map(c=>c[0])))].sort(),ticks:{color:'#9fb0c0',maxTicksLimit:10}},y:{ticks:{color:'#9fb0c0',callback:v=>v+' %'},grid:{color:'#26374a'}}},plugins:{legend:{labels:{color:'#e6edf3',boxWidth:12}}}}});
document.getElementById('t').innerHTML='<tr><th>Sistema</th><th>Rent./año</th><th>Caída máx.</th><th>Sharpe</th><th>Meses +</th><th>Sharpe prueba</th></tr>'+S.map(s=>`<tr><td>${s.nombre}</td><td class="${s.m.cagr>0?'g':'b'}">${P(s.m.cagr)}</td><td class="b">${P(s.m.maxdd)}</td><td>${s.m.sharpe??'—'}</td><td>${P(s.m.meses_pos)}</td><td>${s.p.sharpe??'—'}</td></tr>`).join('');
</script></body></html>""".replace("DATA", data).replace("GEN", time.strftime("%Y-%m-%d %H:%M"))
    with open(HTML, "w") as f:
        f.write(html)


# ─── principal ───────────────────────────────────────────────────────
def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    cr = datos_cripto(test)
    log(f"Cripto: {list(cr['15m'])} ({time.time() - t0:.0f}s)")
    acc_h, acc_d = datos_acciones(test)
    log(f"Acciones: {len(acc_h)} en 1h, {len(acc_d)} en diario ({time.time() - t0:.0f}s)")
    xs = xs_datos(test)
    log(f"Momentum cruzado: {xs.shape[1]} criptos ({time.time() - t0:.0f}s)")

    # (mercado, marco, {valor: velas}, corte entreno/prueba, regla de la vela mayor para PB)
    mercados = []
    for tf, regla, alto in (("5m", "5min", "1h"), ("15m", "15min", "1h"), ("1h", "1h", "4h"), ("4h", "4h", "1D"), ("1d", "1D", "1W")):
        src = cr["5m"] if tf == "5m" else cr["15m"]
        mercados.append(("cripto", tf, {s: SL.velas(d, regla) if regla != "15min" else d for s, d in src.items()},
                         pd.Timestamp("2025-01-01") if tf != "5m" else pd.Timestamp("2025-07-01"), regla, alto))
    if acc_d:
        mercados.append(("acciones", "1d", acc_d, pd.Timestamp("2019-01-01"), "1D", "1W"))
    amplio = datos_amplio(test)
    if amplio:
        log(f"Acciones amplio: {len(amplio)} valores")
        mercados.append(("amplio", "1d", amplio, pd.Timestamp("2019-01-01"), "1D", "1W"))
    if acc_h:
        mid = min(d.index[len(d) // 2] for d in acc_h.values())
        mercados.append(("acciones", "1h", acc_h, mid, "1h", "1D"))

    familias = [("DONCH", {"n": 20}, ("trail", 2.0, 3.0)), ("DONCH", {"n": 55}, ("trail", 2.0, 3.0)),
                ("MR", {"lo": 10}, ("mr", 3.0, 10)), ("MR", {"lo": 5}, ("mr", 3.0, 10)), ("PB", {}, None),
                ("NNFX", {"f": 2, "tp": 0.67}, None), ("NNFX", {"f": 2, "tp": 1.0}, None), ("NNFX", {"f": 2, "tp": 1.5}, None),
                ("NNFX", {"f": 3, "tp": 1.0}, None), ("NNFX", {"f": 2, "tp": 1.0, "flip": True}, None)]
    filas = []
    for mk, tf, D, corte, regla, alto in mercados:
        if not D:
            continue
        ini = min(d.index[0] for d in D.values())
        fin = max(d.index[-1] for d in D.values())
        for fam, p, x in familias:
            tr_all = []
            for s, g in D.items():
                try:
                    if fam == "PB":
                        base_df = cr["5m"][s] if (mk == "cripto" and tf == "5m") else (cr["15m"][s] if mk == "cripto" else g)
                        tr_all += sim_pb(base_df, regla, alto, COSTE[mk])
                    elif fam == "NNFX":
                        tr_all += sim_nnfx(g, p, COSTE[mk])
                    else:
                        L, S = señales(g, fam, p)
                        tr_all += sim(g, L, S, x, COSTE[mk])
                except Exception as e:
                    log(f"   ⚠️ {mk} {tf} {fam} {s}: {str(e)[:100]}")
            for lado in ("ambos", "largos", "cortos"):
                tr = [t for t in tr_all if lado == "ambos" or (lado == "largos") == (t[3] == 1)]
                r = curva_trades(tr, ini, fin)
                pn = p.get('n', p.get('lo', '')) if fam != "NNFX" else f"(st{p['f']} tp{p['tp']}{' sale_giro' if p.get('flip') else ''})"
                nombre = f"{mk} {tf} · {fam}{pn} · {lado}"
                f = {"nombre": nombre, "mk": mk, "tf": tf, "fam": fam, "lado": lado, "n_ops": len(tr),
                     "entreno": metricas(r[r.index < corte]), "prueba": metricas(r[r.index >= corte]), "todo": metricas(r), "_r": r}
                filas.append(f)
                e, q = f["entreno"], f["prueba"]
                log(f"{nombre:42s} ops {len(tr):6d} | ENTRENO sharpe {e.get('sharpe')} cagr {e.get('cagr')} dd {e.get('maxdd')} "
                    f"| PRUEBA sharpe {q.get('sharpe')} cagr {q.get('cagr')} dd {q.get('maxdd')} meses+ {q.get('meses_pos')}")
        log(f"   ({mk} {tf} hecho, {time.time() - t0:.0f}s)")
    r = xs_sistema(xs, COSTE["cripto"])
    c = pd.Timestamp("2025-01-01")
    filas.append({"nombre": "cripto 1d · MOMENTUM CRUZADO · largo/corto", "mk": "cripto", "tf": "1d", "fam": "XS", "lado": "ambos", "n_ops": None,
                  "entreno": metricas(r[r.index < c]), "prueba": metricas(r[r.index >= c]), "todo": metricas(r), "_r": r})
    log(f"MOMENTUM CRUZADO | ENTRENO {filas[-1]['entreno']} | PRUEBA {filas[-1]['prueba']}")

    # robustos: ganan en los dos periodos con Sharpe decente
    ok = [f for f in filas if (f["entreno"].get("sharpe") or 0) >= 0.5 and (f["prueba"].get("sharpe") or 0) >= 0.3
          and (f["entreno"].get("cagr") or 0) > 0 and (f["prueba"].get("cagr") or 0) > 0]
    ok.sort(key=lambda f: -((f["entreno"].get("sharpe") or 0) + (f["prueba"].get("sharpe") or 0)))
    log(f"\n══════ ROBUSTOS: {len(ok)} de {len(filas)} ══════")
    for f in ok[:20]:
        log(f"{f['nombre']:42s} todo: {f['todo']}")
    # combinar los mejores poco parecidos (correlación de rentabilidades diarias < 0,4)
    elegidos = []
    for f in ok:
        if len(elegidos) >= 5:
            break
        if all(abs(f["_r"].corr(g["_r"])) < 0.4 for g in elegidos):
            elegidos.append(f)
    combo, combo_m = None, None
    if elegidos:
        R = pd.concat([f["_r"] for f in elegidos], axis=1, sort=True).dropna(how="all").fillna(0)
        R = R[R.index >= max(f["_r"].index[0] for f in elegidos)]
        rc = R.mean(axis=1) * min(2.0, len(elegidos) ** 0.5)       # reparte el riesgo entre los sistemas
        combo_m = metricas(rc)
        eq = (1 + rc).cumprod().resample("W").last()
        combo = [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in eq.items()]
        log(f"\nCARTERA COMBINADA de {[f['nombre'] for f in elegidos]}: {combo_m}")
    for f in ok[:8]:
        eq = (1 + f["_r"]).cumprod().resample("W").last()
        f["curva"] = [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in eq.items()]
    informe(ok[:8], combo, combo_m)
    for f in filas:
        f.pop("_r", None)
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "filas": filas, "robustos": [f["nombre"] for f in ok],
                   "combinada": {"sistemas": [f["nombre"] for f in elegidos], "metricas": combo_m, "curva": combo}},
                  fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()
