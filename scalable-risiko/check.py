#!/usr/bin/env python3
"""Risiko-Manager: prueft jede Order gegen deine Grenzen, bevor sie zu Scalable darf.

    python3 check.py                      # trader/orders.json -> PASS/BLOCK, schreibt trader/state/risk.json
    python3 check.py --json
    python3 check.py --no-write
    python3 check.py --no-write --now "2026-12-07 09:40"   # nur zum Ausprobieren; ein PASS mit
                                                           # gepinnter Uhr wird nie gespeichert

Einstieg (Kauf) wird blockiert, wenn:
  - Symbol gesperrt, Stueckzahl/Limit/Handelsplatz fehlerhaft
  - der Handelsplatz jetzt nicht handelt (Feiertag, Uhrzeit, US-Titel auf Xetra)
  - ausserhalb des Einstiegsfensters (config: einstieg_de / einstieg_us)
  - kein Stop unter dem Limit (stop_pflicht)
  - Verlust am Stop inkl. Gebuehren > max_verlust_pro_trade_eur (gemessen vom Limit)
  - Chance:Risiko netto (nach Gebuehren) < min_chance_risiko
  - heutiger Verlust + offenes Risiko + dieses Risiko > max_tagesverlust_eur
  - Trades heute >= max_trades_pro_tag, Orders heute >= max_orders_pro_tag
  - Volumen > max_order_eur, > Cash minus Puffer oder > max_position_pct
  - dieselbe Order (Fingerabdruck) wurde heute schon platziert
  - der Spread (Geld/Brief aus trader/prices.json) frisst mehr als
    max_spread_anteil_pct (25 %) des Verlusts am Stop
  - im Modus live kein frischer Geld/Brief-Kurs von Scalable vorliegt
    (kurs_pflicht_live) oder das Limit mehr als max_limit_ueber_brief_pct (2 %)
    ueber dem Brief liegt
  - es ein Market-Kauf ist (market_kauf_erlaubt ist aus: Scalable fuellt bis 4 % ueber Brief)
  - die Gebuehren mehr als max_gebuehren_anteil_pct (20, hart 20) % des Verlusts
    am Stop ausmachen; die Meldung nennt den Mindesteinsatz fuer diesen Stop-Abstand
  - heute schon max_verlusttrades_pro_tag (2) Trades mit Verlust geschlossen wurden
  - es nach einstieg_spaetestens_berlin (21:30) ist
  - ein Termin aus trader/termine.json (Fed, EZB, US-Daten, Zahlen) in
    termin_sperre_vor_min (30) Minuten ansteht oder vor weniger als
    termin_sperre_nach_min (15) Minuten war
  - im Modus live das Konto (Cash + Bestand) unter min_konto_live_eur (50) liegt
Warnungen: Volumen unter min_order_eur, US-Kurs aus
Umrechnung, ausserhalb der Referenz-Session (breiter Spread).

Knock-out-Turbos (instrument "turbo", aus scalable-turbo) zusaetzlich BLOCK, wenn:
  - derivate_erlaubt nicht true ist
  - Typ und Richtung nicht passen (Call = long, Put = short)
  - die Knock-out-Schwelle nicht hinter dem Stop liegt oder naeher als
    ko_abstand_faktor (2) x Stop-Abstand, Hebel ueber max_hebel (20, hart 50)
  - die Knock-out-Schwelle naeher als ko_min_abstand_pct (1,5, hart 1,5) % am
    Basiswert liegt
  - der Produktkurs aelter als kurs_max_alter_min ist
Uhr, Fenster und Waehrung richten sich dann nach dem Basiswert.

Ausstieg (Verkauf) wird nie durch Tageslimits blockiert. Blockiert wird nur
ein Leerverkauf (mehr verkaufen als im Bestand) oder ein Formfehler
(zum Beispiel eine Stop-Order ohne Stop-Preis).
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402


def held(portfolio, symbol):
    return float(((portfolio or {}).get("bestand") or {}).get(symbol, {}).get("stueck", 0))


def day_stats(state, day):
    recs = B.today_records(state, day)
    # Eine Order zaehlt einmal, auch wenn sie erst "platziert" und spaeter "ausgefuehrt" gebucht wird.
    # Kaeufe, die mit "ticket.py fill" nachgetragen wurden, zaehlen mit.
    orders, seen = [], {}
    for r in recs:
        if r.get("status") in ("platziert", "ausgefuehrt") or (r.get("status") == "fill" and r.get("side") == "buy"):
            fp = r.get("fingerprint")
            if fp and fp in seen:
                orders[seen[fp]] = r
                continue
            if fp:
                seen[fp] = len(orders)
            orders.append(r)
    placed = [r for r in orders if r.get("side") == "buy"]
    realized = sum(r.get("ergebnis_eur", 0) for r in recs if r.get("status") == "geschlossen")
    losers = sum(1 for r in recs if r.get("status") == "geschlossen" and (r.get("ergebnis_eur") or 0) < 0)
    open_risk = sum(r.get("max_verlust_eur") or 0 for r in placed if not r.get("geschlossen"))
    fps = {r.get("fingerprint") for r in orders if r.get("fingerprint")}
    return {"trades": len(placed), "orders": len(orders), "realisiert": realized, "reserviert": 0.0,
            "verlusttrades": losers,
            "offenes_risiko": open_risk, "fingerprints": fps}


def spread_check(o, qty, limit, loss, cfg, prices, now, block, warn):
    """Spread aus einem frischen Geld/Brief-Kurs (Scalables get_security_quote) gegen den Verlust am Stop."""
    max_min = float(cfg.get("kurs_max_alter_min", 15))
    q = B.frischer_kurs(prices, str(o.get("symbol", "")).upper(), now, max_min)
    if q is None and o.get("geld") and o.get("produkt_zeit_utc"):
        q = B.frischer_kurs({"kurse": {"x": {"geld": o["geld"], "brief": o["brief"], "zeit_utc": o["produkt_zeit_utc"]}}},
                            "x", now, max_min)
    sp = B.spread(q) if q else None
    if sp is None:
        if str(cfg.get("modus")) == "live":
            msg = "Spread ungeprueft: kein frischer Geld/Brief-Kurs in trader/prices.json (get_security_quote)"
            (block if cfg.get("kurs_pflicht_live", True) else warn).append(msg)
        return
    brief = float(q["brief"])
    ueber = float(cfg.get("max_limit_ueber_brief_pct", 2))
    if q.get("waehrung", "EUR") == "EUR" and float(limit) > brief * (1 + ueber / 100.0) + 1e-9:
        block.append("Limit %s liegt mehr als %s %% ueber dem Brief %s: Ticket und Kurs passen nicht zusammen"
                     % (B.preis(limit), B.zahl(ueber, 0), B.preis(brief)))
    cost = qty * float(limit) * sp
    if loss:
        share = cost / loss * 100
        grenze = float(cfg.get("max_spread_anteil_pct", 25))
        if share > grenze + 1e-9:
            block.append("Spread %s (%s) frisst %s %% des Verlusts am Stop (Grenze max_spread_anteil_pct %s %%)"
                         % (B.pct(sp, 2), B.eur(cost), B.zahl(share, 0), B.zahl(grenze, 0)))
        elif share > grenze / 2:
            warn.append("Spread %s (%s) = %s %% des Verlusts am Stop" % (B.pct(sp, 2), B.eur(cost), B.zahl(share, 0)))


def max_hebel(cfg):
    return min(float(cfg.get("max_hebel", 20)), float(B.HEBEL_HART))


def ko_min_pct(cfg):
    return max(float(cfg.get("ko_min_abstand_pct", B.KO_ABSTAND_HART_PCT)), B.KO_ABSTAND_HART_PCT)


def gebuehren_grenze(cfg):
    return min(float(cfg.get("max_gebuehren_anteil_pct", 20)), float(B.GEBUEHREN_ANTEIL_HART_PCT))


def mindesteinsatz(fees, limit, stop, grenze_pct):
    """Volumen, ab dem die Gebuehren hoechstens grenze_pct % des Verlusts am Stop sind.
    Verlust = Volumen x f + Gebuehren mit f = (Limit - Stop) / Limit."""
    f = (float(limit) - float(stop)) / float(limit)
    p = grenze_pct / 100.0
    if f <= 0 or p <= 0:
        return None
    return fees * (1 - p) / (p * f)


def termin_sperre(now, cfg, termine):
    """Laeuft gerade eine Sperre vor/nach einem wichtigen Termin (trader/termine.json)? -> Text oder None.
    Termine: {"termine": [{"zeit": "2026-12-16 20:00", "name": "Fed-Zinsentscheid"}]}, Zeit in Berliner Zeit."""
    vor = B.TD(minutes=float(cfg.get("termin_sperre_vor_min", 30)))
    nach = B.TD(minutes=float(cfg.get("termin_sperre_nach_min", 15)))
    for t in (termine or {}).get("termine", []):
        try:
            z = B.berlin_to_utc(B.DT.strptime(str(t.get("zeit")), "%Y-%m-%d %H:%M"))
        except (TypeError, ValueError):
            continue
        if z - vor <= now <= z + nach:
            return "%s um %s Uhr: keine neuen Einstiege %d Min. davor bis %d Min. danach" % (
                t.get("name") or "Termin", B.fmt_berlin(z), vor.seconds // 60, nach.seconds // 60)
    return None


def turbo_check(o, cfg, now, block, warn):
    if not cfg.get("derivate_erlaubt"):
        block.append("Derivate sind aus (derivate_erlaubt in trader/config.json)")
    need = ("basiswert", "richtung", "typ", "knockout", "basis_einstieg", "basis_stop", "hebel", "produkt_zeit_utc")
    miss = [k for k in need if o.get(k) is None]
    if miss:
        block.append("Turbo-Ticket unvollstaendig (%s): mit scalable-turbo neu bauen" % ", ".join(miss))
        return
    r, typ = o["richtung"], str(o["typ"]).lower()
    if (r, typ) not in (("long", "call"), ("short", "put")):
        block.append("%s passt nicht zu %s (long = Call, short = Put)" % (typ, r))
    e, s, ko = float(o["basis_einstieg"]), float(o["basis_stop"]), float(o["knockout"])
    stop_ab = abs(e - s)
    hinter = (ko < s) if r == "long" else (ko > s)
    ko_ab = (e - ko) if r == "long" else (ko - e)
    faktor = float(cfg.get("ko_abstand_faktor", 2.0))
    if not hinter:
        block.append("Knock-out %s liegt nicht hinter dem Stop %s" % (B.zahl(ko), B.zahl(s)))
    elif stop_ab and ko_ab / stop_ab + 1e-9 < faktor:
        block.append("Knock-out nur %sx so weit weg wie der Stop (ko_abstand_faktor %s)"
                     % (B.zahl(ko_ab / stop_ab, 1), B.zahl(faktor, 1)))
    if e and ko_ab / e * 100 + 1e-9 < ko_min_pct(cfg):
        block.append("Knock-out nur %s %% vom Basiswert entfernt (mindestens %s %%, ko_min_abstand_pct, hart %s %%)"
                     % (B.zahl(ko_ab / e * 100, 2), B.zahl(ko_min_pct(cfg), 1), B.zahl(B.KO_ABSTAND_HART_PCT, 1)))
    if float(o["hebel"]) > max_hebel(cfg) + 1e-9:
        block.append("Hebel %s ueber max_hebel %s (harte Grenze %s, gilt auch auf Wunsch im Chat)"
                     % (B.zahl(o["hebel"], 1), B.zahl(max_hebel(cfg), 0), B.HEBEL_HART))
    max_min = float(cfg.get("kurs_max_alter_min", 15))
    if B.frischer_kurs({"kurse": {"x": {"zeit_utc": o["produkt_zeit_utc"]}}}, "x", now, max_min) is None:
        block.append("Turbo-Kurs aelter als %d Minuten: neu quotieren (get_security_quote) und scalable-turbo neu rechnen"
                     % max_min)
    warn.append("Knock-out bei %s %s: Totalverlust moeglich, auch ueber Nacht; glattstellen bis %s Uhr ist Pflicht"
                % (o["basiswert"], B.zahl(ko), o.get("glatt_bis")))
    warn.append("Emittentenrisiko %s" % (o.get("emittent") or "(Emittent unbekannt)"))


def check_order(o, cfg, portfolio, stats, now, prices=None, termine=None):
    block, warn = [], []
    sym = str(o.get("symbol", "")).upper()
    side = o.get("side")
    qty = o.get("stueck")
    venue = o.get("handelsplatz")
    if side not in ("buy", "sell"):
        block.append("side muss buy oder sell sein")
    if not isinstance(qty, int) or qty <= 0:
        block.append("stueck muss eine ganze Zahl > 0 sein (Scalable: ganze Stuecke im Orderhandel)")
    if venue not in B.HANDELSPLAETZE:
        block.append("Handelsplatz %r unbekannt (xetra, gettex, eix)" % venue)
    if o.get("ordertyp") not in ("market", "limit", "stop", "stop_limit"):
        block.append("Ordertyp %r gibt es bei Scalable nicht (market, limit, stop, stop_limit)" % o.get("ordertyp"))
    if block:
        return block, warn
    derivat = o.get("instrument") == "turbo" or o.get("art") == "derivat"
    if side == "sell":
        if qty > held(portfolio, sym) + 1e-9:
            block.append("Verkauf von %d Stueck, im Bestand %s: Leerverkauf gibt es hier nicht" % (qty, B.zahl(held(portfolio, sym), 0)))
        if o.get("ordertyp") in ("stop", "stop_limit"):
            try:
                sp_ok = float(o.get("stop_preis_eur")) > 0
            except (TypeError, ValueError):
                sp_ok = False
            if not sp_ok:
                block.append("Stop-Order ohne Stop-Preis (stop_preis_eur)")
        if o.get("ordertyp") == "stop_limit" and not o.get("limit_eur"):
            block.append("Stop-Limit-Order ohne Limit")
        ok, why = B.handelbar(sym, venue, now, derivat=derivat or B.ist_isin(sym))
        if not ok:
            warn.append(why)
        return block, warn
    if o.get("ordertyp") == "market" and not cfg.get("market_kauf_erlaubt"):
        block.append("Market-Kauf ist aus (market_kauf_erlaubt): Scalable fuellt bis 4 % ueber Brief, "
                     "der Verlust am Stop waere nicht begrenzt. Limit-Order nehmen")
        return block, warn
    bsym = str(B.basis(o)).upper()
    ref = B.referenz(bsym)
    gesperrt = [s.upper() for s in cfg.get("gesperrt", [])]
    for x in sorted({sym, bsym}):
        if x in gesperrt:
            block.append("%s steht auf der Sperrliste" % x)
    if o.get("instrument") == "turbo":
        turbo_check(o, cfg, now, block, warn)
    elif B.ist_isin(sym) or derivat:
        block.append("Derivat ohne Turbo-Angaben: nur Knock-outs aus scalable-turbo werden geprueft")
    ok, why = B.handelbar(bsym, venue, now, derivat=derivat)
    if not ok:
        block.append(why)
    day = B.session_day(now, ref)
    win = B.fenster(bsym, cfg)
    try:
        sess = B.session(day, ref)
    except B.BoersenFehler as e:
        sess = None
        block.append(str(e))
    if sess:
        start, end = B.zeit_utc(bsym, day, win["nicht_vor"]), B.zeit_utc(bsym, day, win["nicht_nach"])
        if not (start <= now <= end):
            block.append("Ausserhalb des Einstiegsfensters %s-%s Uhr" % (B.fmt_berlin(start), B.fmt_berlin(end)))
    elif not block:
        block.append("Heute keine Referenz-Session fuer %s" % bsym)
    limit = o.get("limit_eur") or o.get("einstieg_eur")
    if limit and o.get("ordertyp") == "market":
        limit = float(limit) * 1.04  # Scalables Schutzlimit: so schlecht kann ein Market-Kauf fuellen
    stop = o.get("stop_eur")
    if not limit:
        block.append("Kein Limit/Einstieg in EUR: Verlust am Stop nicht messbar")
        return block, warn
    volume = qty * float(limit)
    fees = B.roundtrip_gebuehr(venue, volume, cfg, bool(o.get("partner")))
    if stop is None or float(stop) >= float(limit):
        if cfg.get("stop_pflicht", True):
            block.append("Kein Stop unter dem Limit (stop_pflicht)")
        loss = None
    else:
        loss = qty * (float(limit) - float(stop)) + fees
        if loss > cfg["max_verlust_pro_trade_eur"] + 0.005:
            block.append("Verlust am Stop %s (inkl. %s Gebuehren) ueber max_verlust_pro_trade_eur %s"
                         % (B.eur(loss), B.eur(fees), B.eur(cfg["max_verlust_pro_trade_eur"])))
        ziel = o.get("ziel_eur")
        if ziel:
            rr = (qty * (float(ziel) - float(limit)) - fees) / loss
            if rr + 1e-9 < cfg["min_chance_risiko"]:
                block.append("Chance:Risiko netto %s unter %s" % (B.zahl(rr), B.zahl(cfg["min_chance_risiko"])))
        day_loss = -min(0.0, stats["realisiert"]) + stats["offenes_risiko"] + loss
        if day_loss > cfg["max_tagesverlust_eur"] + 0.005:
            block.append("Tagesrisiko %s (Verlust heute %s + offenes Risiko %s + dieses %s) ueber %s"
                         % (B.eur(day_loss), B.eur(-min(0.0, stats["realisiert"])), B.eur(stats["offenes_risiko"]),
                            B.eur(loss), B.eur(cfg["max_tagesverlust_eur"])))
        spread_check(o, qty, limit, loss, cfg, prices, now, block, warn)
        share = fees / loss * 100
        grenze = gebuehren_grenze(cfg)
        if share > grenze + 1e-9:
            mind = mindesteinsatz(fees, limit, stop, grenze)
            block.append("Gebuehren %s = %s %% des Verlusts am Stop (Grenze %s %%)%s"
                         % (B.eur(fees), B.zahl(share, 0), B.zahl(grenze, 0),
                            ": bei diesem Stop-Abstand lohnt sich der Trade erst ab etwa %s Einsatz" % B.eur(mind)
                            if mind else ""))
    if stats.get("verlusttrades", 0) >= int(cfg.get("max_verlusttrades_pro_tag", 2)):
        block.append("Tagesstopp: schon %d Verlusttrades heute (max_verlusttrades_pro_tag %d)"
                     % (stats["verlusttrades"], int(cfg.get("max_verlusttrades_pro_tag", 2))))
    spaet = cfg.get("einstieg_spaetestens_berlin")
    if spaet:
        grenze_utc = B.berlin_to_utc(B.DT.combine(B.berlin_day(now), B.parse_hhmm(spaet)))
        if now > grenze_utc:
            block.append("Nach %s Uhr keine neuen Einstiege (einstieg_spaetestens_berlin)" % spaet)
    sperre = termin_sperre(now, cfg, termine)
    if sperre:
        block.append(sperre)
    if B.modus(cfg) == "live" and portfolio and portfolio.get("cash_eur") is not None:
        konto = float(portfolio["cash_eur"]) + sum(float(p.get("wert_eur") or float(p.get("stueck") or 0) * float(p.get("einstand_eur") or 0))
                                                    for p in (portfolio.get("bestand") or {}).values())
        if konto < float(cfg.get("min_konto_live_eur", 50)) - 0.005:
            block.append("Konto %s unter min_konto_live_eur %s: die Gebuehren fressen jeden Trade, nur Papiermodus"
                         % (B.eur(konto), B.eur(cfg.get("min_konto_live_eur", 50))))
    if stats["trades"] >= cfg["max_trades_pro_tag"]:
        block.append("Schon %d Trades heute (max_trades_pro_tag %d)" % (stats["trades"], cfg["max_trades_pro_tag"]))
    if stats["orders"] >= cfg["max_orders_pro_tag"]:
        block.append("Schon %d Orders heute (max_orders_pro_tag)" % stats["orders"])
    if B.fingerprint(o) in stats["fingerprints"]:
        block.append("Diese Order wurde heute schon platziert (Duplikat)")
    cash = float((portfolio or {}).get("cash_eur", cfg["budget_eur"])) - stats.get("reserviert", 0.0)
    if volume + fees / 2 > cash * (1 - cfg["cash_puffer_pct"] / 100.0) + 0.005:
        block.append("Volumen %s ueber freiem Cash %s minus %s %% Puffer" % (B.eur(volume), B.eur(cash), cfg["cash_puffer_pct"]))
    if volume > cfg["max_order_eur"] + 0.005:
        block.append("Volumen %s ueber max_order_eur %s" % (B.eur(volume), B.eur(cfg["max_order_eur"])))
    if volume > cfg["budget_eur"] * cfg["max_position_pct"] / 100.0 + 0.005:
        block.append("Position %s ueber %s %% des Budgets" % (B.eur(volume), cfg["max_position_pct"]))
    if volume < cfg.get("min_order_eur", 0):
        warn.append("Volumen %s unter min_order_eur" % B.eur(volume))
    if B.waehrung(bsym) == "USD":
        warn.append("US-Titel: EUR-Preise aus Umrechnung, vor der Order mit Scalables Kurs abgleichen")
    if sess and not (sess[0] <= now < sess[1]):
        warn.append("Ausserhalb der Referenz-Session: Spreads an gettex/EIX sind dann breiter")
    if str(cfg.get("modus")) != "live":
        warn.append("Papiermodus: scalable-order bucht nur simuliert")
    return block, warn



def run(orders, cfg, portfolio, state, now, prices=None, termine=None):
    day = B.berlin_day(now).isoformat()
    stats = day_stats(state, day)
    out = []
    for o in orders:
        block, warn = check_order(o, cfg, portfolio, stats, now, prices, termine)
        v = "BLOCK" if block else "PASS"
        out.append({"symbol": o.get("symbol"), "side": o.get("side"), "stueck": o.get("stueck"),
                    "fingerprint": B.fingerprint(o), "urteil": v, "gruende": block, "warnungen": warn})
        if v == "PASS" and o.get("side") == "buy":
            stats["trades"] += 1
            stats["orders"] += 1
            lim, st = o.get("limit_eur"), o.get("stop_eur")
            if lim:
                stats["reserviert"] += o["stueck"] * lim + B.order_gebuehr(o["handelsplatz"], o["stueck"] * lim, cfg,
                                                                          bool(o.get("partner")))
            if lim and st:
                stats["offenes_risiko"] += o["stueck"] * (lim - st) + B.roundtrip_gebuehr(
                    o["handelsplatz"], o["stueck"] * lim, cfg, bool(o.get("partner")))
    return {"erstellt_von": "scalable-risiko", "datum": day, "zeit": B.fmt_berlin(now, True),
            "zeit_utc": now.isoformat() + "Z", "modus": B.modus(cfg), "urteile": out}


def say(doc):
    lines = []
    for i, v in enumerate(doc["urteile"], 1):
        lines.append("%d. %s %s %s %s: %s" % (i, v["urteil"], "KAUF" if v["side"] == "buy" else "VERKAUF",
                                              v["stueck"], v["symbol"], "; ".join(v["gruende"]) or "alle Pruefungen bestanden"))
        for w in v["warnungen"]:
            lines.append("   Hinweis: " + w)
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Risiko-Manager")
    p.add_argument("orders", nargs="?")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--now")
    p.add_argument("--no-write", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = a.trader_dir
    try:
        cfg = B.load_config(os.path.join(d, "config.json"))
        orders = (B.read_json(a.orders or os.path.join(d, "orders.json"), required=True) or {}).get("orders", [])
        if not orders:
            raise B.BoersenFehler("Keine Orders in trader/orders.json")
        now = B.parse_now(a.now) if a.no_write else B.tor_uhr(a.now)
        doc = run(orders, cfg, B.read_json(os.path.join(d, "portfolio.json")),
                  B.read_json(os.path.join(d, "state", "broker.json")), now,
                  B.read_json(os.path.join(d, "prices.json")), B.read_json(os.path.join(d, "termine.json")))
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if not a.no_write:
        B.write_json(os.path.join(d, "state", "risk.json"), doc)
    print(json.dumps(doc, indent=2, ensure_ascii=False) if a.json else say(doc))
    return 0 if all(v["urteil"] == "PASS" for v in doc["urteile"]) else 1


if __name__ == "__main__":
    sys.exit(main())
