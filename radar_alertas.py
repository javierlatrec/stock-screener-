"""
radar_alertas.py — Avisos por Telegram de las acciones que sigues
=================================================================
Le hablas al bot (el mismo de las alertas del escáner):
  /seguir PLTR HIMS     → empieza a vigilarlas      /dejar PLTR → deja de vigilarla
  /lista                → qué estás siguiendo       (desde la web: botón "Avisarme por Telegram")
Cada vez que se ejecuta lee tus mensajes y, al cierre del mercado (una vez al día), comprueba tus acciones:
  🟢 ENTRADA nueva de tu MF+ASH en semanal o mensual
  🔴 cierra la semana por debajo de su media de 40 semanas (y 🟢 cuando la recupera)
  📅 presenta resultados en los próximos 2 días
Estado en data/alertas.json. Necesita los secretos TELEGRAM_TOKEN y TELEGRAM_CHAT_ID.
"""
import json
import os
import re
import time
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import requests

import mfash_lab as MF
import strategies_lab as L

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT = str(os.environ.get("TELEGRAM_CHAT_ID", ""))
STATE = os.path.join("data", "alertas.json")
API = f"https://api.telegram.org/bot{TOKEN}"


def send(text):
    if not TOKEN or not CHAT:
        print("(sin Telegram)", text)
        return
    for _ in range(3):
        try:
            r = requests.post(f"{API}/sendMessage", data={"chat_id": CHAT, "text": text, "parse_mode": "HTML",
                                                          "disable_web_page_preview": "true"}, timeout=20)
            if r.ok:
                return
        except Exception:
            pass
        time.sleep(3)


def load():
    if os.path.exists(STATE):
        with open(STATE) as f:
            return json.load(f)
    return {"wl": [], "offset": 0, "estado": {}, "ultimo_cierre": None}


def tickers_validos():
    u = pd.read_csv("data/universe_ext.csv")
    u = u[u["ticker"].notna()]
    return {str(t).replace(".", "-") if m == "Acciones" else str(t): str(t) for t, m in zip(u["ticker"], u["market"])}


def comandos(S):
    """Lee los mensajes nuevos del bot (solo los de tu chat)."""
    if not TOKEN:
        return
    try:
        res = requests.get(f"{API}/getUpdates", params={"offset": S["offset"] + 1, "timeout": 0}, timeout=30).json()["result"]
    except Exception as e:
        print("getUpdates:", e)
        return
    val = tickers_validos()
    for u in res:
        S["offset"] = max(S["offset"], u["update_id"])
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id")) != CHAT:
            continue
        txt = (m.get("text") or "").strip()
        if txt.startswith("/start seguir_"):
            txt = "/seguir " + txt.split("seguir_", 1)[1].replace("__", " ")
        cmd, *args = txt.split()
        cmd = cmd.lower().split("@")[0] if cmd else ""
        ts = [a.upper().strip(",") for a in args]
        if cmd == "/seguir" and ts:
            ok = [t for t in ts if t in val or t.replace("-", ".") in val]
            mal = [t for t in ts if t not in ok]
            for t in ok:
                if t not in S["wl"]:
                    S["wl"].append(t)
            send(("✅ Siguiendo: " + ", ".join(ok) if ok else "") + (f"\n❓ No las encuentro: {', '.join(mal)}" if mal else "")
                 + "\nTe avisaré de ENTRADAS, de la media de 40 semanas y de los resultados.")
        elif cmd in ("/dejar", "/quitar") and ts:
            S["wl"] = [t for t in S["wl"] if t not in ts]
            for t in ts:
                S["estado"].pop(t, None)
            send("🗑️ Ya no sigo: " + ", ".join(ts))
        elif cmd in ("/lista", "/start", "/ayuda"):
            send(("📋 Sigues " + str(len(S["wl"])) + ": " + ", ".join(S["wl"]) if S["wl"] else "📋 No sigues ninguna todavía.")
                 + "\n\n/seguir PLTR HIMS · /dejar PLTR · /lista")


def revisar(S):
    """Comprueba las acciones seguidas (una vez al día, después del cierre)."""
    if not S["wl"]:
        return
    pr = pd.read_csv("data/profiles.csv", usecols=["ticker", "next_earnings", "long_name"]) if os.path.exists("data/profiles.csv") else pd.DataFrame()
    if len(pr):
        pr["ticker"] = pr["ticker"].astype(str).str.replace(".", "-", regex=False)
        pr = pr.drop_duplicates("ticker").set_index("ticker")
    L.START = str(date.today().replace(year=date.today().year - 8))
    val = tickers_validos()
    px = L.load_prices([val.get(t, t) for t in S["wl"]])
    hoy = pd.Timestamp(date.today())
    msgs = []
    for t in S["wl"]:
        df = px.get(val.get(t, t))
        if df is None:
            continue
        gw = L.bars(df, "W-FRI")
        if len(gw) and gw.index[-1] > hoy:                       # semana sin cerrar: fuera
            gw = gw.iloc[:-1]
        if len(gw) < 60:
            continue
        e0 = S["estado"].get(t, {})
        e1 = {}
        Iw = MF.indicator(gw)
        iw = np.where(Iw["ent"].values)[0]
        e1["entW"] = str(gw.index[iw[-1]].date()) if len(iw) else None
        gm = L.bars(df, "ME")
        if len(gm) and gm.index[-1] > hoy:
            gm = gm.iloc[:-1]
        if len(gm) >= 90:
            Im = MF.indicator(gm)
            im = np.where(Im["ent"].values)[0]
            e1["entM"] = str(gm.index[im[-1]].date()) if len(im) else None
        ma = gw["c"].rolling(40).mean().iloc[-1]
        p = float(gw["c"].iloc[-1])
        e1["ma"] = bool(p >= ma) if np.isfinite(ma) else None
        nombre = pr.loc[t]["long_name"] if len(pr) and t in pr.index and isinstance(pr.loc[t]["long_name"], str) else t
        primera = not e0
        if not primera:
            if e1.get("entW") and e1["entW"] != e0.get("entW"):
                plus = " (ENTRADA+, la onda ya está en verde)" if bool(Iw["plus"].values[iw[-1]]) else ""
                msgs.append(f"🟢 <b>{t}</b> {nombre}: ENTRADA semanal de tu MF+ASH a {p:.2f}{plus}")
            if e1.get("entM") and e1["entM"] != e0.get("entM"):
                msgs.append(f"🟢 <b>{t}</b> {nombre}: ENTRADA MENSUAL de tu MF+ASH a {p:.2f}")
            if e0.get("ma") is True and e1["ma"] is False:
                msgs.append(f"🔴 <b>{t}</b> ha cerrado la semana por debajo de su media de 40 semanas ({ma:.2f}). Si la tienes, plantéate vender.")
            if e0.get("ma") is False and e1["ma"] is True:
                msgs.append(f"🟢 <b>{t}</b> vuelve a estar por encima de su media de 40 semanas ({ma:.2f}).")
        res = pr.loc[t]["next_earnings"] if len(pr) and t in pr.index else None
        if isinstance(res, str) and res[:10] != e0.get("res_avisado"):
            dd = (pd.Timestamp(res[:10]) - hoy).days
            if 0 <= dd <= 2:
                msgs.append(f"📅 <b>{t}</b> presenta resultados {'hoy' if dd == 0 else 'mañana' if dd == 1 else 'pasado mañana'} ({res[:10]}).")
                e1["res_avisado"] = res[:10]
            else:
                e1["res_avisado"] = e0.get("res_avisado")
        else:
            e1["res_avisado"] = e0.get("res_avisado")
        S["estado"][t] = e1
    if msgs:
        send("📡 <b>Radar · tus acciones</b>\n\n" + "\n\n".join(msgs))
    print(f"Revisadas {len(S['wl'])} · avisos {len(msgs)}")


def run():
    S = load()
    comandos(S)
    now = datetime.now(timezone.utc)
    hoy = now.strftime("%Y-%m-%d")
    # una revisión al día, después del cierre de Wall Street (21:00 UTC), o si se lanza a mano
    if os.environ.get("FORZAR") == "1" or (now.hour >= 21 and S.get("ultimo_cierre") != hoy and now.weekday() < 5):
        revisar(S)
        S["ultimo_cierre"] = hoy
    os.makedirs("data", exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(S, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    run()
