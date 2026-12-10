"""Hilfen fuer die Tests: Skripte laden (Ordnernamen mit Bindestrich) und
synthetische, reproduzierbare Kursdaten im Yahoo-v8-Format erzeugen."""

import datetime
import importlib.util
import json
import os
import random
import sys

os.environ["SCALABLE_TRADER_TEST"] = "1"  # nur Tests duerfen die Uhr im Order-Tor pinnen
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "_gemeinsam"))
import boerse as B  # noqa: E402,F401


def load(folder, name):
    path = os.path.join(ROOT, folder, name + ".py")
    spec = importlib.util.spec_from_file_location("sc_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def trading_days(end, n, ref="de"):
    out, d = [], end
    while len(out) < n:
        if B.is_handelstag(d, ref):
            out.append(d)
        d -= datetime.timedelta(days=1)
    return sorted(out)


def v8(ts, o, h, l, c, v):
    return {"chart": {"result": [{"meta": {"regularMarketPrice": c[-1], "regularMarketTime": ts[-1] + 300},
                                  "timestamp": ts,
                                  "indicators": {"quote": [{"open": o, "high": h, "low": l, "close": c, "volume": v}]}}],
                      "error": None}}


def intraday(symbol, end=datetime.date(2026, 12, 7), days=40, seed=7, start=100.0, today=None):
    """5-Minuten-Kerzen fuer `days` Sitzungen bis einschliesslich `end`.
    today: Liste (o,h,l,c) fuer die ersten Kerzen des letzten Tages (Rest Zufall)."""
    ref = B.referenz(symbol)
    rng = random.Random(seed)
    ts, O, H, L, C, V = [], [], [], [], [], []
    price = start
    for d in trading_days(end, days, ref):
        s, e = B.session(d, ref)
        t = s
        k = 0
        while t < e:
            if d == end and today and k < len(today):
                o, h, l, c = today[k]
            else:
                o = price
                c = o * (1 + rng.gauss(0.0002, 0.003))
                h = max(o, c) * (1 + abs(rng.gauss(0, 0.0012)))
                l = min(o, c) * (1 - abs(rng.gauss(0, 0.0012)))
            ts.append(int((t - B.DT(1970, 1, 1)).total_seconds()))
            O.append(round(o, 4)); H.append(round(h, 4)); L.append(round(l, 4)); C.append(round(c, 4))
            V.append(rng.randint(5000, 50000))
            price = c
            t += datetime.timedelta(minutes=5)
            k += 1
    return v8(ts, O, H, L, C, V)


def daily(closes, end=datetime.date(2026, 12, 4), ref="de", vol=1_000_000):
    days = trading_days(end, len(closes), ref)
    ts = [int((B.session(d, ref)[0] - B.DT(1970, 1, 1)).total_seconds()) for d in days]
    return v8(ts, closes, [c * 1.01 for c in closes], [c * 0.99 for c in closes], closes, [vol] * len(closes))


# Der Beispieltag: SAP.DE am Montag, 7. Dezember 2026. Range 09:00-09:15 Uhr
# (Hoch 100,50, Tief 99,00); die 09:20-Kerze schliesst um 09:25 Uhr bei 100,80.
SAP_TODAY = [(99.8, 100.5, 99.4, 100.1), (100.1, 100.3, 99.0, 99.6), (99.6, 100.4, 99.5, 100.2),
             (100.2, 100.45, 100.0, 100.3), (100.3, 100.9, 100.2, 100.8)]


def write_charts(folder):
    os.makedirs(folder, exist_ok=True)
    docs = {"SAP.DE": intraday("SAP.DE", today=SAP_TODAY),
            "RHM.DE": intraday("RHM.DE", seed=11, start=1800.0),
            "AAPL": intraday("AAPL", seed=3, start=280.0)}
    for sym, doc in docs.items():
        with open(os.path.join(folder, sym + ".json"), "w") as fh:
            json.dump(doc, fh)
    return docs
