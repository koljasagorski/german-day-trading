#!/usr/bin/env python3
"""Chart-Scanner: sucht Setups in vielen Charts. Nur Standardbibliothek.

    python3 scan.py universum                       # Standard-Universum -> trader/universum.txt
    python3 scan.py daily                           # vor dem Handel: Tages-Setups -> trader/watchlist.json
    python3 scan.py daily --symbols SAP.DE,RHM.DE   # oder --universe DATEI, --nur-de, --nur-us
    python3 scan.py orb                             # Opening-Range-Breakouts bis jetzt
    python3 scan.py orb --now "2026-12-07 09:40" --offline tests/fixtures/charts

daily  Tageskerzen (3 Monate). Liquiditaet: Kurs >= --min-kurs und
       durchschnittlicher Tagesumsatz (Kurs x Stueck, 20 Tage) >= --min-umsatz
       (Standard 5 Mio. in Kurswaehrung). Setups, nur aus Schlusskursen:
         ausbruch_20t      letzter Schluss ueber allen 20 davor
         bull_flag         +10 % in den 10 Sitzungen vor den letzten 5, dann 5 Schluesse in 5 %-Spanne
         zurueck_ueber_ma20 Schluss unter dem 20-Tage-Schnitt, dann darueber
         ueberverkauft     RSI 14 (Wilder) unter 30
         rebound           RSI gestern unter 30, heute hoeher geschlossen
       Die heutige Tageskerze zaehlt erst nach Handelsschluss.

orb    Opening-Range-Breakout auf 5-Minuten-Kerzen. Die Range sind die ersten
       --or-minuten (15) der Referenz-Session: Xetra 09:00 Uhr fuer deutsche
       Titel, NYSE 09:30 New York (meist 15:30 Uhr Berlin) fuer US-Titel.
       Ein Treffer ist die erste abgeschlossene Kerze, die UEBER dem Range-Hoch
       schliesst.

Kursdaten: zuerst trader/kurse/ (aus Scalables get_security_chart, siehe "quelle"
in der Config), sonst Yahoo Finance (inoffiziell, kann verzoegert sein). --offline PFAD
liest Dateien statt Netz: ein Ordner mit <SYMBOL>.json oder eine Buendel-Datei
{"SAP.DE": <chart>, ...}. Zeiten in Berliner Zeit; --now pinnt die Uhr.

Ein Scan ist eine Liste von Charts, die eine Regel erfuellen, keine Kaufliste.
Exit-Code 0 bei Treffern, 1 ohne Treffer oder bei Fehlern.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_UNIVERSE = os.path.join(HERE, "universum.txt")
NOTIZ = "Ein Scan ist eine Liste von Charts, die eine Regel erfuellen, keine Kaufliste."
SETUPS = [
    ("ausbruch_20t", "Schluss ueber dem 20-Tage-Hoch"),
    ("bull_flag", "Bull-Flag"),
    ("zurueck_ueber_ma20", "zurueck ueber dem 20-Tage-Schnitt"),
    ("ueberverkauft", "ueberverkauft (RSI unter 30)"),
    ("rebound", "Rebound aus ueberverkauft"),
]
LABEL = dict(SETUPS)


def read_universe(path):
    if not os.path.exists(path):
        raise B.BoersenFehler("Universum %s fehlt" % path)
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.split("#", 1)[0].strip().upper()
            if s and s not in out:
                out.append(s)
    return out


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def daily_setups(closes):
    hits = []
    if len(closes) < 30:
        return hits
    last = closes[-1]
    if last > max(closes[-21:-1]):
        hits.append("ausbruch_20t")
    pole = closes[-15:-5]
    flag = closes[-5:]
    if pole[0] > 0 and pole[-1] / pole[0] - 1 > 0.10 and (max(flag) - min(flag)) / max(flag) <= 0.05:
        hits.append("bull_flag")
    ma_prev = sum(closes[-21:-1]) / 20
    ma_now = sum(closes[-20:]) / 20
    if closes[-2] < ma_prev and last > ma_now:
        hits.append("zurueck_ueber_ma20")
    r_now, r_prev = rsi(closes), rsi(closes[:-1])
    if r_now is not None and r_now < 30:
        hits.append("ueberverkauft")
    if r_prev is not None and r_prev < 30 and last > closes[-2]:
        hits.append("rebound")
    return hits


def daily_closes(bars, now, ref):
    """Tagesschluesse; die heutige Kerze faellt weg, solange die Session laeuft."""
    out = []
    today = B.session_day(now, ref)
    status, s = B.marktstatus(now, ref)
    for b in bars:
        d = B.session_day(b[0] + B.TD(hours=12), ref) if b[0].hour == 0 else B.session_day(b[0], ref)
        if d > today or (d == today and status != "nachboerslich"):
            continue
        out.append((d, b[4], b[5]))
    return out


def cmd_daily(a, symbols, now):
    found, rows, errors = [], [], []
    for i, sym in enumerate(symbols):
        ref = B.referenz(sym)
        try:
            bars = B.kerzen(sym, a.cfg, a.offline, a.trader_dir, "3mo", "1d")
        except B.BoersenFehler as e:
            errors.append("%s: %s" % (sym, e))
            continue
        days = daily_closes(bars, now, ref)
        if len(days) < 30:
            errors.append("%s: zu wenig Tageskerzen (%d)" % (sym, len(days)))
            continue
        closes = [c for _, c, _ in days]
        last20 = days[-20:]
        umsatz = sum(c * v for _, c, v in last20) / len(last20)
        if closes[-1] < a.min_kurs or umsatz < a.min_umsatz:
            continue
        hits = daily_setups(closes)
        if hits:
            row = {"symbol": sym, "kurs": round(closes[-1], 2), "waehrung": B.waehrung(sym),
                   "umsatz_20t": round(umsatz), "setups": hits, "stand": days[-1][0].isoformat()}
            found.append(row)
        if not a.offline and i + 1 < len(symbols):
            B.SLEEP(B.PAUSE)
    return found, errors


def cmd_orb(a, symbols, now):
    found, waiting, errors = [], 0, []
    for i, sym in enumerate(symbols):
        ref = B.referenz(sym)
        s = B.session(B.session_day(now, ref), ref)
        if not s or now < s[0] + B.TD(minutes=a.or_minuten + 5):
            continue
        try:
            bars = B.kerzen(sym, a.cfg, a.offline, a.trader_dir, "1d", "5m")
        except B.BoersenFehler as e:
            errors.append("%s: %s" % (sym, e))
            continue
        bars = [b for b in bars if s[0] <= b[0] < s[1]]
        status, info = B.orb_trigger(bars, s[0], now, a.or_minuten)
        if status == "ausgeloest":
            last = B.complete_bars(bars, now)[-1][4]
            if last < a.min_kurs:
                continue
            found.append({"symbol": sym, "waehrung": B.waehrung(sym), "range_hoch": round(info["high"], 2),
                          "range_tief": round(info["low"], 2), "ausloesekurs": round(info["price"], 2),
                          "ausgeloest_um": B.fmt_berlin(info["close_utc"]),
                          "ueber_range_pct": round((info["price"] / info["high"] - 1) * 100, 2),
                          "letzter_kurs": round(last, 2)})
        elif status == "warten":
            waiting += 1
        if not a.offline and i + 1 < len(symbols):
            B.SLEEP(B.PAUSE)
    return found, errors


def main(argv=None):
    p = argparse.ArgumentParser(description="Chart-Scanner (Xetra und US ueber gettex/EIX)")
    p.add_argument("cmd", choices=["universum", "daily", "orb"])
    p.add_argument("--symbols", help="Komma-Liste, z. B. SAP.DE,RHM.DE,AAPL")
    p.add_argument("--universe", default=None, help="Datei mit einem Symbol pro Zeile")
    p.add_argument("--nur-de", action="store_true")
    p.add_argument("--nur-us", action="store_true")
    p.add_argument("--offline")
    p.add_argument("--now")
    p.add_argument("--or-minuten", type=int, default=15)
    p.add_argument("--min-kurs", type=float, default=5.0)
    p.add_argument("--min-umsatz", type=float, default=5e6)
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    try:
        a.cfg = B.load_config(os.path.join(a.trader_dir, "config.json"))
        now = B.parse_now(a.now)
        uni_path = a.universe or (os.path.join(a.trader_dir, "universum.txt")
                                  if os.path.exists(os.path.join(a.trader_dir, "universum.txt")) else DEFAULT_UNIVERSE)
        if a.cmd == "universum":
            syms = read_universe(DEFAULT_UNIVERSE)
            if not a.no_write:
                os.makedirs(a.trader_dir, exist_ok=True)
                with open(os.path.join(a.trader_dir, "universum.txt"), "w", encoding="utf-8") as fh:
                    fh.write("\n".join(syms) + "\n")
            de = sum(1 for s in syms if B.referenz(s) == "de")
            print("%d Symbole (%d deutsche, %d US) -> %s/universum.txt" % (len(syms), de, len(syms) - de, a.trader_dir))
            return 0
        symbols = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else read_universe(uni_path)
        if a.nur_de:
            symbols = [s for s in symbols if B.referenz(s) == "de"]
        if a.nur_us:
            symbols = [s for s in symbols if B.referenz(s) == "us"]
        if a.cmd == "daily":
            found, errors = cmd_daily(a, symbols, now)
        else:
            found, errors = cmd_orb(a, symbols, now)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    doc = {"erstellt_von": "scalable-scanner", "scan": a.cmd, "stand": B.fmt_berlin(now, True),
           "symbole": len(symbols), "treffer": found, "fehler": errors, "hinweis": NOTIZ}
    if a.cmd == "daily" and not a.no_write:
        B.write_json(os.path.join(a.trader_dir, "watchlist.json"), doc)
    if a.json:
        print(json.dumps(doc, indent=2, ensure_ascii=False))
    else:
        print("%s-Scan, %s Uhr (Berlin), %d Charts: %d Treffer" % (a.cmd, doc["stand"], len(symbols), len(found)))
        for r in found:
            if a.cmd == "daily":
                print("  %-9s %10s %s  %s" % (r["symbol"], B.zahl(r["kurs"]), r["waehrung"],
                                            ", ".join(LABEL[h] for h in r["setups"])))
            else:
                print("  %-9s Range %s-%s, Schluss %s um %s Uhr (+%s %% ueber Range)" % (
                    r["symbol"], B.zahl(r["range_tief"]), B.zahl(r["range_hoch"]), B.zahl(r["ausloesekurs"]),
                    r["ausgeloest_um"], B.zahl(r["ueber_range_pct"])))
        if errors:
            print("Teilweise: %d Charts ohne Daten (%s)" % (len(errors), "; ".join(errors[:3])))
        print(NOTIZ)
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
