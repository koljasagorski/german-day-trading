#!/usr/bin/env python3
"""Knock-out-Turbos fuer Long und Short: Produkt pruefen, auswaehlen und die Stueckzahl rechnen.

    python3 turbo.py kandidaten --datei trader/turbo_kandidaten.json   # bewerten, bestes -> trader/produkt.json
    python3 turbo.py kandidaten --datei DATEI --isin DE000HS0ABC1       # ein bestimmtes nehmen
    python3 turbo.py zeigen                                            # trader/produkt.json zum Plan
    python3 turbo.py order --write                                     # Stueckzahl -> trader/orders.json

Ein Turbo (Knock-out, Turbo Open End, Mini-Future) bildet den Basiswert mit Hebel ab:
  Call (long):  Wert = (Basiswert - Basispreis) x Bezugsverhaeltnis
  Put (short):  Wert = (Basispreis - Basiswert) x Bezugsverhaeltnis
Bei US-Basiswerten geteilt durch eurusd. Beruehrt der Basiswert die Knock-out-
Schwelle, verfaellt der Turbo, meist wertlos. Short heisst bei Scalable darum: Put kaufen.

Der Plan (scalable-exit) liegt auf dem Basiswert: Einstieg, Stop, Ziel. Daraus wird:
  Kurs am Stop   = Geld - |Einstieg - Stop| x Bezugsverhaeltnis
  Kurs am Ziel   = Geld + |Ziel - Einstieg| x Bezugsverhaeltnis
  Limit          = Brief + limit_puffer_pct
  Risiko/Stueck  = Limit - Kurs am Stop      (enthaelt den Spread)
  Stueck         = abrunden((max_verlust_pro_trade_eur - Gebuehren) / Risiko je Stueck)
Gebuehren: Partner-Emittent (derivate_partner) 0,99 EUR, im PRIME+ ab 250 EUR 0;
sonst wie Aktien am Handelsplatz (handelsplatz_derivate, Standard gettex).

Ein Kandidat faellt durch, wenn: falscher Typ (Call fuer long, Put fuer short), die
Knock-out-Schwelle nicht hinter dem Stop liegt oder naeher als ko_abstand_faktor (2) x
Stop-Abstand oder 1,5 % am Basiswert, Hebel ueber max_hebel (20, hart 50), Kurs aelter als kurs_max_alter_min, kein
gueltiger Geld/Brief-Kurs oder der Kurs am Stop nicht ueber 0 liegt.

Kandidaten holt Claude ueber Scalables MCP: search_derivatives (ISIN des Basiswerts),
dann get_security_quote je Produkt. Format:
  {"basiswert": "SAP.DE", "kandidaten": [{"isin": "DE000HS0ABC1", "name": "Turbo Call SAP",
    "emittent": "HSBC", "typ": "call", "basispreis": 90.0, "knockout": 90.0,
    "bezugsverhaeltnis": 0.1, "geld": 1.08, "brief": 1.09, "zeit_utc": "2026-12-07T08:39:00Z"}]}
"""

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

TYP = {"long": "call", "short": "put"}


def kurs_rund(x, up=False):
    """Zertifikatskurse: 3 Nachkommastellen unter 1 EUR, sonst 2."""
    step = 1000.0 if x < 1 else 100.0
    return (math.ceil(x * step - 1e-9) if up else math.floor(x * step + 1e-9)) / step


def richtung(plan):
    r = str(plan.get("richtung") or "long").lower()
    if r not in TYP:
        raise B.BoersenFehler("richtung %r unbekannt (long, short)" % r)
    return r


def bewerten(k, plan, cfg, now):
    """Kennzahlen und Gruende gegen einen Kandidaten. -> dict mit "ok" und "gruende"."""
    sym = plan["symbol"]
    r = richtung(plan)
    gr = []
    fx = 1.0
    if B.waehrung(sym) == "USD":
        if not cfg.get("eurusd"):
            raise B.BoersenFehler("%s notiert in USD: \"eurusd\" in trader/config.json setzen" % sym)
        fx = float(cfg["eurusd"])
    try:
        ratio = float(k["bezugsverhaeltnis"])
        ko = float(k["knockout"])
        bp = float(k.get("basispreis", ko))
        geld, brief = float(k["geld"]), float(k["brief"])
    except (KeyError, TypeError, ValueError):
        return {"isin": k.get("isin"), "ok": False, "gruende": ["Daten unvollstaendig (bezugsverhaeltnis, knockout, geld, brief)"]}
    e, s, t = float(plan["einstieg"]), float(plan["stop"]), float(plan["ziel"])
    typ = str(k.get("typ", "")).lower()
    if typ != TYP[r]:
        gr.append("%s passt nicht zu %s (%s noetig)" % (typ or "?", r, TYP[r]))
    if geld <= 0 or brief < geld:
        gr.append("kein gueltiger Geld/Brief-Kurs")
    t_q = k.get("zeit_utc")
    max_min = float(cfg.get("kurs_max_alter_min", 15))
    if not t_q or B.frischer_kurs({"kurse": {"x": {"zeit_utc": t_q}}}, "x", now, max_min) is None:
        gr.append("Kurs aelter als %d Minuten oder ohne Zeit" % max_min)
    stop_ab = abs(e - s)
    ko_ab = (e - ko) if r == "long" else (ko - e)
    hinter = (ko < s) if r == "long" else (ko > s)
    faktor = ko_ab / stop_ab if stop_ab else 0
    if not hinter:
        gr.append("Knock-out %s liegt nicht hinter dem Stop %s" % (B.zahl(ko), B.zahl(s)))
    elif faktor + 1e-9 < float(cfg.get("ko_abstand_faktor", 2.0)):
        gr.append("Knock-out nur %sx so weit weg wie der Stop (mindestens %s)" % (B.zahl(faktor, 1),
                                                                                  B.zahl(cfg.get("ko_abstand_faktor", 2.0), 1)))
    move_stop = stop_ab * ratio / fx
    move_ziel = abs(t - e) * ratio / fx
    innen = max(0.0, (e - bp) if r == "long" else (bp - e)) * ratio / fx
    hebel = (e * ratio / fx) / brief if brief > 0 else 0
    max_h = min(float(cfg.get("max_hebel", 20)), float(B.HEBEL_HART))
    if hebel > max_h + 1e-9:
        gr.append("Hebel %s ueber max_hebel %s (hart %s)" % (B.zahl(hebel, 1), B.zahl(max_h, 0), B.HEBEL_HART))
    ko_min = max(float(cfg.get("ko_min_abstand_pct", B.KO_ABSTAND_HART_PCT)), B.KO_ABSTAND_HART_PCT)
    if e and ko_ab / e * 100 + 1e-9 < ko_min:
        gr.append("Knock-out nur %s %% vom Basiswert entfernt (mindestens %s %%)" % (B.zahl(ko_ab / e * 100, 2), B.zahl(ko_min, 1)))
    lp = cfg.get("limit_puffer_pct", 0.2)
    limit = kurs_rund(brief * (1 + lp / 100.0), up=True) if brief > 0 else 0
    stop_k = kurs_rund(geld - move_stop) if geld > 0 else 0
    ziel_k = kurs_rund(geld + move_ziel)
    if stop_k <= 0:
        gr.append("Kurs am Stop waere %s: Turbo zu nah am Knock-out" % B.zahl(geld - move_stop, 3))
    risiko = limit - stop_k
    spread = brief - geld
    return {"isin": k.get("isin"), "name": k.get("name"), "emittent": k.get("emittent"), "typ": typ,
            "basispreis": bp, "knockout": ko, "bezugsverhaeltnis": ratio, "geld": geld, "brief": brief,
            "zeit_utc": t_q, "partner": B.ist_partner(k.get("emittent"), cfg),
            "hebel": round(hebel, 2), "ko_faktor": round(faktor, 2), "innerer_wert": round(innen, 4),
            "aufgeld": round(brief - innen, 4), "spread": round(spread, 4),
            "spread_anteil_risiko": round(spread / risiko, 4) if risiko > 0 else None,
            "limit_eur": limit, "stop_eur": stop_k, "ziel_eur": ziel_k, "risiko_je_stueck": round(risiko, 4),
            "ok": not gr, "gruende": gr}


def auswaehlen(doc, plan, cfg, now, isin=None):
    if doc.get("basiswert") and doc["basiswert"].upper() != plan["symbol"].upper():
        raise B.BoersenFehler("Kandidaten fuer %s, der Plan ist fuer %s" % (doc["basiswert"], plan["symbol"]))
    rows = [bewerten(k, plan, cfg, now) for k in doc.get("kandidaten", [])]
    if not rows:
        raise B.BoersenFehler("Keine Kandidaten in der Datei")
    if isin:
        rows = [r for r in rows if str(r["isin"]).upper() == isin.upper()]
        if not rows:
            raise B.BoersenFehler("%s ist nicht unter den Kandidaten" % isin)
    good = sorted([r for r in rows if r["ok"]],
                  key=lambda r: (r["spread_anteil_risiko"], -r["ko_faktor"], not r["partner"]))
    return rows, (good[0] if good else None)


def order(produkt, plan, cfg, portfolio=None):
    """Kauf-Ticket fuer den Turbo (Call oder Put). Short = Put kaufen."""
    venue = cfg.get("handelsplatz_derivate", "gettex")
    if venue not in B.HANDELSPLAETZE:
        raise B.BoersenFehler("handelsplatz_derivate %r unbekannt" % venue)
    limit, stop, ziel = float(produkt["limit_eur"]), float(produkt["stop_eur"]), float(produkt["ziel_eur"])
    risk = limit - stop
    if risk <= 0 or stop <= 0:
        raise B.BoersenFehler("Turbo-Stop ungueltig (Kurs am Stop %s)" % B.zahl(stop, 3))
    partner = bool(produkt.get("partner"))
    cash = float((portfolio or {}).get("cash_eur", cfg["budget_eur"]))
    budget = min(float(cfg["budget_eur"]), cash)
    cap = min(budget * (1 - cfg["cash_puffer_pct"] / 100.0), float(cfg["budget_eur"]) * cfg["max_position_pct"] / 100.0,
              float(cfg["max_order_eur"]))
    max_loss = float(cfg["max_verlust_pro_trade_eur"])
    qty = 0
    for _ in range(3):
        fees = B.roundtrip_gebuehr(venue, max(qty, 1) * limit, cfg, partner)
        q_loss = int(math.floor((max_loss - fees) / risk + 1e-9)) if max_loss > fees else 0
        qty = max(0, min(q_loss, int(math.floor(cap / limit + 1e-9))))
    fees = B.roundtrip_gebuehr(venue, max(qty, 1) * limit, cfg, partner)
    if qty == 0:
        raise B.BoersenFehler("Kein ganzes Stueck passt: Risiko je Stueck %s, Gebuehren %s" % (B.eur(risk), B.eur(fees)))
    volume = qty * limit
    loss = qty * risk + fees
    gain = qty * (ziel - limit) - fees
    tax = max(0.0, gain) * B.steuersatz(cfg.get("kirchensteuer"))
    r = richtung(plan)
    warn = ["Knock-out-Produkt: beruehrt %s die Schwelle %s, ist der Einsatz von %s meist verloren "
            "(auch ueber eine Kursluecke ueber Nacht, darum glattstellen bis %s Uhr)"
            % (plan["symbol"], B.zahl(produkt["knockout"]), B.eur(volume), plan.get("glatt_bis_berlin", plan["glatt_bis"])),
            "Emittentenrisiko: faellt %s aus, ist der Turbo wertlos, egal wo der Basiswert steht"
            % (produkt.get("emittent") or "der Emittent"),
            "Stop und Ziel sind aus dem Bezugsverhaeltnis geschaetzt; der Emittent stellt den Kurs. "
            "Vor der Order frisch quotieren lassen"]
    if fees / loss * 100 > cfg["max_gebuehren_anteil_pct"]:
        warn.append("Gebuehren sind %s %% des Max-Verlusts" % B.zahl(fees / loss * 100, 0))
    if volume < float(cfg.get("min_order_eur", 0)):
        warn.append("Ordervolumen %s unter min_order_eur" % B.eur(volume))
    return {"symbol": produkt["isin"], "isin": produkt["isin"], "name": produkt.get("name"), "instrument": "turbo",
            "art": "derivat", "side": "buy", "stueck": qty, "ordertyp": "limit", "limit_eur": limit,
            "handelsplatz": venue, "gueltig": "heute", "stop_eur": stop, "ziel_eur": ziel,
            "glatt_bis": plan.get("glatt_bis_berlin", plan["glatt_bis"]),
            "basiswert": plan["symbol"], "richtung": r, "typ": produkt["typ"], "emittent": produkt.get("emittent"),
            "partner": partner, "basispreis": produkt["basispreis"], "knockout": produkt["knockout"],
            "bezugsverhaeltnis": produkt["bezugsverhaeltnis"], "hebel": produkt["hebel"], "ko_faktor": produkt["ko_faktor"],
            "geld": produkt["geld"], "brief": produkt["brief"], "produkt_zeit_utc": produkt["zeit_utc"],
            "basis_einstieg": plan["einstieg"], "basis_stop": plan["stop"], "basis_ziel": plan["ziel"],
            "einstieg_eur": limit, "volumen_eur": round(volume, 2), "gebuehren_eur": round(fees, 2),
            "max_verlust_eur": round(loss, 2), "chance_brutto_eur": round(qty * (ziel - limit), 2),
            "netto_am_ziel_eur": round(gain - tax, 2), "steuer_am_ziel_eur": round(tax, 2),
            "chance_risiko_netto": round(gain / loss, 2) if loss else None,
            "datum": plan.get("datum"), "setup": plan.get("setup"), "warnungen": warn}


def say_rows(rows, best):
    out = []
    for r in rows:
        if r["ok"]:
            out.append("%s %s %s (%s): KO %s, Hebel %s, KO %sx Stop-Abstand, Spread %s = %s des Risikos%s" % (
                "*" if best and r["isin"] == best["isin"] else " ", r["isin"], r["typ"].upper(), r.get("emittent") or "?",
                B.zahl(r["knockout"]), B.zahl(r["hebel"], 1), B.zahl(r["ko_faktor"], 1), B.zahl(r["spread"], 3),
                B.pct(r["spread_anteil_risiko"]), ", Partner" if r["partner"] else ""))
        else:
            out.append("  %s: faellt durch: %s" % (r["isin"], "; ".join(r["gruende"])))
    out.append("Gewaehlt: %s" % (best["isin"] if best else "keiner"))
    return "\n".join(out)


def say_order(o):
    lines = ["KAUF %d %s (Turbo %s auf %s, %s, KO %s, Bezug %s), Limit %s, %s, gueltig heute (Volumen %s)" % (
        o["stueck"], o["isin"], o["typ"].upper(), o["basiswert"], o.get("emittent") or "?", B.zahl(o["knockout"]),
        B.zahl(o["bezugsverhaeltnis"], 3), B.preis(o["limit_eur"]), B.HANDELSPLAETZE[o["handelsplatz"]]["name"],
        B.eur(o["volumen_eur"])),
        "  %s auf %s: Stop %s (Turbo ca. %s), Ziel %s (Turbo ca. %s), glatt bis %s Uhr" % (
            o["richtung"].upper(), o["basiswert"], B.zahl(o["basis_stop"]), B.zahl(o["stop_eur"], 3),
            B.zahl(o["basis_ziel"]), B.zahl(o["ziel_eur"], 3), o["glatt_bis"]),
        "  Hebel %s; Gebuehren %s; Max-Verlust am Stop %s; am Ziel netto %s nach Steuern" % (
            B.zahl(o["hebel"], 1), B.eur(o["gebuehren_eur"]), B.eur(o["max_verlust_eur"]), B.eur(o["netto_am_ziel_eur"]))]
    for w in o["warnungen"]:
        lines.append("  Achtung: " + w)
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Knock-out-Turbos (long und short)")
    p.add_argument("cmd", choices=["kandidaten", "zeigen", "order"])
    p.add_argument("--datei")
    p.add_argument("--isin")
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--write", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = a.trader_dir
    try:
        cfg = B.load_config(os.path.join(d, "config.json"))
        if not cfg.get("derivate_erlaubt"):
            raise B.BoersenFehler("Derivate sind aus. Erst nach bewusster Entscheidung \"derivate_erlaubt\": true "
                                  "in trader/config.json setzen")
        plan = B.read_json(os.path.join(d, "plan.json"), required=True)
        now = B.parse_now(a.now)
        ppath = os.path.join(d, "produkt.json")
        if a.cmd == "kandidaten":
            doc = B.read_json(a.datei or os.path.join(d, "turbo_kandidaten.json"), required=True)
            rows, best = auswaehlen(doc, plan, cfg, now, a.isin)
            if best:
                B.write_json(ppath, dict(best, basiswert=plan["symbol"], richtung=richtung(plan)))
            print(json.dumps({"kandidaten": rows, "gewaehlt": best}, indent=2, ensure_ascii=False) if a.json
                  else say_rows(rows, best))
            return 0 if best else 1
        produkt = B.read_json(ppath, required=True)
        if produkt.get("basiswert", "").upper() != plan["symbol"].upper() or produkt.get("richtung") != richtung(plan):
            raise B.BoersenFehler("trader/produkt.json passt nicht zum Plan (Basiswert oder Richtung): neu waehlen")
        fresh = bewerten(produkt, plan, cfg, now)
        if a.cmd == "zeigen":
            print(json.dumps(fresh, indent=2, ensure_ascii=False) if a.json else say_rows([fresh], fresh if fresh["ok"] else None))
            return 0 if fresh["ok"] else 1
        if not fresh["ok"]:
            raise B.BoersenFehler("Produkt faellt durch: " + "; ".join(fresh["gruende"]))
        o = order(dict(produkt, **fresh), plan, cfg, B.read_json(os.path.join(d, "portfolio.json")))
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if a.write:
        B.write_json(os.path.join(d, "orders.json"), {"erstellt_von": "scalable-turbo", "orders": [o]})
    print(json.dumps(o, indent=2, ensure_ascii=False) if a.json else say_order(o))
    return 0


if __name__ == "__main__":
    sys.exit(main())
