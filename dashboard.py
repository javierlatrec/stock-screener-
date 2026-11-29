"""
dashboard.py — Web principal del Radar (docs/index.html)
===========================================================
Une en una sola página:  radar.json (largos/cortos) · intel.json (régimen, sectores,
insiders, SEC, noticias, catalizadores, squeeze, congresistas, cripto) · sectors.json.
La tabla antigua de señales CB sigue en docs/senales.html (html_generator.py).

Uso: python3 dashboard.py   (después de radar.py e intel.py)
"""

import hashlib
import json
import os

DATA_DIR = "data"
OUT = os.path.join("docs", "index.html")
PASSWORD = "1234"


def load(name, default):
    try:
        with open(os.path.join(DATA_DIR, name)) as f:
            return json.load(f)
    except Exception:
        return default


WEB_DATA = os.path.join("docs", "data")


def _clean(v):
    if v is None:
        return None
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    return v


def write_details():
    """Ficha de empresa + resumen del negocio, repartidas por letra (la web solo baja la que necesita)."""
    import pandas as pd
    det = {}
    try:
        uf = pd.read_csv(os.path.join(DATA_DIR, "universe_full.csv"))
        for r in uf.to_dict("records"):
            if isinstance(r.get("long_summary"), str):
                det.setdefault(r["ticker"], {})["s"] = r["long_summary"][:700]
    except Exception:
        pass
    keys = ["float_shares", "shares_short", "days_to_cover", "short_pct_float", "short_change", "short_date", "inst_pct",
            "insider_pct", "rec_key", "rec_mean", "n_analysts", "target_mean", "rev_growth", "eps_growth", "profit_margin",
            "debt_eq", "pe", "pe_fwd", "market_cap", "industry", "country", "website", "long_name", "updated", "currency"]
    try:
        pf = pd.read_csv(os.path.join(DATA_DIR, "profiles.csv"))
        for r in pf.to_dict("records"):
            d = det.setdefault(r["ticker"], {})
            d["p"] = {k: _clean(r.get(k)) for k in keys if _clean(r.get(k)) is not None}
            if isinstance(r.get("summary"), str):
                d["s"] = r["summary"][:700]
    except Exception:
        pass
    shards = {}
    for t, d in det.items():
        k = t[0].upper() if t[0].isalnum() else "_"
        shards.setdefault(k, {})[t] = d
    os.makedirs(os.path.join(WEB_DATA, "detail"), exist_ok=True)
    for k, v in shards.items():
        with open(os.path.join(WEB_DATA, "detail", f"{k}.json"), "w") as f:
            json.dump(v, f, separators=(",", ":"), default=str)
    print(f"  fichas: {len(det)} empresas en {len(shards)} archivos")


def build():
    os.makedirs(WEB_DATA, exist_ok=True)
    for src, dst in (("intel.json", "intel.json"), ("radar_backtest.json", "bt.json"), ("insider_backtest.json", "bi.json")):
        with open(os.path.join(WEB_DATA, dst), "w") as f:
            json.dump(load(src, {}), f, separators=(",", ":"), default=str)
    if not os.path.exists(os.path.join(WEB_DATA, "radar.json")):
        legacy = load("radar.json", {"results": []})
        with open(os.path.join(WEB_DATA, "radar.json"), "w") as f:
            json.dump(legacy, f, separators=(",", ":"))
    write_details()
    from datetime import datetime
    version = datetime.now().strftime("%Y%m%d%H%M")
    html = TEMPLATE.replace("__VERSION__", version).replace("__PWD__", hashlib.sha256(PASSWORD.encode()).hexdigest())
    with open(OUT, "w") as f:
        f.write(html)
    print(f"✅ {OUT} ({len(html) // 1024} KB) + datos en {WEB_DATA}/")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Radar</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap" rel="stylesheet">
<style>
:root{--bg:#0B0E14;--bg2:#0E121A;--card:#131823;--line:#1F2633;--chip:#1C2330;--tx:#E6E9EF;--mut:#8A93A6;--soft:#C9CFDA;
--acc:#F5B942;--up:#5BD6A0;--dn:#FB8B6E;--upbg:#123526;--dnbg:#3A1D16;--accbg:#2A2210}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 Inter,system-ui,sans-serif}
[data-theme=light]{--bg:#F4F6F9;--bg2:#FFFFFF;--card:#FFFFFF;--line:#E2E6EC;--chip:#EEF1F5;--tx:#141821;--mut:#566072;--soft:#2E3542;
--acc:#F2B33D;--up:#0E7C55;--dn:#C03A12;--upbg:#DFF3EA;--dnbg:#FCE7DE;--accbg:#FDF1D6;--link:#1D4ED8}
:root{--link:#8AB4FF}
[data-theme=light] .acc{color:#8A5A00}[data-theme=light] .tag.C,[data-theme=light] .chip.w{color:#7A4F00}
[data-theme=light] .card{box-shadow:0 1px 2px rgba(16,24,40,.05)}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}
.themebtn{background:var(--card);border:1px solid var(--line);color:var(--tx);border-radius:8px;width:38px;height:38px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center}
.search{width:220px}
tr.click{cursor:pointer}tr.click:hover td{background:var(--chip)}
h1,h2,h3,.num{font-family:'Space Grotesk',sans-serif}
h2{margin:0;font-size:22px}h3{margin:0 0 10px;font-size:16px}
header{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;padding:14px 28px;border-bottom:1px solid var(--line);background:var(--bg2);position:sticky;top:0;z-index:20}
.logo{display:flex;align-items:center;gap:10px;font-family:'Space Grotesk';font-weight:700;font-size:20px}
.logo i{width:32px;height:32px;border-radius:8px;background:var(--acc);display:inline-flex;align-items:center;justify-content:center}
nav{display:flex;flex-wrap:wrap;gap:3px;background:var(--card);border-radius:10px;padding:4px}
nav button{background:none;border:0;color:var(--soft);padding:8px 12px;border-radius:8px;font:inherit;cursor:pointer}
nav button.on{background:var(--acc);color:#0B0E14;font-weight:600}
main{max-width:1400px;margin:0 auto;padding:22px 28px 60px}
.row{display:flex;flex-wrap:wrap;gap:20px}.grow{flex:999 1 620px;min-width:0}.side{flex:1 1 340px;min-width:0}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
.stack{display:flex;flex-direction:column;gap:14px}
.grid6{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.mut{color:var(--mut)}.small{font-size:12px}.up{color:var(--up)}.dn{color:var(--dn)}.acc{color:var(--acc)}
.chip{display:inline-block;font-size:12px;background:var(--chip);color:var(--soft);border-radius:999px;padding:3px 10px;margin:2px 4px 2px 0}
.chip.w{background:var(--accbg);color:var(--acc)}
.tag{font-size:11px;font-weight:700;padding:3px 8px;border-radius:6px;display:inline-block}
.tag.L{background:var(--upbg);color:var(--up)}.tag.S{background:var(--dnbg);color:var(--dn)}.tag.N{background:var(--chip);color:var(--soft)}.tag.C{background:var(--accbg);color:var(--acc)}
.idea{display:flex;flex-wrap:wrap;gap:18px;align-items:center;cursor:pointer}.idea:hover{border-color:#334055}
.ring{width:72px;height:72px;border-radius:50%;display:flex;align-items:center;justify-content:center;flex:0 0 auto}
.ring div{width:58px;height:58px;border-radius:50%;background:var(--card);display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:'Space Grotesk';font-size:21px;font-weight:700}
.ring small{font-size:10px;color:var(--mut);font-family:Inter}
.plan{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;flex:0 1 330px}
.plan div{background:var(--bg2);border-radius:10px;padding:9px}.plan b{display:block}
.btn{background:var(--chip);color:var(--soft);border:1px solid var(--line);border-radius:8px;padding:8px 14px;font:inherit;cursor:pointer}
.btn.on{background:var(--acc);color:#0B0E14;border-color:var(--acc);font-weight:600}
input,select{background:var(--chip);color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit}
table{width:100%;border-collapse:collapse;font-size:13px}th{color:var(--mut);font-weight:500;text-align:left;padding:8px;border-bottom:1px solid var(--line)}
td{padding:8px;border-top:1px solid var(--line)}.tw{overflow-x:auto}
.li{padding:10px 0;border-top:1px solid var(--line)}.li:first-of-type{border-top:0}
.heat{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:6px}
.heat div{border-radius:8px;padding:10px;min-height:62px}
.quad{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px}
.banner{display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between}
.dot{width:10px;height:10px;border-radius:50%;display:inline-block;margin-right:6px}
.empty{color:var(--mut);font-size:13px;padding:12px;background:var(--bg2);border-radius:10px}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.7);display:none;align-items:flex-start;justify-content:center;padding:30px 12px;overflow:auto;z-index:50}
.modal.open{display:flex}.modal>div{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px;max-width:980px;width:100%}
.kv{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid var(--line)}.kv b{text-align:right}
#gate{position:fixed;inset:0;background:var(--bg);display:flex;align-items:center;justify-content:center;z-index:100}
.hide{display:none!important}
@media(max-width:700px){header{padding:12px}main{padding:16px 12px}}
</style>
</head>
<body>
<div id="gate"><div class="card" style="width:300px;text-align:center">
  <div class="logo" style="justify-content:center;margin-bottom:14px"><i>◎</i>Radar</div>
  <label class="small mut" for="pw">Contraseña</label><br>
  <input id="pw" type="password" style="width:100%;margin:8px 0" onkeydown="if(event.key==='Enter')login()">
  <button class="btn on" style="width:100%" onclick="login()">Entrar</button>
  <div id="pwErr" class="small dn" style="margin-top:8px"></div>
</div></div>

<header>
  <div class="logo"><i><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#0B0E14" stroke-width="2.5" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 3v4M21 12h-4"/></svg></i>Radar</div>
  <nav id="nav"></nav>
  <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
    <select id="mkt" onchange="setMkt(this.value)" aria-label="Mercado"></select>
    <input class="search" id="q" list="tickers" placeholder="Buscar ticker o empresa…" aria-label="Buscar ticker o empresa" onkeydown="if(event.key==='Enter')searchGo()" onchange="searchGo()">
    <datalist id="tickers"></datalist>
    <button class="themebtn" onclick="toggleTheme()" aria-label="Cambiar modo claro u oscuro" title="Modo claro / oscuro"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg></button>
    <span class="small mut" id="scanDate"></span>
  </div>
</header>
<main id="app"></main>

<div class="modal" id="modal" onclick="if(event.target.id==='modal')closeModal()"><div id="modalBody"></div></div>

<script>
const PWD = "__PWD__", VERSION = "__VERSION__";
let D = {}, R = {}, I = {}, RES = [], byT = {}, BT = {}, BI = {}, DET = {}, LOADED = {};
// tema guardado (antes de pintar)
try { const th = localStorage.getItem('radarTheme'); if (th) document.documentElement.dataset.theme = th; } catch (e) {}
function toggleTheme() {
  const t = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = t; try { localStorage.setItem('radarTheme', t); } catch (e) {} render();
}
const isLight = () => document.documentElement.dataset.theme === 'light';

// Mismas reglas que insider_backtest.py, aplicadas a las compras de hoy
function insiderVariants(x) {
  const r = byT[x.ticker] || byT[(x.ticker || '').replace('.', '-')] || {};
  const n = /^\d+$/.test(String(x.insiders)) ? +x.insiders : (x.kind === 'Compra en grupo' ? 2 : 1);
  const cs = /CEO|CFO|PRES|COO|COB|CHAIRMAN/i.test(String(x.insiders)), v = x.value || 0, p = r.price || x.price || 0, grp = n >= 2;
  const M = {'Compra ≥ 100.000 $': v >= 1e5, 'Compra ≥ 1 M$': v >= 1e6, 'Compra en grupo (2+ directivos)': grp, 'Grupo de 3+ directivos': n >= 3,
    'Grupo con CEO/CFO': grp && cs, 'Grupo + momentum (sobre su media de 50)': grp && !!r.above50, 'Grupo + subida previa >10% en 1 mes': grp && (r.perf_1m || 0) > 0.10,
    'Grupo tras caída >20% en 3 meses': grp && (r.perf_3m || 0) < -0.20, 'Grupo, acción ≥ 5 $': grp && p >= 5, 'Grupo ≥ 500.000 $ y acción ≥ 5 $': grp && v >= 5e5 && p >= 5};
  return Object.keys(M).filter(k => M[k]);
}
const biVar = name => (BI.variants || []).find(v => v.name === name);
function validatedInsiders() {
  if (!BI.best) return [];
  return (sec('insiders').data || []).filter(x => insiderVariants(x).includes(BI.best));
}
function btFor(side, score) {
  const S = (BT.sides || {})[side]; if (!S) return null;
  const b = S.buckets.find(x => score >= x.lo && (x.lo === 70 ? true : score < x.lo + 10) && (x.lo !== 0 || score < 40));
  return b && b['3m'] && b['3m'].n >= 30 ? b['3m'] : null;
}
function btLine(side, score) {
  const x = btFor(side, score); if (!x) return '';
  const good = x.beat > 0.5;
  return `<span class="chip" style="background:${good ? 'var(--upbg)' : 'var(--dnbg)'};color:${good ? 'var(--up)' : 'var(--dn)'}">Histórico notas así: batieron al S&amp;P a 3 meses el ${pct(x.beat)} de las veces</span>`;
}


// ── utilidades ──
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pct = (x, s) => x === null || x === undefined || isNaN(x) ? '—' : ((s && x > 0 ? '+' : '') + (x * 100).toFixed(Math.abs(x) < 0.1 ? 1 : 0) + '%');
const num = (x, d) => x === null || x === undefined || isNaN(x) ? '—' : Number(x).toLocaleString('es-ES', {maximumFractionDigits: d ?? 2, minimumFractionDigits: d ?? 0});
const px = x => x === null || x === undefined ? '—' : num(x, x >= 1000 ? 0 : x >= 1 ? 2 : 4);
const money = x => x === null || x === undefined ? '—' : (Math.abs(x) >= 1e9 ? num(x / 1e9, 1) + ' mil M' : Math.abs(x) >= 1e6 ? num(x / 1e6, 1) + ' M' : num(Math.round(x), 0));
const cls = x => x > 0 ? 'up' : x < 0 ? 'dn' : '';
const tvUrl = s => 'https://www.tradingview.com/chart/?symbol=' + encodeURIComponent(s);
const sec = k => I[k] || {ok: false, error: 'sin datos', data: null};
const unavailable = (k, what) => `<div class="empty">${what}: fuente no disponible hoy${sec(k).error ? ' (' + esc(sec(k).error) + ')' : ''}. Se reintenta en el próximo scan.</div>`;
function ls(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } }
function lss(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }

// ── acceso ──
async function sha(s) { const b = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s)); return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join(''); }
async function login() {
  if (await sha(document.getElementById('pw').value) === PWD) { try { sessionStorage.setItem('cbok', '1'); } catch (e) {} document.getElementById('gate').classList.add('hide'); }
  else document.getElementById('pwErr').textContent = 'Contraseña incorrecta';
}
try { if (sessionStorage.getItem('cbok') === '1') document.getElementById('gate').classList.add('hide'); } catch (e) {}

// ── navegación ──
const TABS = [['hoy','Hoy'],['ideas','Ideas'],['screens','Screens'],['mercado','Mercado'],['dinero','Dinero listo'],['cripto','Cripto'],['cartera','Mi cartera']];
function openTicker(t) {
  const r = byT[t]; if (!r) return false;
  openTrade(t, r.side !== 'NEUTRAL' ? r.side : (r.long_score >= r.short_score ? 'LARGO' : 'CORTO')); return true;
}
function searchGo() {
  const el = document.getElementById('q'), v = (el.value || '').trim(); if (!v) return;
  const t = v.split(' ')[0].toUpperCase();
  if (openTicker(t)) { el.value = ''; return; }
  const m = RES.find(r => (r.name || '').toUpperCase().includes(v.toUpperCase()));
  if (m) { openTicker(m.ticker); el.value = ''; return; }
  el.value = ''; openTV(v.split(' ')[0].toUpperCase());
}
// Widgets de TradingView (funcionan con cualquier símbolo del mundo)
function tvWidget(name, sym, h, extra) {
  const cfg = Object.assign({symbol: sym, width: '100%', height: '100%', colorTheme: isLight() ? 'light' : 'dark', isTransparent: true, locale: 'es'}, extra || {});
  return `<div style="height:${h}px;border-radius:12px;overflow:hidden;border:1px solid var(--line)"><iframe title="${name}" style="width:100%;height:100%;border:0" src="https://s.tradingview.com/embed-widget/${name}/?locale=es#${encodeURIComponent(JSON.stringify(cfg))}"></iframe></div>`;
}
function tvBlock(sym) {
  return `<div class="row" style="margin-top:12px"><div class="grow" style="flex-basis:300px"><h3>Rating técnico (TradingView)</h3>${tvWidget('technical-analysis', sym, 420, {interval: '1D', showIntervalTabs: true})}</div>
    <div class="grow" style="flex-basis:300px"><h3>Datos financieros (TradingView)</h3>${tvWidget('financials', sym, 420, {displayMode: 'regular'})}</div></div>
    <h3 style="margin-top:12px">Perfil (TradingView)</h3>${tvWidget('symbol-profile', sym, 300)}`;
}
function watchBtn(sym) {
  const on = watchHas(sym);
  return `<button class="btn ${on ? 'on' : ''}" onclick="watchToggle('${esc(sym)}');this.outerHTML=watchBtn('${esc(sym)}')">${on ? '★ En mi watchlist' : '☆ Añadir a watchlist'}</button>`;
}
function openTV(sym) {
  document.getElementById('modalBody').innerHTML = `<div style="display:flex;justify-content:space-between;gap:12px;align-items:center">
    <div><div class="num" style="font-size:24px;font-weight:700">${esc(sym)}</div><div class="small mut">No está en nuestro scan nocturno: datos y gráficos de TradingView. Si no lo encuentra, prueba con el formato BOLSA:TICKER (por ejemplo BME:SAN, XETR:SAP, NASDAQ:AAPL).</div></div>
    <button class="btn" onclick="closeModal()" aria-label="Cerrar">✕</button></div>
    <div style="display:flex;gap:8px;margin:12px 0;flex-wrap:wrap">${watchBtn(sym)}<a class="btn" href="${tvUrl(sym)}" target="_blank">Abrir en TradingView</a></div>
    <div style="height:420px;border-radius:12px;overflow:hidden"><iframe title="Gráfico" style="width:100%;height:100%;border:0" src="https://s.tradingview.com/widgetembed/?symbol=${encodeURIComponent(sym)}&interval=D&theme=${isLight() ? 'light' : 'dark'}&style=1&locale=es&hide_side_toolbar=1"></iframe></div>
    ${tvBlock(sym)}`;
  document.getElementById('modal').classList.add('open');
}

// ── watchlist (guardada en este navegador) ──
function watchList() { return ls('radarWatch', []); }
function watchHas(s) { return watchList().includes(s); }
function watchToggle(s) { const w = watchList(); lss('radarWatch', w.includes(s) ? w.filter(x => x !== s) : [...w, s]); if (view === 'hoy' || view === 'cartera') setTimeout(render, 0); }
function watchHtml() {
  const w = watchList();
  if (!w.length) return '<div class="empty">Tu watchlist está vacía. Busca cualquier ticker arriba (acción, cripto, commodity, ETF…) y pulsa "☆ Añadir a watchlist".</div>';
  return `<div class="card tw"><table><tr><th>Activo</th><th>6 meses</th><th>Precio</th><th>Hoy</th><th>Mes</th><th>Año</th><th>Notas</th><th>Señales</th><th></th></tr>
    ${w.map(sym => { const r = byT[sym];
      if (!r) return `<tr class="click" onclick="openTV('${esc(sym)}')"><td><b>${esc(sym)}</b><div class="small mut">fuera del scan · TradingView</div></td><td colspan="7" class="small mut">Pulsa para ver gráfico y datos</td><td><button class="btn" onclick="event.stopPropagation();watchToggle('${esc(sym)}')" aria-label="Quitar">✕</button></td></tr>`;
      const sq = (sec('squeeze').data || []).find(x => x.ticker === sym), ins = (sec('insiders').data || []).find(x => x.ticker === sym);
      const sig = [sq ? `<span class="tag C">Squeeze ${sq.score}</span>` : '', ins ? `<span class="tag L">Insiders</span>` : '', r.new_high ? '<span class="tag L">Máx. 52s</span>' : '', r.new_low ? '<span class="tag S">Mín. 52s</span>' : '', (r.rel_vol || 0) >= 2 ? `<span class="tag C">Vol ${num(r.rel_vol, 1)}x</span>` : ''].join(' ');
      return `<tr class="click" onclick="openTicker('${esc(sym)}')"><td><b>${esc(sym)}</b><div class="small mut">${esc(r.name || '')} · ${esc(r.market)}</div></td><td>${spark(r.spark, 90, 28)}</td><td>${px(r.price)}</td>
        <td class="${cls(r.chg1d)}">${pct(r.chg1d, true)}</td><td class="${cls(r.perf_1m)}">${pct(r.perf_1m, true)}</td><td class="${cls(r.perf_1y)}">${pct(r.perf_1y, true)}</td>
        <td>${badge(sym) || `<span class="small mut">L${r.long_score} · C${r.short_score}</span>`}</td><td>${sig.trim() || '—'}</td><td><button class="btn" onclick="event.stopPropagation();watchToggle('${esc(sym)}')" aria-label="Quitar">✕</button></td></tr>`; }).join('')}</table></div>`;
}

// ── filtro global de mercado ──
const MKTS = [['Todos', 'Todos los mercados'], ['Acciones', 'EE.UU.'], ['España', 'España'], ['Europa', 'Europa'], ['Cripto', 'Cripto'], ['Materias primas', 'Commodities'], ['ETFs', 'ETFs']];
let MKT = ls('radarMkt', 'Todos');
function setMkt(v) { MKT = v; lss('radarMkt', v); rf.market = v; render(); }
const inMkt = r => MKT === 'Todos' || r.market === MKT;
const ALIAS = {inicio: 'hoy', radar: 'ideas', sectores: 'mercado', noticias: 'mercado', catalizadores: 'mercado', insiders: 'dinero', squeeze: 'dinero'};
let view = (location.hash || '#hoy').slice(1); view = ALIAS[view] || view;
function go(v) { if (v === 'cb') { location.href = 'senales.html'; return; } view = ALIAS[v] || v; location.hash = view; render(); window.scrollTo(0, 0); }
function renderNav() { document.getElementById('nav').innerHTML = TABS.map(([k, l]) => `<button class="${k === view ? 'on' : ''}" onclick="go('${k}')">${l}</button>`).join(''); }

// ── ajustes y plan de operación ──
function settings() { return ls('radarSettings', {capital: 10000, risk: 1, useRegime: true}); }
function regimeMult() { const g = sec('regime'); return settings().useRegime && g.ok ? g.data.risk_mult : 1; }
function plan(r, side) {
  const L = side === 'LARGO', e = r.price, atr = e * (r.atr_pct || 0.03), stop = L ? e - 2.5 * atr : e + 2.5 * atr, rps = Math.abs(e - stop);
  const st = settings(), mult = regimeMult(), riskMoney = st.capital * st.risk / 100 * mult, frac = r.market !== 'Acciones';
  let u = rps > 0 ? riskMoney / rps : 0, capped = false;
  if (u * e > st.capital) { u = st.capital / e; capped = true; }
  u = frac ? Math.floor(u * 10000) / 10000 : Math.floor(u);
  return {L, e, stop, rps, t1: L ? e + 2 * rps : e - 2 * rps, t2: L ? e + 3 * rps : e - 3 * rps, better: L ? e - 0.5 * atr : e + 0.5 * atr,
          u, value: u * e, risk: u * rps, capped, frac, st, mult};
}
const SPK = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz';
function spark(arr, w, h) {
  if (typeof arr === 'string') arr = [...arr].map(ch => SPK.indexOf(ch));
  if (!arr || arr.length < 3) return '';
  const mn = Math.min(...arr), mx = Math.max(...arr), rg = mx - mn || 1;
  const pts = arr.map((v, i) => (i * w / (arr.length - 1)).toFixed(1) + ',' + (h - 2 - (v - mn) / rg * (h - 4)).toFixed(1)).join(' ');
  const up = arr[arr.length - 1] >= arr[0];
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Gráfico de 6 meses ${up ? 'al alza' : 'a la baja'}"><polyline points="${pts}" fill="none" stroke="${up ? 'var(--up)' : 'var(--dn)'}" stroke-width="1.6" stroke-linejoin="round"/></svg>`;
}
function ring(score, color) { return `<div class="ring" style="background:conic-gradient(${color} ${score * 3.6}deg,var(--line) 0)"><div>${score}<small>/100</small></div></div>`; }

function ideaCard(r, side) {
  const L = side === 'LARGO', sc = L ? r.long_score : r.short_score, p = plan(r, side), col = L ? 'var(--up)' : 'var(--dn)';
  const reasons = (L ? r.reasons_long : r.reasons_short) || [], warns = (L ? r.warn_long : r.warn_short) || [], setup = L ? r.setup_long : r.setup_short;
  return `<article class="card idea" onclick="openTrade('${esc(r.ticker)}','${side}')">
    ${ring(sc, col)}<div title="Últimos 6 meses">${spark(r.spark, 120, 44)}<div class="small mut" style="text-align:center">6 meses ${pct(r.p6m, true)}</div></div>
    <div style="flex:1 1 260px;min-width:0">
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><span class="num" style="font-size:22px;font-weight:700">${esc(r.ticker)}</span>
      <span class="tag ${L ? 'L' : 'S'}">${side}</span><span class="small mut">${esc(r.name)} · ${esc(r.market)}</span></div>
      ${setup ? `<div class="acc" style="font-weight:600;font-size:13px;margin:5px 0">${esc(setup)}</div>` : ''}
      <div>${reasons.slice(0, 4).map(t => `<span class="chip">${esc(t)}</span>`).join('')}${warns.slice(0, 2).map(t => `<span class="chip w">⚠ ${esc(t)}</span>`).join('')}</div>
      <div>${btLine(side, sc)}</div>
    </div>
    <div class="plan"><div><span class="small mut">Entrada</span><b>${px(p.e)}</b></div><div><span class="small mut">Stop</span><b class="dn">${px(p.stop)}</b></div>
      <div><span class="small mut">Objetivo 2R</span><b class="up">${px(p.t1)}</b></div>
      <div style="grid-column:span 3;display:flex;justify-content:space-between;background:none;padding:0 2px" class="small mut"><span>${!p.frac && p.u === 0 ? 'Menos de 1 acción con tu riesgo' : (L ? 'Comprar' : 'Vender') + ': <b style="display:inline;color:var(--tx)">' + (p.frac ? num(p.u, 4) : num(p.u, 0)) + '</b> · ' + money(p.value)}</span><a>Ver ficha →</a></div></div>
  </article>`;
}

function openTrade(t, side) { if (!byT[t]) return; ensureDetail(t).then(() => openTradeNow(t, side)); }
function openTradeNow(t, side) {
  const r = byT[t]; if (!r) return;
  const p = plan(r, side), L = p.L, col = L ? 'var(--up)' : 'var(--dn)', sc = L ? r.long_score : r.short_score;
  const reasons = (L ? r.reasons_long : r.reasons_short) || [], warns = (L ? r.warn_long : r.warn_short) || [], setup = L ? r.setup_long : r.setup_short;
  const kv = (k, v, c) => `<div class="kv"><span class="mut">${k}</span><b class="${c || ''}">${v}</b></div>`;
  const d = x => ' (' + pct((x - p.e) / p.e, true) + ')';
  const ins = (sec('insiders').data || []).filter(x => x.ticker === r.ticker);
  const nws = ((sec('news').data || {}).items || []).filter(x => x.ticker === r.ticker).slice(0, 4);
  document.getElementById('modalBody').innerHTML = `
    <div style="display:flex;justify-content:space-between;gap:12px;align-items:flex-start">
      <div style="display:flex;gap:14px;align-items:center">${ring(sc, col)}<div><div class="num" style="font-size:24px;font-weight:700">${esc(r.ticker)} <span class="tag ${L ? 'L' : 'S'}">${side}</span></div>
      <div class="mut small">${esc(r.name)} · ${esc(r.market)}${r.industry ? ' · ' + esc(r.industry) : ''}</div>${setup ? `<div class="acc" style="font-weight:600">${esc(setup)}</div>` : ''}</div></div>
      <button class="btn" onclick="closeModal()" aria-label="Cerrar">✕</button></div>
    ${r.summary ? `<details class="card" style="margin-top:12px" open><summary style="cursor:pointer"><b>¿A qué se dedica?</b> <span class="small mut">(descripción de Yahoo, en inglés)</span>${r.profile && r.profile.website ? ` · <a href="${esc(r.profile.website)}" target="_blank" onclick="event.stopPropagation()">web</a>` : ''}</summary><div class="small" style="margin-top:6px;line-height:1.55">${esc(r.summary)}</div></details>` : ''}
    <div style="margin:12px 0">${reasons.map(t => `<span class="chip">${esc(t)}</span>`).join('')}${warns.map(t => `<span class="chip w">⚠ ${esc(t)}</span>`).join('')}<div>${btLine(side, sc)}</div></div>
    <div class="row">
      <div class="grow" style="flex-basis:300px"><h3>Plan de operación</h3>
        ${kv('Entrada (cierre del último scan)', px(p.e))}${kv('Mejor entrada si ' + (L ? 'retrocede' : 'rebota') + ' a', px(p.better))}
        ${kv('Stop (2,5 ATR)', px(p.stop) + d(p.stop), 'dn')}${kv('Objetivo 1 (2R)', px(p.t1) + d(p.t1), 'up')}${kv('Objetivo 2 (3R)', px(p.t2) + d(p.t2), 'up')}
        ${r.analyst_target ? kv('Objetivo de analistas', px(r.analyst_target) + d(r.analyst_target)) : ''}</div>
      <div class="grow" style="flex-basis:300px"><h3>Cuánto ${L ? 'comprar' : 'vender en corto'}</h3>
        ${kv('Capital · riesgo', money(p.st.capital) + ' · ' + p.st.risk + '%' + (p.mult < 1 ? ' × ' + p.mult + ' (régimen)' : ''))}
        ${kv(p.frac ? 'Unidades' : 'Acciones', p.frac ? num(p.u, 4) : num(p.u, 0), L ? 'up' : 'dn')}
        ${kv('Importe', money(p.value) + ' (' + pct(p.value / (p.st.capital || 1)) + ' del capital)')}
        ${kv('Pierdes si toca el stop', '−' + money(p.risk), 'dn')}${kv('Ganas en 2R / 3R', '+' + money(p.risk * 2) + ' / +' + money(p.risk * 3), 'up')}
        ${p.capped ? '<div class="small acc">Tamaño limitado a tu capital.</div>' : ''}</div>
      <div class="grow" style="flex-basis:300px"><h3>Rendimiento</h3>
        ${kv('Hoy · semana · mes', pct(r.chg1d, true) + ' · ' + pct(r.perf_1w, true) + ' · ' + pct(r.perf_1m, true))}
        ${kv('3 meses · 1 año', pct(r.perf_3m, true) + ' · ' + pct(r.perf_1y, true))}
        ${kv('Desde máx. 52s · desde mín. 52s', pct(r.from_high52) + ' · ' + pct(r.from_low52, true))}
        ${kv('Volumen hoy vs normal', r.rel_vol ? num(r.rel_vol, 1) + 'x' : '—')}
        ${kv('Notas del radar', 'Largo ' + r.long_score + ' · Corto ' + r.short_score)}</div>
      <div class="grow" style="flex-basis:300px"><h3>Contexto</h3>
        ${kv('Próximos resultados', r.next_earnings && r.days_to_earnings !== null ? esc(r.next_earnings) + ' (en ' + r.days_to_earnings + ' d)' : '—')}
        ${kv('Short interest', r.short_pct === null || r.short_pct === undefined ? '—' : r.short_pct + '%')}
        ${kv('Momentum 12m · 3m', pct(r.mom12, true) + ' · ' + pct(r.mom3, true))}${kv('Desde máximos · vs MA200', pct(r.dd) + ' · ' + pct(r.dist200, true))}
        ${kv('RSI', r.rsi === null ? '—' : num(r.rsi, 0))}
        ${ins.length ? kv('Insiders', ins.map(x => esc(x.kind) + ' ' + money(x.value)).join(' · '), 'up') : ''}</div>
    </div>
    ${profileHtml(r, kv)}
    ${nws.length ? `<h3 style="margin-top:14px">Noticias</h3>${nws.map(n => `<div class="li"><span class="tag ${n.tag === 'POSITIVO' ? 'L' : n.tag === 'NEGATIVO' ? 'S' : n.tag === 'CATALIZADOR' ? 'C' : 'N'}">${n.tag}</span> <a href="${esc(n.url)}" target="_blank">${esc(n.title)}</a> <span class="small mut">${esc(n.source)} · ${esc(n.date)}</span></div>`).join('')}` : ''}
    <div class="small mut" style="margin-top:12px">${L ? 'Gestión: en el objetivo 1 vende la mitad y sube el stop a la entrada; el resto, a objetivo 2 o stop.' : 'Corto: necesitas cuenta con margen y acciones para préstamo (o compra puts). En el objetivo 1 cierra la mitad y baja el stop a la entrada.'} Precios del último cierre: confirma el precio real antes de entrar.</div>
    <div style="display:flex;gap:8px;margin:14px 0;flex-wrap:wrap"><button class="btn on" onclick="addPos('${esc(r.ticker)}','${side}')">✅ He entrado</button>${watchBtn(r.ticker)}<a class="btn" href="${tvUrl(r.tv)}" target="_blank">Abrir en TradingView</a></div>
    <div style="height:400px;border-radius:12px;overflow:hidden"><iframe title="Gráfico" style="width:100%;height:100%;border:0" src="https://s.tradingview.com/widgetembed/?symbol=${encodeURIComponent(r.tv)}&interval=D&theme=${isLight() ? 'light' : 'dark'}&style=1&locale=es&hide_side_toolbar=1"></iframe></div>
    ${tvBlock(r.tv)}`;
  document.getElementById('modal').classList.add('open');
}
const REC = {strong_buy: 'Compra fuerte', buy: 'Compra', hold: 'Mantener', underperform: 'Peor que el mercado', sell: 'Venta', none: '—'};
function profileHtml(r, kv) {
  const p = r.profile; if (!p) return '';
  const up = p.target_mean && r.price ? p.target_mean / r.price - 1 : null;
  const sq = (sec('squeeze').data || []).find(x => x.ticker === r.ticker);
  const v = (x, suf) => x === null || x === undefined || x === '' ? '—' : num(x, 1) + (suf || '');
  return `<h3 style="margin-top:14px">Ficha de la empresa</h3><div class="row">
    <div class="grow" style="flex-basis:280px">${kv('Capitalización', money(p.market_cap))}${kv('Float', p.float_shares ? num(p.float_shares / 1e6, 1) + ' M acciones' : '—')}
      ${kv('Institucionales · insiders', v(p.inst_pct, '%') + ' · ' + v(p.insider_pct, '%'))}${kv('Sector', esc(r.industry || p.industry || r.sector || '—'))}</div>
    <div class="grow" style="flex-basis:280px">${kv('Short % del float', v(p.short_pct_float, '%'))}${kv('Días para cubrir', v(p.days_to_cover))}
      ${kv('Cambio del short (mes)', p.short_change === null || p.short_change === undefined ? '—' : pct(p.short_change, true))}
      ${sq ? kv('Nota de squeeze', sq.score + ' · ' + esc(sq.stage), 'acc') : ''}</div>
    <div class="grow" style="flex-basis:280px">${kv('Analistas', (REC[p.rec_key] || esc(p.rec_key || '—')) + (p.n_analysts ? ' (' + num(p.n_analysts, 0) + ')' : ''))}
      ${kv('Precio objetivo medio', p.target_mean ? px(p.target_mean) + ' (' + pct(up, true) + ')' : '—', up > 0 ? 'up' : up < 0 ? 'dn' : '')}
      ${kv('Crecimiento ventas · beneficio', v(p.rev_growth, '%') + ' · ' + v(p.eps_growth, '%'))}
      ${kv('Margen neto · deuda/patrimonio', v(p.profit_margin, '%') + ' · ' + v(p.debt_eq, '%'))}${kv('PER · PER futuro', v(p.pe) + ' · ' + v(p.pe_fwd))}</div></div>
    <div class="small mut">Ficha actualizada el ${esc(p.updated || '—')} (datos de Yahoo). Short interest a fecha ${esc(p.short_date || '—')}.</div>`;
}
function closeModal() { document.getElementById('modal').classList.remove('open'); }
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

// ── cartera ──
function addPos(t, side) {
  const r = byT[t], p = plan(r, side), pos = ls('radarPortfolio', []);
  pos.push({id: Date.now(), ticker: t, side, market: r.market, tv: r.tv, entry: p.e, stop: p.stop, t1: p.t1, t2: p.t2, units: p.u, date: (R.scan_date_human || '').slice(0, 10)});
  lss('radarPortfolio', pos); closeModal(); go('cartera');
}
function delPos(id) { lss('radarPortfolio', ls('radarPortfolio', []).filter(p => p.id !== id)); render(); }
function posRows() {
  return ls('radarPortfolio', []).map(p => {
    const r = byT[p.ticker], cur = r ? r.price : p.entry, L = p.side === 'LARGO';
    const pnl = (L ? cur - p.entry : p.entry - cur) * p.units, pp = L ? cur / p.entry - 1 : p.entry / cur - 1;
    let st = 'En curso';
    if (L ? cur <= p.stop : cur >= p.stop) st = '🛑 Stop tocado: cerrar';
    else if (L ? cur >= p.t2 : cur <= p.t2) st = '🎯 Objetivo 3R: cerrar';
    else if (L ? cur >= p.t1 : cur <= p.t1) st = '✅ 2R: vende la mitad, stop a entrada';
    else if (r && (L ? (r.side === 'CORTO' || r.long_score < 25) : (r.side === 'LARGO' || r.short_score < 25))) st = '⚠ La nota se ha girado: valora salir';
    return {...p, cur, pnl, pp, st};
  });
}
function exportPos() { const b = new Blob([JSON.stringify({cartera: ls('radarPortfolio', []), watchlist: watchList()})], {type: 'application/json'}); const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = 'mi_cartera.json'; a.click(); }
function importPos(ev) { const f = ev.target.files[0]; if (!f) return; f.text().then(t => { try { const j = JSON.parse(t); if (Array.isArray(j)) lss('radarPortfolio', j); else { lss('radarPortfolio', j.cartera || []); lss('radarWatch', j.watchlist || []); } render(); } catch (e) { alert('Archivo no válido'); } }); }
function saveSettings() {
  lss('radarSettings', {capital: parseFloat(document.getElementById('sCap').value) || 0, risk: parseFloat(document.getElementById('sRisk').value) || 1,
       useRegime: document.getElementById('sReg').checked}); render();
}

// ═══ VISTAS ═══
const help = (title, what, how) => `<div class="stack" style="gap:6px;margin-bottom:6px"><h2>${title}</h2><div class="mut">${what}</div>${how ? `<details class="small mut"><summary style="cursor:pointer;color:var(--acc)">¿Cómo lo uso?</summary><div style="margin-top:6px">${how}</div></details>` : ''}</div>`;
const sub = (key, opts, cur) => `<div style="display:flex;gap:6px;flex-wrap:wrap">${opts.map(([k, l]) => `<button class="btn ${cur === k ? 'on' : ''}" onclick="${key}='${k}';render()">${l}</button>`).join('')}</div>`;
const step = (n, t) => `<div style="display:flex;align-items:center;gap:10px;margin-top:8px"><span class="num" style="width:30px;height:30px;border-radius:50%;background:var(--acc);color:#0B0E14;display:inline-flex;align-items:center;justify-content:center;font-weight:700">${n}</span><h2>${t}</h2></div>`;
const avail = k => sec(k).ok && sec(k).data && (Array.isArray(sec(k).data) ? sec(k).data.length : true);

function regimeBanner() {
  const g = sec('regime'); if (!g.ok) return unavailable('regime', 'Régimen');
  const x = g.data, col = x.points >= 3 ? 'var(--up)' : x.points === 2 ? 'var(--acc)' : 'var(--dn)';
  return `<div class="card banner"><div style="flex:1 1 320px"><div class="num" style="font-size:30px;font-weight:700;color:${col}">${x.label}</div>
    <div style="font-size:16px;margin-top:4px">${esc(x.advice)}</div>
    <div class="small mut" style="margin-top:6px">El tamaño de tus operaciones se multiplica por <b style="color:var(--tx)">×${x.risk_mult}</b> (lo aplica solo la ficha de cada idea).</div></div>
    <div style="flex:1 1 280px">${x.checks.map(c => `<div style="padding:3px 0"><b class="${c.ok ? 'up' : 'dn'}">${c.ok ? '✓' : '✗'}</b> ${esc(c.text)}</div>`).join('')}
    <div class="small mut">VIX ${x.vix ?? '—'}${x.breadth !== null && x.breadth !== undefined ? ' · ' + pct(x.breadth) + ' de acciones sobre su media de 200' : ''}</div></div></div>`;
}
function breadth() {
  const st = RES.filter(r => r.market === 'Acciones');
  if (!st.length) return null;
  const f = fn => st.filter(fn).length;
  return {n: st.length, above200: f(r => (r.dist200 || -1) > 0) / st.length, up: f(r => (r.chg1d || 0) > 0) / st.length,
          highs: f(r => r.new_high), lows: f(r => r.new_low)};
}
function gauge(title, x, sub2) {
  const col = x.score >= 55 ? 'var(--up)' : x.score <= 45 ? 'var(--dn)' : 'var(--acc)';
  const ES = {'extreme fear': 'Miedo extremo', 'fear': 'Miedo', 'neutral': 'Neutral', 'greed': 'Codicia', 'extreme greed': 'Codicia extrema'};
  return `<div class="card" style="padding:13px"><div class="small mut">${title}</div><div style="display:flex;align-items:baseline;gap:8px"><span class="num" style="font-size:26px;font-weight:700;color:${col}">${x.score}</span><b>${ES[(x.rating || '').toLowerCase()] || esc(x.rating || '')}</b></div>
    <div style="height:6px;border-radius:3px;background:linear-gradient(90deg,var(--dn),var(--acc),var(--up));position:relative;margin:6px 0"><span style="position:absolute;left:calc(${x.score}% - 5px);top:-3px;width:10px;height:12px;border-radius:3px;background:var(--tx)"></span></div>
    <div class="small mut">${sub2}</div></div>`;
}
function thermometer() {
  const fg = sec('feargreed').data || {}, b = breadth(), out = [];
  if (fg.stocks) out.push(gauge('Miedo y codicia · bolsa', fg.stocks, `Hace 1 semana: ${fg.stocks.week} · hace 1 mes: ${fg.stocks.month}`));
  if (fg.crypto) out.push(gauge('Miedo y codicia · cripto', fg.crypto, `Hace 1 semana: ${fg.crypto.week}`));
  if (b) out.push(`<div class="card" style="padding:13px"><div class="small mut">Amplitud (${b.n} acciones del radar)</div>
    <div class="num" style="font-size:22px;font-weight:700">${pct(b.above200)}</div><div class="small">sobre su media de 200</div>
    <div class="small mut">${pct(b.up)} suben hoy · <span class="up">${b.highs} máximos</span> vs <span class="dn">${b.lows} mínimos</span> de 52 semanas</div></div>`);
  return out.length ? `<div class="grid6" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr))">${out.join('')}</div>` : '';
}
function pulse() {
  const g = sec('regime'); if (!g.ok) return '';
  return `<div class="grid6">${g.data.pulse.map(p => `<div class="card" style="padding:12px"><div class="small mut">${esc(p.name)}</div>
    <div class="num" style="font-size:20px;font-weight:600">${px(p.value)}</div><div class="small"><span class="${cls(p.chg1d)}">${pct(p.chg1d, true)}</span> <span class="mut">último día ·</span> <span class="${cls(p.chg1m)}">${pct(p.chg1m, true)}</span> <span class="mut">mes</span></div></div>`).join('')}</div>`;
}
function topIdeas(side, n, market) {
  const k = side === 'LARGO' ? 'long_score' : 'short_score';
  return RES.filter(r => r.side === side && (!market || market === 'Todos' || r.market === market)).sort((a, b) => b[k] - a[k]).slice(0, n);
}
function bestIdeas(n) {
  return RES.filter(r => r.side !== 'NEUTRAL' && inMkt(r)).map(r => ({r, side: r.side, s: r.side === 'LARGO' ? r.long_score : r.short_score}))
    .sort((a, b) => b.s - a.s).slice(0, n);
}
function heat() {
  const g = sec('rotation'); if (!g.ok) return unavailable('rotation', 'Sectores');
  return `<div class="heat">${g.data.map(s => { const v = (s.rs1m + s.rs3m) / 2, a = Math.min(0.95, 0.2 + Math.abs(v) * 6), dark = a > 0.55;
    const bg = v >= 0 ? `rgba(91,214,160,${a})` : `rgba(251,139,110,${a})`;
    return `<div style="background:${bg};color:${dark || isLight() ? '#0B0E14' : 'var(--tx)'}"><div style="font-weight:600;font-size:13px">${esc(s.name)}</div><div class="small">${esc(s.ticker)} · ${pct(s.ret1m, true)} mes</div></div>`; }).join('')}</div>`;
}
function newsList(n, filter) {
  const g = sec('news'); if (!g.ok) return unavailable('news', 'Noticias');
  return (g.data.items || []).filter(x => !filter || filter === 'TODAS' || x.tag === filter).slice(0, n).map(x => `<div class="li">
    <span class="tag ${x.tag === 'POSITIVO' ? 'L' : x.tag === 'NEGATIVO' ? 'S' : x.tag === 'CATALIZADOR' ? 'C' : 'N'}">${x.tag}</span> <span class="small mut">${esc(x.sector)} · ${esc(x.ticker)}</span>
    <div><a href="${esc(x.url)}" target="_blank">${esc(x.title)}</a></div><div class="small mut">${esc(x.source)} · ${esc(x.date)}</div></div>`).join('') || '<div class="empty">Sin noticias.</div>';
}
function histStats() {
  const S = R.history_stats || {};
  return ['LARGO', 'CORTO'].map(s => { const x = S[s]; return `<div class="small">${s}S: ${x ? `${x.n} señales · media <b class="${cls(x.avg)}">${pct(x.avg, true)}</b> · acierto ${pct(x.hit)} · S&P mismo periodo ${pct(x.avg_spy, true)}` : '<span class="mut">aún sin datos (se llena con los días)</span>'}</div>`; }).join('');
}
const badge = t => byT[t] && byT[t].side !== 'NEUTRAL' ? ` <span class="tag ${byT[t].side === 'LARGO' ? 'L' : 'S'}">${byT[t].side} ${byT[t].side === 'LARGO' ? byT[t].long_score : byT[t].short_score}</span>` : '';

// ── HOY ──
function miniList(title, rows, fmt) {
  return `<div class="card grow" style="flex-basis:260px"><h3>${title}</h3>${rows.length ? rows.map(r => `<div class="li" style="display:flex;justify-content:space-between;gap:8px;cursor:pointer" onclick="openTicker('${esc(r.ticker)}')">
    <span><b>${esc(r.ticker)}</b> <span class="small mut">${esc((r.name || '').slice(0, 22))}</span></span><span style="display:flex;gap:8px;align-items:center">${spark(r.spark, 60, 20)}${fmt(r)}</span></div>`).join('') : '<div class="small mut">Nada hoy</div>'}</div>`;
}
function highlights() {
  const base = RES.filter(r => inMkt(r) && (r.market !== 'Acciones' || r.price >= 2));
  const vol = base.filter(r => (r.rel_vol || 0) >= 2.5).sort((a, b) => b.rel_vol - a.rel_vol).slice(0, 6);
  const hi = base.filter(r => r.new_high).sort((a, b) => (b.perf_3m || 0) - (a.perf_3m || 0)).slice(0, 6);
  const sq = (sec('squeeze').data || []).filter(x => x.stage === 'Encendido').slice(0, 6).map(x => byT[x.ticker] ? {...byT[x.ticker], _sq: x} : null).filter(Boolean);
  return `<div class="row">${miniList('Volumen inusual', vol, r => `<b class="${cls(r.chg1d)}">${pct(r.chg1d, true)}</b> <span class="small mut">${num(r.rel_vol, 1)}x</span>`)}
    ${miniList('Nuevos máximos 52 semanas', hi, r => `<b class="${cls(r.perf_3m)}">${pct(r.perf_3m, true)}</b> <span class="small mut">3m</span>`)}
    ${miniList('Squeeze encendido', sq, r => `<b class="acc">${r._sq.score}</b> <span class="small mut">${num(r._sq.short_pct, 0)}% short</span>`)}</div>`;
}
function validatedBlock() {
  const v = validatedInsiders(); if (!BI.best) return '';
  const st = biVar(BI.best)['3m'];
  return `${step('★', 'Señales con ventaja demostrada')}<div class="small mut">Compras de directivos que cumplen <b>${esc(BI.best)}</b>. En el backtest: mediana ${pct(st.median_ex, true)} vs S&amp;P a 3 meses, batiendo al mercado el ${pct(st.beat)} de las veces (${num(st.n, 0)} casos).</div>
    ${v.length ? `<div class="card tw"><table><tr><th>Ticker</th><th>6 meses</th><th>Empresa</th><th>Directivos</th><th>Importe</th><th>Fecha</th><th>Radar</th></tr>${v.map(x => { const r = byT[x.ticker];
      return `<tr class="${r ? 'click' : ''}" ${r ? `onclick="openTicker('${esc(x.ticker)}')"` : ''}><td><b>${esc(x.ticker)}</b></td><td>${spark((r || {}).spark, 90, 28)}</td><td>${esc(x.company)}</td><td>${esc(x.insiders)}</td><td class="up">${money(x.value)}</td><td>${esc(x.traded)}</td><td>${r ? `<span class="small mut">L${r.long_score} · C${r.short_score}</span>` : '—'}</td></tr>`; }).join('')}</table></div>` : '<div class="empty">Hoy no hay compras que cumplan la variante validada.</div>'}`;
}
function vHoy() {
  const pos = posRows(), alerts = pos.filter(p => p.st !== 'En curso'), best = bestIdeas(5);
  return `<div class="stack">
    ${step(1, '¿Cómo está el mercado?')}${regimeBanner()}${thermometer()}${pulse()}
    ${validatedBlock()}
    ${step(2, 'Tu watchlist')}${watchHtml()}
    ${step(3, 'Destacados del día')}${highlights()}
    ${step(4, 'Las 5 mejores ideas de hoy')}<div class="mut small">Pulsa una para ver el plan completo: entrada, stop, objetivo y cuántas comprar.</div>
    ${btWarn()}
    ${best.map(x => ideaCard(x.r, x.side)).join('') || '<div class="empty">Hoy no hay ideas con nota suficiente. No pasa nada: no operar también es una decisión.</div>'}
    <a onclick="go('ideas')" style="cursor:pointer">Ver todas las ideas →</a>
    ${step(5, 'Tu cartera')}
    ${pos.length ? `<div class="card">${(alerts.length ? alerts : pos).map(p => `<div class="li" style="display:flex;justify-content:space-between;gap:8px"><div><b>${esc(p.ticker)}</b> <span class="small mut">${p.side}</span><div>${p.st}</div></div><b class="${cls(p.pnl)}">${pct(p.pp, true)}</b></div>`).join('')}
      <div class="small mut" style="margin-top:6px">${alerts.length ? 'Estas posiciones necesitan que hagas algo.' : 'Todo en curso, no hay que hacer nada.'} <a onclick="go('cartera')" style="cursor:pointer">Ir a mi cartera →</a></div></div>`
      : '<div class="empty">No tienes posiciones. Cuando entres en una idea, pulsa "He entrado" en su ficha y aquí te dirá qué hacer cada día.</div>'}
  </div>`;
}

// ── IDEAS ──
let rf = {market: ls('radarMkt', 'Todos'), side: 'Ambos', min: 50, q: ''};
function setRF(k, v) { rf[k] = v; render(); }
function vIdeas() {
  const q = rf.q.trim().toUpperCase();
  const base = RES.filter(r => (rf.market === 'Todos' || r.market === rf.market || (rf.market === 'Small caps' && r.small)) && (!q || r.ticker.includes(q) || (r.name || '').toUpperCase().includes(q)));
  const L = rf.side !== 'Cortos' ? base.filter(r => q || (r.side === 'LARGO' && r.long_score >= rf.min)).sort((a, b) => b.long_score - a.long_score).slice(0, 40) : [];
  const S = rf.side !== 'Largos' ? base.filter(r => q || (r.side === 'CORTO' && r.short_score >= rf.min)).sort((a, b) => b.short_score - a.short_score).slice(0, 40) : [];
  const H = (R.history || []).slice(0, 60);
  return `<div class="stack">${help('Ideas', `Cada activo recibe una nota de 0 a 100 para comprar (LARGO) o vender en corto (CORTO). ${R.total || 0} activos analizados.`,
      'La nota mezcla tendencia, entrada de dinero (volumen), compresión y ruptura, short interest y fundamentales. A partir de 60 es interesante; a partir de 75, fuerte. Pulsa una idea para ver el plan y cuántas acciones comprar según tu capital (se configura en Mi cartera).')}
    <div class="card" style="display:flex;flex-wrap:wrap;gap:10px;align-items:center">
      <label class="small mut">Mercado <select onchange="setRF('market',this.value)">${['Todos', 'Acciones', 'Small caps', 'España', 'Europa', 'Cripto', 'Materias primas', 'ETFs'].map(v => `<option ${v === rf.market ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="small mut">Tipo <select onchange="setRF('side',this.value)">${['Ambos', 'Largos', 'Cortos'].map(v => `<option ${v === rf.side ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="small mut">Nota mínima <select onchange="setRF('min',+this.value)">${[50, 60, 70, 80].map(v => `<option ${v === rf.min ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <input placeholder="Buscar ticker…" value="${esc(rf.q)}" onchange="setRF('q',this.value)" style="width:150px" aria-label="Buscar ticker"></div>
    ${L.length ? `<h3>Para comprar (${L.length})</h3>${L.map(r => ideaCard(r, 'LARGO')).join('')}` : ''}
    ${S.length ? `<h3>Para vender en corto (${S.length})</h3>${S.map(r => ideaCard(r, 'CORTO')).join('')}` : ''}
    ${!L.length && !S.length ? '<div class="empty">Nada con estos filtros. Prueba a bajar la nota mínima.</div>' : ''}
    ${validation()}
    <details class="card"><summary style="cursor:pointer"><b>Seguimiento en vivo</b> <span class="small mut">qué han hecho las ideas que ha dado la web</span></summary><div style="margin-top:10px">${histStats()}
    ${H.length ? `<div class="tw"><table><tr><th>Fecha</th><th>Ticker</th><th>Tipo</th><th>Setup</th><th>Nota</th><th>Días</th><th>Resultado</th><th>S&amp;P</th></tr>
    ${H.map(e => `<tr><td>${e.date}</td><td><b>${esc(e.ticker)}</b></td><td>${e.side}</td><td>${esc(e.setup || '')}</td><td>${e.score}</td><td>${e.days}</td><td class="${cls(e.ret)}">${pct(e.ret, true)}</td><td>${pct(e.spy_ret, true)}</td></tr>`).join('')}</table></div>` : ''}</div></details>
    <a class="small" href="senales.html">Ver también la tabla clásica de señales CB →</a></div>`;
}

let sc = 'volumen';
function screenRows(kind) {
  const st = RES.filter(r => inMkt(r) && (r.market !== 'Acciones' || r.price >= 2));
  const by = (arr, k, d) => arr.filter(r => r[k] !== null && r[k] !== undefined).sort((a, b) => d * (b[k] - a[k]));
  if (kind === 'volumen') return by(st.filter(r => (r.rel_vol || 0) >= 2), 'rel_vol', 1);
  if (kind === 'maximos') return by(st.filter(r => r.new_high), 'perf_3m', 1);
  if (kind === 'minimos') return by(st.filter(r => r.new_low), 'perf_3m', -1);
  if (kind === 'suben') return by(st, 'chg1d', 1);
  if (kind === 'bajan') return by(st, 'chg1d', -1);
  if (kind === 'analistas') return st.filter(r => r.profile && r.profile.target_mean && (r.profile.n_analysts || 0) >= 5 && (r.profile.rec_mean || 9) <= 2.2)
    .map(r => ({...r, upside: r.profile.target_mean / r.price - 1})).filter(r => r.upside >= 0.2).sort((a, b) => b.upside - a.upside);
  if (kind === 'fuerza') return by(st, 'perf_1y', 1);
  return [];
}
function vScreens() {
  const opts = [['volumen', 'Volumen inusual'], ['maximos', 'Nuevos máximos 52s'], ['minimos', 'Nuevos mínimos 52s'], ['suben', 'Más suben hoy'], ['bajan', 'Más bajan hoy'], ['analistas', 'Favoritas de analistas'], ['fuerza', 'Más fuertes del año']];
  const desc = {volumen: 'Hoy han negociado el doble o más de lo normal: alguien grande se está moviendo. Mira si sube (entrada) o baja (salida).',
    maximos: 'Tocan máximos de 52 semanas: tendencia fuerte, sin vendedores atrapados por encima.', minimos: 'Tocan mínimos de 52 semanas: candidatas a corto, o a rebote si hay giro.',
    suben: 'Las que más suben en la última sesión.', bajan: 'Las que más caen en la última sesión.',
    analistas: 'Recomendación de compra con al menos 5 analistas y más de un 20% hasta su precio objetivo medio.', fuerza: 'Las que más han subido en 12 meses: el momentum suele seguir.'};
  const rows = screenRows(sc).slice(0, 50);
  return `<div class="stack">${help('Screens', `Listas rápidas del día, como en Finviz. Mercado: <b>${esc((MKTS.find(m => m[0] === MKT) || [])[1] || MKT)}</b> (cámbialo arriba). Pulsa una fila para ver la ficha completa.`)}
    ${sub('sc', opts, sc)}<div class="small mut">${desc[sc]}</div>
    ${rows.length ? `<div class="card tw"><table><tr><th>Ticker</th><th>6 meses</th><th>Precio</th><th>Hoy</th><th>Mes</th><th>Año</th><th>Vol. hoy</th><th>Short</th>${sc === 'analistas' ? '<th>Hasta objetivo</th>' : ''}<th>Radar</th></tr>
    ${rows.map(r => `<tr class="click" onclick="openTicker('${esc(r.ticker)}')"><td><b>${esc(r.ticker)}</b><div class="small mut">${esc(r.name || '')}</div></td><td>${spark(r.spark, 90, 28)}</td><td>${px(r.price)}</td>
      <td class="${cls(r.chg1d)}">${pct(r.chg1d, true)}</td><td class="${cls(r.perf_1m)}">${pct(r.perf_1m, true)}</td><td class="${cls(r.perf_1y)}">${pct(r.perf_1y, true)}</td>
      <td>${r.rel_vol ? num(r.rel_vol, 1) + 'x' : '—'}</td><td>${r.short_pct === null || r.short_pct === undefined ? '—' : num(r.short_pct, 1) + '%'}</td>
      ${sc === 'analistas' ? `<td class="up">${pct(r.upside, true)}</td>` : ''}<td>${badge(r.ticker) || `<span class="small mut">L${r.long_score} · C${r.short_score}</span>`}</td></tr>`).join('')}</table></div>` : '<div class="empty">Nada en esta lista hoy.</div>'}</div>`;
}

function btWarn() {
  const S = (BT.sides || {}).LARGO; if (!S) return '';
  const bad = S.buckets.filter(b => b.lo >= 50 && b['3m'] && b['3m'].n >= 30 && b['3m'].excess < 0);
  return bad.length ? `<div class="card" style="border-color:var(--acc)"><b class="acc">Importante:</b> el backtest (2023-2026) dice que la nota técnica sola no bate al mercado. Úsala para filtrar y dar contexto; la decisión, mejor apoyada en insiders, squeeze con chispa y el gráfico. <a onclick="go('ideas')" style="cursor:pointer">Ver el backtest →</a></div>` : '';
}
function insiderBacktest() {
  if (!BI.variants) return `<div class="card"><h3>¿Funcionan las compras de insiders?</h3><div class="empty">El backtest de insiders aún no se ha ejecutado (Actions → Radar Backtest).</div></div>`;
  return `<details class="card" ${BI.best ? '' : 'open'}><summary style="cursor:pointer"><b>¿Funcionan? Backtest ${esc(BI.from)} → ${esc(BI.to)}</b> <span class="small mut">${num(BI.n_events, 0)} eventos · comprando el día después de publicarse</span>
    ${BI.best ? `<div style="margin-top:6px"><span class="tag L">Validada</span> <b>${esc(BI.best)}</b>: es la variante que mejor ha funcionado de forma estable. Las compras de hoy que la cumplen salen marcadas ✓.</div>` : '<div class="small acc" style="margin-top:6px">Ninguna variante ha demostrado ventaja estable: usa la lista como información, no como señal.</div>'}</summary>
    <div class="tw" style="margin-top:10px"><table><tr><th>Variante</th><th>Casos</th><th>3 meses: media vs S&amp;P</th><th>Mediana vs S&amp;P</th><th>Bate al S&amp;P</th><th>6 meses vs S&amp;P</th><th>Por año (3m)</th></tr>
    ${BI.variants.filter(v => v['3m']).map(v => `<tr${v.name === BI.best ? ' style="background:var(--upbg)"' : ''}><td><b>${esc(v.name)}</b></td><td>${num(v['3m'].n, 0)}</td><td class="${cls(v['3m'].excess)}">${pct(v['3m'].excess, true)}</td><td class="${cls(v['3m'].median_ex)}">${pct(v['3m'].median_ex, true)}</td><td>${pct(v['3m'].beat)}</td>
      <td class="${cls((v['6m'] || {}).excess)}">${v['6m'] ? pct(v['6m'].excess, true) : '—'}</td><td class="small">${Object.entries(v.by_year || {}).map(([y, s]) => `${y}: <span class="${cls(s.excess)}">${pct(s.excess, true)}</span>`).join(' · ')}</td></tr>`).join('')}</table></div>
    <div class="small mut" style="margin-top:6px">${esc(BI.note || '')} La mediana importa más que la media: la media la inflan unos pocos pelotazos.</div></details>`;
}

function validation() {
  if (!BT.sides) return `<div class="card"><h3>¿Funcionan las notas?</h3><div class="empty">El backtest aún no se ha ejecutado. Lánzalo en GitHub → Actions → "Radar Backtest" → Run workflow.</div></div>`;
  const tbl = side => { const S = BT.sides[side]; return `<div class="grow" style="flex-basis:340px"><h3 class="${side === 'LARGO' ? 'up' : 'dn'}">${side === 'LARGO' ? 'Compras' : 'Cortos'} · a 3 meses</h3>
    <div class="tw"><table><tr><th>Nota</th><th>Casos</th><th>Media</th><th>vs S&amp;P</th><th>Acierto</th></tr>
    ${S.buckets.filter(b => b['3m']).map(b => `<tr><td><b>${b.bucket}</b></td><td>${num(b['3m'].n, 0)}</td><td class="${cls(b['3m'].avg)}">${pct(b['3m'].avg, true)}</td><td class="${cls(b['3m'].excess)}"><b>${pct(b['3m'].excess, true)}</b></td><td>${pct(b['3m'].hit)}</td></tr>`).join('')}</table></div>
    ${S.setups.length ? `<div class="small mut" style="margin-top:8px">Setups (nota ≥ 50): ${S.setups.map(x => `<b class="${cls(x['3m'].excess)}">${esc(x.setup)} ${pct(x['3m'].excess, true)}</b>`).join(' · ')}</div>` : ''}
    ${S.factors.length ? `<div class="small mut" style="margin-top:6px">Lo que más suma: ${S.factors.slice(0, 3).map(f => esc(f.factor.replace(/#/g, ''))).join(' · ')}<br>Lo que menos: ${S.factors.slice(-2).map(f => esc(f.factor.replace(/#/g, ''))).join(' · ')}</div>` : ''}</div>`; };
  return `<div class="card"><h3>¿Funcionan las notas? Backtest de ${esc(BT.from)} a ${esc(BT.to)}</h3>
    <div class="small mut" style="margin-bottom:10px">${num(BT.n_obs, 0)} casos: la nota recalculada en el pasado y lo que hizo el activo en los 3 meses siguientes. "vs S&amp;P" es lo que ganó (o en cortos, cayó) por encima del mercado: si es positivo y crece con la nota, la nota funciona. ${esc(BT.note || '')}</div>
    <div class="row">${tbl('LARGO')}${tbl('CORTO')}</div></div>`;
}

// ── MERCADO: sectores · noticias · resultados ──
let mt = 'sectores', nf = 'TODAS';
function vMercado() {
  let body = '';
  if (mt === 'sectores') {
    const g = sec('rotation'), ns = sec('news');
    const quads = [['Mejorando', 'Estaba débil y empieza a entrar dinero: aquí suele empezar la siguiente subida', 'acc'], ['Líder', 'Fuerte y sigue fuerte', 'up'], ['Debilitándose', 'Estaba fuerte y pierde fuerza: cuidado', 'acc'], ['Rezagado', 'Débil y sigue débil', 'dn']];
    body = `<div class="mut small">Fuerza de cada sector frente al S&amp;P en el último mes / últimos 3 meses.</div>
      ${g.ok ? `<div class="quad">${quads.map(([q, d, c]) => `<div class="card"><h3 class="${c}">${q}</h3><div class="small mut" style="margin-bottom:8px">${d}</div>
        ${g.data.filter(s => s.quadrant === q).map(s => `<div class="li" style="display:flex;justify-content:space-between;gap:8px"><span><b>${esc(s.ticker)}</b> <span class="small mut">${esc(s.name)}</span></span><span class="small"><span class="${cls(s.rs1m)}">${pct(s.rs1m, true)}</span> / <span class="${cls(s.rs3m)}">${pct(s.rs3m, true)}</span></span></div>`).join('') || '<div class="small mut">Ninguno</div>'}</div>`).join('')}</div>` : unavailable('rotation', 'Sectores')}
      <div class="card"><h3>Mapa de calor</h3>${heat()}</div>
      ${ns.ok ? `<div class="card"><h3>Sectores con las noticias a favor</h3>${(ns.data.sectors || []).slice(0, 12).map(s => `<div class="li" style="display:flex;justify-content:space-between"><span>${esc(s.sector)} <span class="small mut">${s.n} titulares</span></span><b class="${cls(s.score)}">${s.score > 0 ? '+' : ''}${s.score}</b></div>`).join('')}</div>` : ''}`;
  } else if (mt === 'noticias') {
    body = `${sub('nf', [['TODAS', 'Todas'], ['POSITIVO', 'Positivas'], ['NEGATIVO', 'Negativas'], ['CATALIZADOR', 'Catalizadores']], nf)}
      <div class="small mut">El sentimiento sale de palabras clave del titular: es orientativo, léela antes de actuar.</div><div class="card">${newsList(150, nf)}</div>`;
  } else if (mt === 'macro') {
    const g = sec('macro');
    body = `<div class="small mut">Datos económicos de EE.UU. de impacto alto o medio de esta semana y la próxima (hora UTC). Los de impacto alto suelen mover todo el mercado: cuidado con abrir posiciones justo antes.</div>
      ${g.ok ? `<div class="card tw"><table><tr><th>Fecha</th><th>Dato</th><th>Impacto</th><th>Previsión</th><th>Anterior</th></tr>
      ${g.data.map(x => `<tr><td>${esc(x.date)}</td><td><b>${esc(x.es || x.title)}</b>${x.es ? `<div class="small mut">${esc(x.title)}</div>` : ''}</td><td><span class="tag ${x.impact === 'Alto' ? 'S' : 'C'}">${x.impact}</span></td><td>${esc(x.forecast || '—')}</td><td>${esc(x.previous || '—')}</td></tr>`).join('')}</table></div>` : unavailable('macro', 'Calendario macro')}`;
  } else {
    const g = sec('catalysts');
    body = `<div class="small mut">Empresas del radar que presentan resultados en los próximos 14 días. Riesgo de gap: si tienes posición, valora reducirla antes.</div>
      ${g.ok && g.data.length ? `<div class="card tw"><table><tr><th>Fecha</th><th>Cuándo</th><th>Ticker</th><th>Empresa</th><th>Radar</th></tr>
      ${g.data.map(x => `<tr><td>${x.date} <span class="small mut">(${x.days} d)</span></td><td class="small mut">${esc(x.when || '')}</td><td><b>${esc(x.ticker)}</b></td><td>${esc(x.name)}</td><td>${badge(x.ticker) || '<span class="mut">—</span>'}</td></tr>`).join('')}</table></div>` : '<div class="empty">Sin resultados próximos en el universo del radar.</div>'}`;
  }
  return `<div class="stack">${help('Mercado', 'Dónde está entrando el dinero, qué noticias lo mueven y qué empresas presentan resultados.')}
    ${thermometer()}${sub('mt', [['sectores', 'Sectores'], ['noticias', 'Noticias'], ['resultados', 'Resultados próximos'], ['macro', 'Calendario macro']], mt)}${body}</div>`;
}

// ── DINERO LISTO: insiders · fondos · squeeze ──
let dt = 'insiders';
function vDinero() {
  const opts = [['insiders', 'Directivos que compran'], ['fondos', 'Fondos que entran (13D)'], ['squeeze', 'Short squeeze']];
  if (avail('congress')) opts.push(['congreso', 'Congresistas']);
  opts.push(['cnmv', 'Cortos España (CNMV)']);
  let body = '';
  if (dt === 'insiders') {
    const g = sec('insiders');
    body = `<div class="small mut">Directivos comprando acciones de su propia empresa con su dinero. Las compras en grupo (varios a la vez) son la señal más fuerte. Si el ticker está en el radar, verás su nota.</div>
      ${insiderBacktest()}
      ${g.ok ? `<div class="card tw"><table><tr><th>Ticker</th><th>6 meses</th><th>Empresa</th><th>Tipo</th><th>Quién</th><th>Importe</th><th>Fecha</th><th>Señal</th></tr>
      ${g.data.map(x => { const vs = insiderVariants(x), ok = BI.best && vs.includes(BI.best), r = byT[x.ticker];
        return `<tr class="${r ? 'click' : ''}" ${r ? `onclick="openTicker('${esc(x.ticker)}')"` : ''}><td><b>${esc(x.ticker)}</b>${badge(x.ticker)}</td><td>${spark((r || {}).spark, 90, 28)}</td><td>${esc(x.company)}</td><td>${esc(x.kind)}</td><td>${esc(x.insiders)}${/^\d+$/.test(x.insiders) ? ' directivos' : ''}</td><td class="up">${money(x.value)}</td><td>${esc(x.traded)}</td>
        <td>${ok ? '<span class="tag L">✓ VALIDADA</span>' : vs.length ? `<span class="small mut">${esc(vs.slice(-1)[0])}</span>` : '—'}</td></tr>`; }).join('')}</table></div>` : unavailable('insiders', 'Insiders')}`;
  } else if (dt === 'fondos') {
    const f = sec('filings13d');
    body = `<div class="small mut">Un formulario 13D significa que un fondo o inversor activista ya tiene más del 5% de la empresa y quiere influir en ella. Suele anticipar movimientos grandes.</div>
      ${f.ok ? `<div class="card">${f.data.map(x => `<div class="li"><b>${esc(x.subject)}</b><div class="small mut">Comprador: ${esc(x.filer || '—')} · ${esc(x.date)} · <a href="${esc(x.url)}" target="_blank">ver en la SEC</a></div></div>`).join('')}</div>` : unavailable('filings13d', 'SEC 13D')}`;
  } else if (dt === 'squeeze') {
    const g = sec('squeeze');
    const st = {'Encendido': 'L', 'Calentando': 'C', 'Solo combustible': 'N'};
    body = `<div class="small mut"><b>Combustible</b>: mucho short, muchos días para cubrir y float pequeño. <b>Chispa</b>: el precio y el volumen empiezan a subir. Los "Encendido" tienen las dos cosas; "Solo combustible" sin chispa suele seguir cayendo. Pulsa una fila para ver la ficha.</div>
      ${g.ok && g.data.length ? `<div class="card tw"><table><tr><th>Ticker</th><th>6 meses</th><th>Nota</th><th>Fase</th><th>Short %</th><th>Días cubrir</th><th>Float</th><th>Cambio short</th><th>Vol. hoy</th><th>Mes</th><th>Radar</th></tr>
      ${g.data.map(x => `<tr class="click" onclick="openTicker('${esc(x.ticker)}')"><td><b>${esc(x.ticker)}</b><div class="small mut">${esc(x.name || '')}</div></td><td>${spark((byT[x.ticker] || {}).spark, 90, 28)}</td><td><b>${x.score}</b></td><td><span class="tag ${st[x.stage] || 'N'}">${esc(x.stage)}</span></td>
        <td>${num(x.short_pct, 1)}%</td><td>${x.days_to_cover === null || x.days_to_cover === undefined ? '—' : num(x.days_to_cover, 1)}</td><td>${x.float_m ? num(x.float_m, 1) + ' M' : '—'}</td>
        <td class="${cls(x.short_change)}">${x.short_change === null || x.short_change === undefined ? '—' : pct(x.short_change, true)}</td><td>${x.rel_vol ? num(x.rel_vol, 1) + 'x' : '—'}</td><td class="${cls(x.perf_1m)}">${pct(x.perf_1m, true)}</td><td>${badge(x.ticker) || '—'}</td></tr>`).join('')}</table></div>` : '<div class="empty">Ningún candidato a squeeze hoy.</div>'}`;
  } else if (dt === 'cnmv') {
    const g = sec('cnmv');
    body = `<div class="small mut">Posiciones cortas netas de fondos sobre empresas españolas, publicadas por la CNMV (solo las de 0,5% o más del capital). Muchos cortos + precio girando al alza = posible squeeze; muchos cortos sin giro = los bajistas suelen tener razón.</div>
      ${g.ok ? `<div class="card tw"><table><tr><th>Empresa</th><th>Total en corto</th><th>Fondos</th></tr>${g.data.map(x => `<tr><td><b>${esc(x.company)}</b></td><td><b class="dn">${num(x.total, 2)}%</b></td>
        <td class="small">${x.holders.map(h => `${esc(h.holder)} <span class="mut">${num(h.pct, 2)}%${h.date ? ' · ' + esc(h.date) : ''}</span>`).join('<br>')}</td></tr>`).join('')}</table></div>` : unavailable('cnmv', 'Cortos CNMV')}`;
  } else {
    const c = sec('congress');
    body = `<div class="card">${(c.data.most_bought || []).map(x => `<div class="li" style="display:flex;justify-content:space-between"><b>${esc(x.ticker)}${badge(x.ticker)}</b><span>${x.n} compras</span></div>`).join('')}</div>`;
  }
  return `<div class="stack">${help('Dinero listo', 'Lo que hacen los que tienen más información: directivos, fondos grandes y los cortos que pueden verse obligados a comprar.')}
    ${sub('dt', opts, dt)}${body}</div>`;
}

function vCripto() {
  const g = sec('crypto'), ideas = [...topIdeas('LARGO', 6, 'Cripto').map(r => ideaCard(r, 'LARGO')), ...topIdeas('CORTO', 4, 'Cripto').map(r => ideaCard(r, 'CORTO'))];
  return `<div class="stack">${help('Cripto', 'Cómo están posicionados los apalancados en futuros y las ideas del radar en cripto.',
      'El funding es lo que pagan los largos a los cortos (o al revés) cada 8 horas. Si lleva semanas negativo, el mercado está corto y con miedo: históricamente, buena zona para comprar. Si está muy alto, hay demasiados largos apalancados y riesgo de caída por liquidaciones.')}
    ${g.ok ? `<div class="card tw"><table><tr><th>Moneda</th><th>Funding anual</th><th>Media 30 días</th><th>Open interest</th><th>Lectura</th></tr>
    ${g.data.map(x => `<tr><td><b>${x.coin}</b></td><td class="${cls(-x.funding_annual)}">${pct(x.funding_annual, true)}</td><td class="${cls(-(x.funding_30d_annual ?? 0))}">${pct(x.funding_30d_annual, true)}</td><td>${money(x.oi_usd)}</td>
    <td><span class="tag ${x.signal === 'ALCISTA' ? 'L' : x.signal === 'BAJISTA' ? 'S' : 'N'}">${x.signal}</span> <span class="small mut">${esc(x.why)}</span></td></tr>`).join('')}</table></div>` : unavailable('crypto', 'Derivados cripto')}
    <h3>Ideas del radar en cripto</h3>${ideas.join('') || '<div class="empty">Sin ideas cripto con nota suficiente.</div>'}</div>`;
}

function vCartera() {
  const st = settings(), pos = posRows(), tot = pos.reduce((a, p) => a + p.pnl, 0);
  return `<div class="stack">${help('Mi cartera', 'Tus posiciones y qué hacer con cada una. Aquí también pones tu capital para que las fichas calculen cuántas acciones comprar.')}
    <div class="card" style="display:flex;flex-wrap:wrap;gap:14px;align-items:center">
      <label>Capital <input id="sCap" type="number" value="${st.capital}" style="width:120px"></label>
      <label>Riesgo por operación <input id="sRisk" type="number" step="0.1" value="${st.risk}" style="width:70px"> %</label>
      <label><input id="sReg" type="checkbox" ${st.useRegime ? 'checked' : ''}> Ajustar al semáforo del mercado</label>
      <button class="btn on" onclick="saveSettings()">Guardar</button></div>
    ${pos.length ? `<div class="card tw"><table><tr><th>Ticker</th><th>Tipo</th><th>Entrada</th><th>Actual</th><th>Stop</th><th>Objetivos</th><th>Cantidad</th><th>Resultado</th><th>Qué hacer</th><th></th></tr>
    ${pos.map(p => `<tr><td><b>${esc(p.ticker)}</b><div class="small mut">${esc(p.date)}</div></td><td>${p.side}</td><td>${px(p.entry)}</td><td>${px(p.cur)}</td><td class="dn">${px(p.stop)}</td><td class="up">${px(p.t1)} / ${px(p.t2)}</td><td>${num(p.units, p.market === 'Acciones' ? 0 : 4)}</td>
    <td class="${cls(p.pnl)}">${p.pnl >= 0 ? '+' : '−'}${money(Math.abs(p.pnl))} (${pct(p.pp, true)})</td><td>${p.st}</td><td><button class="btn" onclick="delPos(${p.id})">Cerrar</button></td></tr>`).join('')}</table>
    <div class="small ${cls(tot)}" style="margin-top:8px">Total: ${tot >= 0 ? '+' : '−'}${money(Math.abs(tot))} · precios del último scan</div></div>` : '<div class="empty">Abre una idea y pulsa "He entrado" para seguirla aquí.</div>'}
    <h3>Mi watchlist</h3>${watchHtml()}
    <details class="card small mut"><summary style="cursor:pointer">Pasar la cartera y la watchlist a otro dispositivo</summary><div style="margin-top:8px">Se guarda en este navegador. <button class="btn" onclick="exportPos()">Exportar</button> y en el otro dispositivo <label class="btn">Importar<input type="file" accept=".json" onchange="importPos(event)" class="hide"></label></div></details></div>`;
}

const VIEWS = {hoy: vHoy, ideas: vIdeas, screens: vScreens, mercado: vMercado, dinero: vDinero, cripto: vCripto, cartera: vCartera};
function render() {
  if (!VIEWS[view]) view = 'hoy';
  renderNav();
  const ms = document.getElementById('mkt');
  if (ms) ms.innerHTML = MKTS.map(([v, l]) => `<option value="${v}" ${v === MKT ? 'selected' : ''}>${l}</option>`).join('');
  document.getElementById('scanDate').textContent = 'Datos del ' + ((R.scan_date_human || I.scan_date_human || '—').slice(0, 10));
  document.getElementById('app').innerHTML = VIEWS[view]();
  const dl = document.getElementById('tickers');
  if (dl && !dl.childElementCount) dl.innerHTML = RES.map(r => `<option value="${esc(r.ticker)} · ${esc(r.name || '')}"></option>`).join('');
}
window.addEventListener('hashchange', () => { let v = location.hash.slice(1); v = ALIAS[v] || v; if (v !== view && VIEWS[v]) { view = v; render(); } });
async function getJSON(path, dflt) {
  try { const r = await fetch(path + '?v=' + VERSION); if (!r.ok) throw 0; return await r.json(); } catch (e) { return dflt; }
}
async function init() {
  document.getElementById('app').innerHTML = '<div class="empty">Cargando datos…</div>';
  const [rad, intel, bt, bi] = await Promise.all([getJSON('data/radar.json', {results: []}), getJSON('data/intel.json', {}),
    getJSON('data/bt.json', {}), getJSON('data/bi.json', {})]);
  R = rad; I = intel; BT = bt; BI = bi; RES = R.results || [];
  byT = Object.fromEntries(RES.map(r => [r.ticker, r]));
  render();
}
async function ensureDetail(t) {
  const k = /^[A-Za-z0-9]/.test(t) ? t[0].toUpperCase() : '_';
  if (!LOADED[k]) { Object.assign(DET, await getJSON('data/detail/' + k + '.json', {})); LOADED[k] = true; }
  const r = byT[t], d = DET[t];
  if (r && d) { r.profile = d.p || null; r.summary = d.s || null; if (d.p && d.p.long_name && (r.name === r.ticker || /^[A-Z0-9 .]+$/.test(r.name || ''))) r.name = d.p.long_name; }
}
init();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    build()
