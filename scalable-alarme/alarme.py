#!/usr/bin/env python3
"""Kursalarme: klingelt, wenn ein Kurs, der Stop, das Ziel oder die Glattstellzeit erreicht ist.

    python3 alarme.py add --from-plan                       # Stop, Ziel, Glattstellen aus trader/orders.json
    python3 alarme.py add --symbol SAP.DE --typ ueber --wert 250
    python3 alarme.py add --typ zeit --wert 09:00 --notiz "Xetra-Eroeffnung"
    python3 alarme.py check                                 # holt Kurse, klingelt einmal je Alarm
    python3 alarme.py check --offline trader/prices.json --now "2026-12-07 11:00"
    python3 alarme.py list | remove --id 3 | scalable

Typen: ueber, unter (Kurs in Kurswaehrung), stop, ziel (EUR-Ticket, bei US-Titeln
umgerechnet), zeit (HH:MM Berlin, nur an Handelstagen), glatt (Glattstellzeit).
check schreibt die Kurse nach trader/prices.json (fuer scalable-budget).
"scalable" listet die Alarme als Vorlage fuer Scalables create_price_alert, damit
sie auch in der App klingeln, wenn der Rechner aus ist.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

TYPEN = ("ueber", "unter", "stop", "ziel", "zeit", "glatt")


def parse_quote(text, sym):
    doc = json.loads(text) if isinstance(text, str) else text
    try:
        meta = doc["chart"]["result"][0]["meta"]
        return float(meta["regularMarketPrice"]), B._ts(meta["regularMarketTime"])
    except (KeyError, IndexError, TypeError, ValueError):
        bars = B.parse_bars(doc, sym)
        if not bars:
            raise B.BoersenFehler("Kein Kurs fuer %s" % sym)
        return bars[-1][4], bars[-1][0] + B.TD(minutes=5)


def get_quotes(symbols, offline=None, getter=None):
    out, errors = {}, []
    if offline:
        doc = B.read_json(offline, required=True) or {}
        for s in symbols:
            q = doc.get("kurse", {}).get(s)
            if q:
                out[s] = (float(q["kurs"]), B._ts(q["zeit_utc"]))
            else:
                errors.append(s)
        return out, errors
    for i, s in enumerate(symbols):
        try:
            out[s] = parse_quote(B.fetch_chart(s, "1d", "5m", getter), s)
        except B.BoersenFehler as e:
            errors.append("%s (%s)" % (s, e))
        if i + 1 < len(symbols):
            B.SLEEP(B.PAUSE)
    return out, errors


def rings(rule, quote, now, cfg):
    t = rule["typ"]
    if t in ("zeit", "glatt"):
        if not B.is_handelstag(B.berlin_day(now), "de"):
            return False
        if t == "zeit":
            return now >= B.at_berlin(B.berlin_day(now), rule["wert"])
        sym = rule["symbol"]
        day = B.session_day(now, B.referenz(sym))
        return now >= B.zeit_utc(sym, day, rule["wert"])
    if quote is None:
        return False
    px = quote[0]
    if t in ("stop", "ziel"):
        px = B.to_eur(px, rule["symbol"], cfg)
    if t in ("ueber", "ziel"):
        return px >= rule["wert"]
    return px <= rule["wert"]


def evaluate(rules, quotes, state, now, cfg):
    day = B.berlin_day(now).isoformat()
    rang = state.setdefault("geklingelt", {})
    out = []
    for r in rules:
        key = str(r["id"])
        if rang.get(key) == day or (r["typ"] not in ("zeit", "glatt") and rang.get(key)):
            continue
        q = quotes.get(r.get("symbol")) if r.get("symbol") else None
        if rings(r, q, now, cfg):
            rang[key] = day
            out.append(dict(r, kurs=q[0] if q else None))
    return out


def text(r):
    t = r["typ"]
    sym = r.get("symbol") or ""
    if t == "zeit":
        return "ZEIT %s Uhr: %s" % (r["wert"], r.get("notiz") or "")
    if t == "glatt":
        return "GLATTSTELLEN %s: Zeit erreicht. Stop-Loss loeschen (cancel_order) und verkaufen (scalable-order flatten)." % sym
    if t == "stop":
        return "STOP %s bei %s erreicht: pruefen, ob die Stop-Order bei Scalable ausgefuehrt wurde." % (sym, B.eur(r["wert"]))
    if t == "ziel":
        return "ZIEL %s bei %s erreicht: Stop-Loss loeschen und verkaufen (scalable-order flatten)." % (sym, B.eur(r["wert"]))
    return "%s %s %s %s (Kurs %s)" % (sym, "ueber" if t == "ueber" else "unter", B.zahl(r["wert"]), r.get("notiz") or "",
                                       B.zahl(r.get("kurs")))


def main(argv=None):
    p = argparse.ArgumentParser(description="Kursalarme")
    p.add_argument("cmd", choices=["add", "check", "list", "remove", "scalable"])
    p.add_argument("--from-plan", action="store_true")
    p.add_argument("--symbol")
    p.add_argument("--typ", choices=TYPEN)
    p.add_argument("--wert")
    p.add_argument("--notiz")
    p.add_argument("--id", type=int)
    p.add_argument("--offline")
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = a.trader_dir
    path = os.path.join(d, "alerts.json")
    spath = os.path.join(d, "state", "alerts.json")
    try:
        cfg = B.load_config(os.path.join(d, "config.json"))
        doc = B.read_json(path, {"alarme": []}) or {"alarme": []}
        rules = doc["alarme"]
        if a.cmd == "add":
            new = []
            if a.from_plan:
                orders = (B.read_json(os.path.join(d, "orders.json"), required=True) or {}).get("orders", [])
                plan = B.read_json(os.path.join(d, "plan.json"), {}) or {}
                buys = [o for o in orders if o.get("side") == "buy"]
                if not buys:
                    raise B.BoersenFehler("Kein Kauf-Ticket in trader/orders.json")
                o = buys[0]
                sym = o["symbol"]
                if o.get("stop_eur"):
                    new.append({"symbol": sym, "typ": "stop", "wert": o["stop_eur"]})
                if o.get("ziel_eur"):
                    new.append({"symbol": sym, "typ": "ziel", "wert": o["ziel_eur"]})
                new.append({"symbol": sym, "typ": "glatt", "wert": plan.get("glatt_bis") or B.fenster(sym, cfg)["glatt_bis"]})
            else:
                if not a.typ or a.wert is None:
                    raise B.BoersenFehler("add braucht --typ und --wert (oder --from-plan)")
                if a.typ in ("zeit", "glatt"):
                    B.parse_hhmm(a.wert)
                    val = a.wert
                else:
                    val = float(a.wert.replace(",", "."))
                if a.typ != "zeit" and not a.symbol:
                    raise B.BoersenFehler("--symbol fehlt")
                new.append({"symbol": a.symbol.upper() if a.symbol else None, "typ": a.typ, "wert": val, "notiz": a.notiz})
            nid = max([r["id"] for r in rules] or [0])
            for r in new:
                nid += 1
                r["id"] = nid
                rules.append(r)
            B.write_json(path, doc)
            for r in new:
                print("Alarm %d: %s %s %s" % (r["id"], r.get("symbol") or "", r["typ"], r["wert"]))
            return 0
        if a.cmd == "list":
            for r in rules:
                print("%d: %s %s %s %s" % (r["id"], r.get("symbol") or "-", r["typ"], r["wert"], r.get("notiz") or ""))
            return 0
        if a.cmd == "remove":
            doc["alarme"] = [r for r in rules if r["id"] != a.id]
            B.write_json(path, doc)
            print("Alarm %s entfernt" % a.id)
            return 0
        if a.cmd == "scalable":
            for r in rules:
                if r["typ"] in ("ueber", "unter", "stop", "ziel"):
                    print("create_price_alert: %s, %s %s" % (r["symbol"], "Kurs steigt ueber" if r["typ"] in ("ueber", "ziel")
                                                             else "Kurs faellt unter", B.zahl(r["wert"])))
            print("Zeitalarme kann Scalable nicht; die bleiben lokal (alarme.py check).")
            return 0
        now = B.parse_now(a.now)
        syms = sorted({r["symbol"] for r in rules if r.get("symbol") and r["typ"] not in ("zeit", "glatt")})
        quotes, errors = get_quotes(syms, a.offline)
        if quotes and not a.offline:
            B.write_json(os.path.join(d, "prices.json"), {"quelle": "yahoo", "kurse": {
                s: {"kurs": q[0], "zeit_utc": q[1].isoformat() + "Z"} for s, q in quotes.items()}})
        state = B.read_json(spath, {}) or {}
        hit = evaluate(rules, quotes, state, now, cfg)
        B.write_json(spath, state)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"geklingelt": hit, "fehler": errors}, indent=2, ensure_ascii=False, default=str))
    else:
        for r in hit:
            print("ALARM " + text(r))
        if not hit:
            print("Kein Alarm (%s Uhr)" % B.fmt_berlin(now))
        if errors:
            print("Ohne Kurs: %s" % ", ".join(errors))
    return 0 if hit else 2


if __name__ == "__main__":
    sys.exit(main())
