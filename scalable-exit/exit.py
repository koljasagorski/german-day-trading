#!/usr/bin/env python3
"""Ausstiegsplaner: Stop, Kursziel und Glattstell-Zeit, bevor du einsteigst.

    python3 exit.py plan                                    # aus trader/entry.json
    python3 exit.py plan --stop or-mitte --ziel 1R --write  # -> trader/plan.json
    python3 exit.py plan --symbol SAP.DE --einstieg 245.10 --stop 242.50 --ziel 2R
    python3 exit.py show                                    # den gespeicherten Plan lesen

Stop:  or-mitte (Mitte der Opening Range, Standard), or-tief (Range-Tief, long),
       or-hoch (Range-Hoch, short), pct:0.8 (0,8 % hinter dem Einstieg) oder ein Preis.
Short: kommt aus scalable-entry --richtung short (oder --richtung short): Stop ueber,
       Ziel unter dem Einstieg. Umsetzbar bei Scalable nur ueber einen Put-Turbo.
Ziel:  2R (Standard), 1R, 1.5R ... (Vielfaches des Risikos je Stueck) oder ein
       Preis. Standard 2R: Gebuehren und der Limit-Puffer druecken ein 1R-Ziel
       netto unter 1:1, und scalable-risiko misst netto.
Glatt: spaetestens zur Zeit "glatt_bis" aus trader/config.json (Standard
       Xetra-Titel 17:20 Uhr Berlin, US-Titel 15:50 Uhr New York, meist
       21:50 Uhr Berlin), egal wie es steht.

Scalable kennt keine OCO- oder Bracket-Orders. Der Plan sieht deshalb vor:
Stop-Loss als echte Order bei Scalable, Kursziel und Glattstellzeit als
Alarm (scalable-alarme); beim Alarm den Stop loeschen und verkaufen.
Kurse in der Waehrung der Kursdaten (US-Titel USD, deutsche Listings EUR).
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402


def tick(price):
    """Kursschritt grob nach Preisniveau (Xetra-Tickgroessen schwanken je Liquiditaetsklasse)."""
    if price < 10:
        return 0.001
    if price < 100:
        return 0.01
    return 0.05 if price >= 1000 else 0.01


def rnd(x, step):
    return round(round(x / step) * step, 4)


def make_plan(entry, stop_rule, target_rule, cfg, now=None):
    e = float(entry["einstieg"])
    sym = entry["symbol"]
    short = str(entry.get("richtung") or "long") == "short"
    sgn = -1 if short else 1
    oh, ol = entry.get("range_hoch"), entry.get("range_tief")
    step = tick(e)
    sr = str(stop_rule).lower()
    if sr in ("or-mitte", "or-mid"):
        if oh is None or ol is None:
            raise B.BoersenFehler("or-mitte braucht range_hoch und range_tief (aus scalable-entry)")
        stop = (oh + ol) / 2.0
    elif sr in ("or-tief", "or-low", "or-hoch", "or-high"):
        if short != (sr in ("or-hoch", "or-high")):
            raise B.BoersenFehler("%s passt nicht zu %s (long: or-tief, short: or-hoch)" % (sr, "short" if short else "long"))
        stop = oh if short else ol
        if stop is None:
            raise B.BoersenFehler("%s braucht die Range aus scalable-entry" % sr)
    elif sr.startswith("pct:"):
        stop = e * (1 - sgn * float(sr[4:].replace(",", ".")) / 100.0)
    else:
        try:
            stop = float(sr.replace(",", "."))
        except ValueError:
            raise B.BoersenFehler("Stop %r verstehe ich nicht (or-mitte, or-tief, pct:0.8, Preis)" % stop_rule)
    stop = rnd(stop, step)
    if sgn * (e - stop) <= 0:
        raise B.BoersenFehler("Stop %s liegt nicht %s dem Einstieg %s" % (B.zahl(stop), "ueber" if short else "unter", B.zahl(e)))
    risk = round(abs(e - stop), 4)
    tr = str(target_rule).upper().replace(",", ".")
    m = re.match(r"^(\d+(?:\.\d+)?)R$", tr)
    if m:
        target = rnd(e + sgn * float(m.group(1)) * risk, step)
    else:
        try:
            target = float(tr)
        except ValueError:
            raise B.BoersenFehler("Ziel %r verstehe ich nicht (1R, 2R oder Preis)" % target_rule)
    if sgn * (target - e) <= 0:
        raise B.BoersenFehler("Ziel %s liegt nicht %s dem Einstieg %s" % (B.zahl(target), "unter" if short else "ueber", B.zahl(e)))
    win = B.fenster(sym, cfg)
    datum = entry.get("datum") or (B.berlin_day(now).isoformat() if now else None)
    glatt_berlin = None
    if datum:
        try:
            glatt_berlin = B.fmt_berlin(B.zeit_utc(sym, B.D.fromisoformat(datum), win["glatt_bis"]))
        except B.BoersenFehler:
            glatt_berlin = None
    return {"erstellt_von": "scalable-exit", "symbol": sym, "side": "buy", "richtung": "short" if short else "long",
            "setup": entry.get("setup", "manuell"),
            "datum": datum,
            "waehrung": B.waehrung(sym), "referenz": B.referenz(sym),
            "einstieg": e, "stop": stop, "ziel": target, "risiko_je_stueck": risk,
            "chance_je_stueck": round(abs(target - e), 4), "chance_risiko": round(abs(target - e) / risk, 2),
            "stop_regel": stop_rule, "ziel_regel": target_rule, "glatt_bis": win["glatt_bis"],
            "glatt_bis_berlin": glatt_berlin or win["glatt_bis"],
            "range_hoch": oh, "range_tief": ol,
            "umsetzung": ["Kauf (Limit oder Market mit 4 %-Schutzlimit von Scalable)",
                          "nach Ausfuehrung: Stop-Loss-Verkaufsorder bei Scalable",
                          "Kursziel und Glattstellzeit als Alarm, dann Stop loeschen und verkaufen"]}


def say(p):
    w = p["waehrung"]
    if p.get("richtung") == "short":
        return ("%s SHORT: Einstieg %s %s, Stop %s (Risiko %s je Stueck), Ziel %s (%sR), glattstellen bis %s Uhr.\n"
                "Leerverkauf gibt es bei Scalable nicht: umsetzen nur ueber einen Put-Turbo (scalable-turbo)."
                % (p["symbol"], B.zahl(p["einstieg"]), w, B.zahl(p["stop"]), B.zahl(p["risiko_je_stueck"]),
                   B.zahl(p["ziel"]), B.zahl(p["chance_risiko"]), p["glatt_bis_berlin"]))
    return ("%s: Einstieg %s %s, Stop %s (Risiko %s je Stueck), Ziel %s (%sR), glattstellen bis %s Uhr.\n"
            "Umsetzung bei Scalable (kein OCO): Stop-Loss als Order, Ziel und %s Uhr als Alarm."
            % (p["symbol"], B.zahl(p["einstieg"]), w, B.zahl(p["stop"]), B.zahl(p["risiko_je_stueck"]),
               B.zahl(p["ziel"]), B.zahl(p["chance_risiko"]), p["glatt_bis_berlin"], p["glatt_bis_berlin"]))


def main(argv=None):
    p = argparse.ArgumentParser(description="Ausstiegsplaner")
    p.add_argument("cmd", choices=["plan", "show"])
    p.add_argument("--stop", default="or-mitte")
    p.add_argument("--ziel", default="2R")
    p.add_argument("--symbol")
    p.add_argument("--einstieg", type=float)
    p.add_argument("--range-hoch", type=float)
    p.add_argument("--range-tief", type=float)
    p.add_argument("--richtung", choices=["long", "short"], help="nur mit --symbol; sonst aus trader/entry.json")
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--write", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    path = os.path.join(a.trader_dir, "plan.json")
    try:
        if a.cmd == "show":
            plan = B.read_json(path, required=True)
        else:
            cfg = B.load_config(os.path.join(a.trader_dir, "config.json"))
            if a.symbol:
                entry = {"symbol": a.symbol.upper(), "einstieg": a.einstieg, "range_hoch": a.range_hoch,
                         "range_tief": a.range_tief, "setup": "manuell", "richtung": a.richtung or "long"}
                if a.einstieg is None:
                    raise B.BoersenFehler("--symbol braucht --einstieg")
            else:
                entry = B.read_json(os.path.join(a.trader_dir, "entry.json"), required=True)
                if entry.get("status") != "ausgeloest":
                    raise B.BoersenFehler("trader/entry.json ist nicht ausgeloest")
            plan = make_plan(entry, a.stop, a.ziel, cfg, B.parse_now(a.now))
            if a.write:
                B.write_json(path, plan)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2, ensure_ascii=False) if a.json else say(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
