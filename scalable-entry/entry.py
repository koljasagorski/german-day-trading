#!/usr/bin/env python3
"""Einstiegs-Timer: beobachtet ein Setup Kerze fuer Kerze und sagt, wann es ausloest.

    python3 entry.py check SAP.DE                      # warten / ausgeloest / abgelaufen
    python3 entry.py check AAPL --or-minuten 15
    python3 entry.py watch RHM.DE --every 30           # prueft alle 30 s bis zur Ausloesung
    python3 entry.py check SAP.DE --offline tests/fixtures/charts --now "2026-12-07 09:40"

Regel (orb): Range = erste --or-minuten der Referenz-Session (Xetra 09:00 Uhr,
US-Titel 09:30 New York). Ausgeloest bei der ersten abgeschlossenen
5-Minuten-Kerze, die UEBER dem Range-Hoch schliesst. Einstieg = deren
Schlusskurs. Abgelaufen, wenn das Einstiegsfenster aus trader/config.json
("nicht_nach") vorbei ist. Ausgeloest schreibt trader/entry.json.

Exit-Code 0 = ausgeloest, 2 = warten, 1 = abgelaufen/Fehler.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402


def check(symbol, now, cfg, offline=None, or_minutes=15, getter=None, trader_dir="trader", richtung="long"):
    ref = B.referenz(symbol)
    day = B.session_day(now, ref)
    s = B.session(day, ref)
    if not s:
        return {"status": "geschlossen", "symbol": symbol,
                "grund": "Kein Handelstag fuer die Referenz-Session (%s)" % (B.feiertag(day, ref) or "Wochenende")}
    win = B.fenster(symbol, cfg)
    berlin_day = B.berlin_day(s[0])
    latest = B.zeit_utc(symbol, day, win["nicht_nach"])
    if now < s[0] + B.TD(minutes=or_minutes):
        return {"status": "warten", "symbol": symbol,
                "grund": "Range laeuft bis %s Uhr" % B.fmt_berlin(s[0] + B.TD(minutes=or_minutes))}
    bars = [b for b in B.kerzen(symbol, cfg, offline, trader_dir, "1d", "5m", getter) if s[0] <= b[0] < s[1]]
    short = richtung == "short"
    status, info = B.orb_trigger(bars, s[0], now, or_minutes, side="sell" if short else "buy")
    out = {"symbol": symbol, "setup": "orb", "side": "buy", "richtung": richtung, "datum": berlin_day.isoformat(),
           "waehrung": B.waehrung(symbol), "referenz": ref}
    if status == "keine_range":
        out.update(status="warten", grund="Noch keine vollstaendige Range in den Daten")
        return out
    out.update(range_hoch=round(info["high"], 4), range_tief=round(info["low"], 4),
               range_ende=B.fmt_berlin(info["end_utc"]))
    if status == "ausgeloest":
        if info["close_utc"] > latest:
            out.update(status="abgelaufen", grund="Ausloesung erst um %s Uhr, Fenster endet %s Uhr"
                       % (B.fmt_berlin(info["close_utc"]), B.fmt_berlin(latest)))
            return out
        out.update(einstieg=round(info["price"], 4),
                   ausgeloest_um=B.fmt_berlin(info["close_utc"]), ausgeloest_utc=info["close_utc"].isoformat() + "Z")
        # Version 1.6: nur ein frisches Signal zaehlt (14.12.2026: Rheinmetall war schon zurueck in der Range)
        done = [b for b in B.complete_bars(bars, now) if b[0] + B.TD(minutes=5) > info["close_utc"]]
        if done:
            last = done[-1][4]
            mitte = (info["high"] + info["low"]) / 2.0
            # Unter der Range-Mitte (dort liegt der Stop aus scalable-exit) ist der Ausbruch gescheitert
            zurueck = last >= mitte if short else last <= mitte
            if not zurueck and (last > info["low"] if short else last < info["high"]):
                out["hinweis"] = ("Kurs %s ist wieder in der Range: nur mit Limit %s einsteigen, nicht hinterherkaufen"
                                  % (B.zahl(last), B.zahl(info["low"] if short else info["high"])))
            if zurueck:
                out.update(status="zurueck_in_range", letzter_schluss=round(last, 4),
                           grund="Ausbruch um %s Uhr ist gescheitert: letzter Schluss %s jenseits der Range-Mitte %s. Kein Einstieg, "
                                 "auf einen neuen Schluss %s warten" % (
                                     B.fmt_berlin(info["close_utc"]), B.zahl(last), B.zahl(mitte),
                                     "unter dem Range-Tief" if short else "ueber dem Range-Hoch"))
                return out
        max_alter = float(cfg.get("signal_max_alter_min", 15))
        alter = (now - info["close_utc"]).total_seconds() / 60.0
        if alter > max_alter + 1e-9:
            out.update(status="veraltet",
                       grund="Signal von %s Uhr ist %d Min. alt (signal_max_alter_min %d): nicht mehr hinterherkaufen"
                             % (B.fmt_berlin(info["close_utc"]), alter, max_alter))
            return out
        out.update(status="ausgeloest")
        return out
    if now > latest:
        out.update(status="abgelaufen", grund="Einstiegsfenster endete %s Uhr ohne Ausloesung" % B.fmt_berlin(latest))
        return out
    done = B.complete_bars(bars, now)
    out.update(status="warten", letzter_schluss=round(done[-1][4], 4) if done else None,
               grund="Noch kein Schluss %s %s" % ("unter" if short else "ueber",
                                                       B.zahl(info["low"] if short else info["high"])))
    return out


def say(r):
    st = r["status"]
    head = {"ausgeloest": "AUSGELOEST", "warten": "WARTEN", "abgelaufen": "ABGELAUFEN", "veraltet": "VERALTET", "zurueck_in_range": "ZURUECK IN DER RANGE",
            "geschlossen": "GESCHLOSSEN"}[st]
    line = "%s %s" % (head, r["symbol"])
    if "range_hoch" in r:
        line += ": Range %s-%s %s" % (B.zahl(r["range_tief"]), B.zahl(r["range_hoch"]), r["waehrung"])
    if st == "ausgeloest":
        line += ", Schluss %s um %s Uhr %s. Einstieg %s%s." % (
            B.zahl(r["einstieg"]), r["ausgeloest_um"],
            "unter dem Range-Tief" if r.get("richtung") == "short" else "ueber dem Range-Hoch", B.zahl(r["einstieg"]),
            " (short: nur ueber einen Put-Turbo, scalable-turbo)" if r.get("richtung") == "short" else "")
        if r.get("hinweis"):
            line += " Achtung: " + r["hinweis"] + "."
    elif r.get("grund"):
        line += ". " + r["grund"] + "."
    return line


def main(argv=None):
    p = argparse.ArgumentParser(description="Einstiegs-Timer (ORB)")
    p.add_argument("cmd", choices=["check", "watch"])
    p.add_argument("symbol")
    p.add_argument("--setup", default="orb", choices=["orb"])
    p.add_argument("--or-minuten", type=int, default=15)
    p.add_argument("--richtung", choices=["long", "short"], default="long",
                   help="short: Schluss unter dem Range-Tief (umsetzbar nur mit Put-Turbo)")
    p.add_argument("--every", type=int, default=30)
    p.add_argument("--max-checks", type=int, default=600)
    p.add_argument("--offline")
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    cfg = B.load_config(os.path.join(a.trader_dir, "config.json"))
    sym = a.symbol.upper()
    n = 0
    try:
        while True:
            now = B.parse_now(a.now)
            r = check(sym, now, cfg, a.offline, a.or_minuten, trader_dir=a.trader_dir, richtung=a.richtung)
            n += 1
            if a.cmd == "check" or r["status"] != "warten" or n >= a.max_checks or a.now:
                break
            print("[%s] %s" % (B.fmt_berlin(now), say(r)), flush=True)
            time.sleep(max(5, a.every))
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if r["status"] == "ausgeloest" and not a.no_write:
        B.write_json(os.path.join(a.trader_dir, "entry.json"), dict(r, erstellt_von="scalable-entry"))
    print(json.dumps(r, indent=2, ensure_ascii=False) if a.json else say(r))
    return {"ausgeloest": 0, "warten": 2}.get(r["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
