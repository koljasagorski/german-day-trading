#!/usr/bin/env python3
"""Kursalarme: klingelt, wenn ein Kurs, der Stop, das Ziel oder die Glattstellzeit erreicht ist.

    python3 alarme.py add --from-plan                       # Stop, Ziel, Glattstellen aus trader/orders.json
    python3 alarme.py add --symbol SAP.DE --typ ueber --wert 250
    python3 alarme.py add --typ zeit --wert 09:00 --notiz "Xetra-Eroeffnung"
    python3 alarme.py check                                 # holt Kurse, klingelt einmal je Alarm
    python3 alarme.py check --offline trader/prices.json --now "2026-12-07 11:00"
    python3 alarme.py list | remove --id 3 | scalable

Typen: ueber, unter (Kurs in Kurswaehrung), stop, ziel, einstand (EUR-Ticket, bei
US-Titeln umgerechnet), zeit (HH:MM Berlin, nur an Handelstagen), glatt
(Glattstellzeit), verfall (Ende des Einstiegsfensters: offenen Kauf loeschen).
"einstand" klingelt bei +1R: Stop auf Einstand nachziehen (scalable-order nachziehen),
denn Scalable kennt keinen Trailing-Stop.

Kurse: zuerst frische Eintraege in trader/prices.json, die Claude aus Scalables
get_security_quote schreibt ({"kurse": {"SAP.DE": {"kurs": 101.2, "geld": 101.15,
"brief": 101.25, "waehrung": "EUR", "zeit_utc": "..."}}}), sonst Yahoo ("quelle" in
der Config: auto, scalable, yahoo). Yahoo-Kurse werden mit "quelle": "yahoo" in
trader/prices.json ergaenzt (fuer scalable-budget).
"scalable" listet die Alarme als Vorlage fuer Scalables create_price_alert, damit
sie auch in der App klingeln, wenn der Rechner aus ist.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

TYPEN = ("ueber", "unter", "stop", "ziel", "einstand", "zeit", "glatt", "verfall")
KURS_TYPEN = ("ueber", "unter", "stop", "ziel", "einstand")
ZEIT_TYPEN = ("zeit", "glatt", "verfall")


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


def _entry(q):
    return (float(q["kurs"]), B._ts(q["zeit_utc"]), q.get("waehrung"))


def get_quotes(symbols, offline=None, getter=None, cfg=None, prices=None, now=None):
    """{symbol: (kurs, zeit_utc, waehrung oder None)}, Fehlerliste, neue Yahoo-Kurse."""
    out, errors, fetched = {}, [], {}
    if offline:
        doc = B.read_json(offline, required=True) or {}
        for s in symbols:
            q = doc.get("kurse", {}).get(s)
            if q:
                out[s] = _entry(q)
            else:
                errors.append(s)
        return out, errors, fetched
    cfg = cfg or {}
    quelle = str(cfg.get("quelle") or "auto").lower()
    max_min = float(cfg.get("kurs_max_alter_min", 15))
    need = []
    for s in symbols:
        q = B.frischer_kurs(prices, s, now, max_min) if (now and quelle != "yahoo") else None
        if q and quelle == "scalable" and q.get("quelle") == "yahoo":
            q = None
        if q:
            out[s] = _entry(q)
        elif quelle == "scalable":
            errors.append("%s (kein frischer Scalable-Kurs: get_security_quote holen und in trader/prices.json "
                          "schreiben)" % s)
        else:
            need.append(s)
    for i, s in enumerate(need):
        try:
            px, ts = parse_quote(B.fetch_chart(s, "1d", "5m", getter), s)
            out[s] = (px, ts, None)
            fetched[s] = {"kurs": px, "zeit_utc": ts.isoformat() + "Z", "quelle": "yahoo"}
        except B.BoersenFehler as e:
            errors.append("%s (%s)" % (s, e))
        if i + 1 < len(need):
            B.SLEEP(B.PAUSE)
    return out, errors, fetched


def eur_kurs(quote, symbol, cfg):
    """Kurs in EUR. Scalable-Kurse ("waehrung": "EUR") sind es schon, Yahoo-Kurse
    von US-Titeln werden mit eurusd umgerechnet."""
    if quote[2] == "EUR":
        return quote[0]
    return B.to_eur(quote[0], symbol, cfg)


def rings(rule, quote, now, cfg):
    t = rule["typ"]
    if t in ZEIT_TYPEN:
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
    if t in ("stop", "ziel", "einstand"):
        px = eur_kurs(quote, rule["symbol"], cfg)
    if t in ("ueber", "ziel", "einstand"):
        return px >= rule["wert"]
    return px <= rule["wert"]


def evaluate(rules, quotes, state, now, cfg):
    day = B.berlin_day(now).isoformat()
    rang = state.setdefault("geklingelt", {})
    out = []
    for r in rules:
        key = str(r["id"])
        if rang.get(key) == day or (r["typ"] not in ZEIT_TYPEN and rang.get(key)):
            continue
        q = quotes.get(r.get("symbol")) if r.get("symbol") else None
        if rings(r, q, now, cfg):
            rang[key] = day
            out.append(dict(r, kurs=q[0] if q else None))
    return out


def text(r):
    t = r["typ"]
    sym = r.get("produkt") or r.get("symbol") or ""
    if t == "zeit":
        return "ZEIT %s Uhr: %s" % (r["wert"], r.get("notiz") or "")
    if t == "glatt":
        return ("GLATTSTELLEN %s: Zeit erreicht. Offene Orders loeschen (cancel_order: Stop-Loss und eine nicht "
                "ausgefuehrte Kauf-Order, denn Limits gelten bei Scalable sonst bis zu 360 Tage), dann verkaufen "
                "(scalable-order flatten)." % sym)
    if t == "verfall":
        return ("EINSTIEGSFENSTER %s vorbei (%s Uhr): eine noch nicht ausgefuehrte Kauf-Order mit cancel_order "
                "loeschen. Ein Limit gilt bei Scalable sonst bis zu 360 Tage." % (sym, r["wert"]))
    if t == "einstand":
        return ("+1R %s bei %s erreicht: Stop auf Einstand nachziehen (scalable-order nachziehen --symbol %s; "
                "den alten Stop vorher mit cancel_order loeschen)." % (sym, B.eur(r["wert"]), sym))
    if t == "stop":
        return "STOP %s bei %s erreicht: pruefen, ob die Stop-Order bei Scalable ausgefuehrt wurde." % (sym, B.eur(r["wert"]))
    if t == "ziel":
        return "ZIEL %s bei %s erreicht: Stop-Loss loeschen und verkaufen (scalable-order flatten)." % (sym, B.eur(r["wert"]))
    return "%s %s %s %s (Kurs %s)" % (r.get("symbol") or "", "ueber" if t == "ueber" else "unter", B.zahl(r["wert"]), r.get("notiz") or "",
                                       B.zahl(r.get("kurs")))


def aktien_alarme(o, cfg, plan):
    sym = o["symbol"]
    new = []
    if o.get("stop_eur"):
        new.append({"symbol": sym, "typ": "stop", "wert": o["stop_eur"]})
    if o.get("ziel_eur"):
        new.append({"symbol": sym, "typ": "ziel", "wert": o["ziel_eur"]})
    lim = o.get("limit_eur") or o.get("einstieg_eur")
    k = float(cfg.get("einstand_bei_r", 1.0) or 0)
    if o.get("stop_eur") and lim and k:
        one_r = round(float(lim) + k * (float(lim) - float(o["stop_eur"])), 2)
        if not o.get("ziel_eur") or one_r < float(o["ziel_eur"]):
            new.append({"symbol": sym, "typ": "einstand", "wert": one_r})
    new.append({"symbol": sym, "typ": "verfall", "wert": B.fenster(sym, cfg)["nicht_nach"]})
    new.append({"symbol": sym, "typ": "glatt", "wert": plan.get("glatt_bis") or B.fenster(sym, cfg)["glatt_bis"]})
    return new


def turbo_alarme(o, cfg, plan):
    """Alarme fuer einen Turbo auf den Basiswert (den liefert jede Kursquelle, auch Yahoo).
    Long: Stop unter, Ziel ueber; Short (Put): umgekehrt."""
    base, isin = o["basiswert"], o["symbol"]
    short = o.get("richtung") == "short"
    e, s, t = float(o["basis_einstieg"]), float(o["basis_stop"]), float(o["basis_ziel"])
    hin, zur = ("unter", "ueber") if short else ("ueber", "unter")
    new = [{"symbol": base, "typ": zur, "wert": s, "produkt": isin,
            "notiz": "STOP Turbo %s: pruefen, ob die Stop-Order ausgefuehrt wurde (list_portfolio_transactions)" % isin},
           {"symbol": base, "typ": hin, "wert": t, "produkt": isin,
            "notiz": "ZIEL Turbo %s: Stop loeschen (cancel_order), dann scalable-order flatten --symbol %s" % (isin, isin)}]
    k = float(cfg.get("einstand_bei_r", 1.0) or 0)
    one_r = round(e + k * (e - s), 4)
    if k and ((one_r > t) if short else (one_r < t)):
        new.append({"symbol": base, "typ": hin, "wert": one_r, "produkt": isin,
                    "notiz": "+1R Turbo %s: Stop auf Einstand nachziehen (scalable-order nachziehen --symbol %s)"
                    % (isin, isin)})
    new.append({"symbol": base, "typ": "verfall", "wert": B.fenster(base, cfg)["nicht_nach"], "produkt": isin})
    new.append({"symbol": base, "typ": "glatt", "wert": plan.get("glatt_bis") or B.fenster(base, cfg)["glatt_bis"],
                "produkt": isin})
    return new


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
                new = turbo_alarme(o, cfg, plan) if o.get("instrument") == "turbo" else aktien_alarme(o, cfg, plan)
            else:
                if not a.typ or a.wert is None:
                    raise B.BoersenFehler("add braucht --typ und --wert (oder --from-plan)")
                if a.typ in ZEIT_TYPEN:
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
                if r["typ"] in KURS_TYPEN:
                    print("create_price_alert: %s, %s %s" % (r["symbol"], "Kurs steigt ueber" if r["typ"] in ("ueber", "ziel", "einstand")
                                                             else "Kurs faellt unter", B.zahl(r["wert"])))
            print("Zeitalarme kann Scalable nicht; die bleiben lokal (alarme.py check).")
            return 0
        now = B.parse_now(a.now)
        syms = sorted({r["symbol"] for r in rules if r.get("symbol") and r["typ"] in KURS_TYPEN})
        ppath = os.path.join(d, "prices.json")
        prices = B.read_json(ppath, {}) or {}
        quotes, errors, fetched = get_quotes(syms, a.offline, cfg=cfg, prices=prices, now=now)
        if fetched:
            prices.setdefault("kurse", {}).update(fetched)
            B.write_json(ppath, prices)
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
