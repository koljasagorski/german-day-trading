#!/usr/bin/env python3
"""Order-Tickets fuer Scalable Capital: zeigt, holt dein Ja, protokolliert. Spricht nie selbst mit Scalable.

    python3 ticket.py show                                   # alle Tickets, BEREIT oder nicht
    python3 ticket.py approve --index 1 --reply "ja"         # dein Ja, woertlich protokolliert
    python3 ticket.py approve --index 1 --reply "ja" --ja-zeit 2026-12-14T09:41:07Z   # live: Pflicht
    python3 ticket.py result --index 1 --status platziert --order-id ABC123
    python3 ticket.py fill --symbol SAP.DE --side buy --stueck 9 --kurs 245.40
    python3 ticket.py papier --index 1 --kurs 245.40          # Papiermodus: simulierte Ausfuehrung
    python3 ticket.py stop --symbol SAP.DE                   # Folge-Ticket: Stop-Loss-Verkauf
    python3 ticket.py flatten --symbol SAP.DE                # Verkaufsticket fuer den ganzen Bestand
    python3 ticket.py nachziehen --symbol SAP.DE             # neuer Stop-Loss auf Einstand (nach +1R)
    python3 ticket.py nachziehen --symbol SAP.DE --stop 101.50
    python3 ticket.py isin --index 1 --isin DE0007164600      # ISIN aus search_securities ins Ticket
    python3 ticket.py live --reply "ja, live handeln"        # Papier -> live, eigener protokollierter Schritt
    python3 ticket.py log

Ein Ticket ist BEREIT nur, wenn scalable-risiko genau diese Order (Fingerabdruck)
in den letzten 10 Minuten mit PASS bewertet hat; danach braucht es eine neue Pruefung.
Ein Ja gilt nur, wenn es mit "ja" beginnt und sonst nichts sagt, was nicht zur Order
passt. Es gilt 10 Minuten, nur fuer den PASS, zu dem es gegeben wurde, und nur im
Modus (Papier oder live), in dem es gegeben wurde. Im Modus live zaehlt ein Ja nur,
wenn es NACH dem gezeigten Ticket geschickt wurde (--ja-zeit, Zeitstempel der Nachricht). Die Uhr laesst sich hier nicht
pinnen. Danach fuehrt Claude den
Ablauf ueber Scalables MCP aus: preview_buy_order -> Kosten und Basisinformationen
zeigen -> submit_buy_order (Scalable fragt die Bestaetigung selbst noch einmal ab).

Dateien: trader/orders.json, trader/state/risk.json, trader/state/broker.json,
trader/portfolio.json, trader/journal.json (abgeschlossene Trades fuer scalable-steuer).
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

JA = ("ja", "yes")
# Woerter, die neben dem Ja stehen duerfen. Alles andere macht die Antwort ungueltig:
# lieber einmal zu oft nachfragen als eine Absage ("ja ne lass mal") als Ja buchen.
FUELL = {"bitte", "stueck", "stück", "st", "eur", "euro", "zu", "bei", "fuer", "für", "genau", "so", "die", "das",
         "den", "diese", "dieses", "order", "ticket", "mit", "und", "auf", "an", "ueber", "über", "ok", "okay",
         "machen", "ausfuehren", "ausführen", "abschicken", "gueltig", "gültig", "heute", "ziel", "x", "a"}
PREISWORT = {"limit", "stop", "stopp", "kurs", "preis"}  # nur zusammen mit einer passenden Zahl
KAUFWORT = {"kaufen", "kauf", "kaufe"}
VERKAUFWORT = {"verkaufen", "verkauf", "verkaufe", "glattstellen", "raus"}
SAMMEL = {"alle", "alles", "beide", "rest", "jede", "jeden", "sämtliche", "saemtliche", "all", "both"}
ZWEIFEL = {"nein", "nicht", "kein", "keine", "warte", "warten", "abbrechen", "stopp", "aber", "vielleicht",
           "später", "spaeter", "falls", "wenn", "erst", "moment", "doch", "eventuell", "no", "wait", "but"}
TYP = {"market": "Market", "limit": "Limit", "stop": "Stop (Stop-Market)", "stop_limit": "Stop-Limit"}


def plain(o):
    side = "KAUF" if o["side"] == "buy" else "VERKAUF"
    venue = B.HANDELSPLAETZE.get(o.get("handelsplatz"), {}).get("name", o.get("handelsplatz"))
    typ = o.get("ordertyp", "market")
    if typ == "limit":
        how = "Limit %s" % B.preis(o.get("limit_eur"))
    elif typ == "stop":
        how = "Stop %s" % B.preis(o.get("stop_preis_eur") or o.get("stop_eur"))
    elif typ == "stop_limit":
        how = "Stop %s, Limit %s" % (B.preis(o.get("stop_preis_eur")), B.preis(o.get("limit_eur")))
    else:
        how = "Market" + (" (Scalable setzt beim Kauf ein Schutzlimit 4 % ueber Brief)" if o["side"] == "buy" else "")
    what = o["symbol"]
    if o.get("instrument") == "turbo":
        what += " (Turbo %s auf %s, KO %s, %s)" % (str(o.get("typ", "")).upper(), o.get("basiswert"),
                                                 B.zahl(o.get("knockout")), o.get("emittent") or "?")
    return "%s %d %s, %s, %s, gueltig %s" % (side, o["stueck"], what, how, venue, o.get("gueltig", "heute"))


def numbers(o):
    out = {float(o["stueck"])}
    for k in ("limit_eur", "stop_eur", "stop_preis_eur", "ziel_eur"):
        if o.get(k) is not None:
            out.add(round(float(o[k]), 2))
    return out


def parse_yes(reply, order, other_symbols=()):
    """Ist die Antwort ein ausdrueckliches Ja fuer GENAU diese Order? -> (ok, grund)"""
    raw = (reply or "").strip()
    if not raw:
        return False, "Antwort ist leer"
    if "?" in raw:
        return False, "Antwort ist eine Frage, kein Ja"
    words = re.findall(r"[a-zäöüß']+", raw.lower())
    if not words or words[0] not in JA:
        return False, "Nur eine Antwort, die mit \"ja\" beginnt, zaehlt (nicht ok, passt, mach)"
    if SAMMEL & set(words):
        return False, "Ein Ja gilt fuer genau eine Order, nicht fuer mehrere"
    if ZWEIFEL & set(words[1:]):
        return False, "Die Antwort enthaelt eine Bedingung oder einen Zweifel; bitte neu fragen"
    sym = order["symbol"].upper()
    tokens = set(re.findall(r"[A-Z][A-Z0-9]{1,11}(?:\.[A-Z]{1,2})?", raw.upper()))
    named = tokens & ({s.upper() for s in other_symbols} - {sym})
    if named:
        return False, "Die Antwort nennt %s, diese Order ist fuer %s" % (", ".join(sorted(named)), sym)
    # Namen dieser Order (Symbol, ISIN, Basiswert) herausnehmen, dann muss der Rest passen
    rest = raw
    for name in sorted({str(order.get(k)) for k in ("symbol", "isin", "basiswert") if order.get(k)}, key=len, reverse=True):
        rest = re.sub(re.escape(name), " ", rest, flags=re.I)
    erlaubt = FUELL | PREISWORT | (KAUFWORT if order["side"] == "buy" else VERKAUFWORT)
    for k in ("handelsplatz", "typ", "richtung", "instrument"):
        if order.get(k):
            erlaubt.add(str(order[k]).lower())
    rest_words = re.findall(r"[a-zäöüß']+", rest.lower())[1:]
    fremd = [w for w in rest_words if w not in erlaubt]
    if fremd:
        return False, "Die Antwort sagt mehr als Ja (\"%s\"); bitte nur mit \"ja\" antworten oder neu fragen" % " ".join(fremd)
    nums = []
    for n in re.findall(r"\d+(?:[.,]\d+)?", rest):
        nums.append(float(n.replace(".", "").replace(",", ".")) if "," in n else float(n))
    if PREISWORT & set(rest_words) and not nums:
        return False, "\"%s\" ohne Zahl ist kein klares Ja; bitte neu fragen" % " ".join(sorted(PREISWORT & set(rest_words)))
    if nums:
        want = numbers(order)
        wrong = [n for n in nums if not any(abs(n - w) < 0.005 for w in want)]
        if wrong:
            nums = wrong
            return False, "Die Antwort nennt %s, die Order lautet: %s" % (", ".join(B.zahl(n) for n in nums), plain(order))
    return True, "ausdrueckliches Ja fuer: %s" % plain(order)


def load(d):
    orders = (B.read_json(os.path.join(d, "orders.json"), {}) or {}).get("orders", [])
    risk = B.read_json(os.path.join(d, "state", "risk.json"), {}) or {}
    state = B.read_json(os.path.join(d, "state", "broker.json"), {"log": []}) or {"log": []}
    return orders, risk, state


FRISCH_MIN = 10  # so alt darf ein PASS beim Ja und bei der Ausfuehrung hoechstens sein


def risk_fresh(risk, now):
    t = risk.get("zeit_utc")
    if not t:
        return False
    age = now - B._ts(t)
    return B.TD(0) <= age <= B.TD(minutes=FRISCH_MIN)


def utc_iso(now):
    return now.replace(microsecond=0).isoformat() + "Z"


def ja_gueltig(rec, risk, cfg, now):
    """Gilt dieses protokollierte Ja noch? -> (ok, grund). Ein Ja haengt an dem PASS, zu dem es
    gegeben wurde, am Modus und verfaellt nach FRISCH_MIN Minuten."""
    if not rec or rec.get("status") != "freigegeben":
        return False, "kein protokolliertes Ja"
    if rec.get("modus") != B.modus(cfg):
        return False, "das Ja wurde im Modus %s gegeben, jetzt ist %s" % (rec.get("modus") or "?", B.modus(cfg))
    if not rec.get("pass_zeit_utc") or rec.get("pass_zeit_utc") != risk.get("zeit_utc"):
        return False, "das Ja gehoert zu einer frueheren Risikopruefung"
    if risk.get("modus") != B.modus(cfg):
        return False, "die Risikopruefung lief im Modus %s, jetzt ist %s" % (risk.get("modus") or "?", B.modus(cfg))
    try:
        age = now - B._ts(rec.get("zeit_utc"))
    except (TypeError, ValueError):
        return False, "das Ja hat keinen Zeitstempel"
    if not (B.TD(0) <= age <= B.TD(minutes=FRISCH_MIN)):
        return False, "das Ja ist aelter als %d Minuten" % FRISCH_MIN
    return True, ""


def status_of(o, risk, state, day, now=None, cfg=None):
    fp = B.fingerprint(o)
    verdict = None
    if risk.get("datum") == day:
        for v in risk.get("urteile", []):
            if v.get("fingerprint") == fp:
                verdict = v
    recs = [r for r in B.today_records(state, day) if r.get("fingerprint") == fp and r.get("status") != "gezeigt"]
    last = recs[-1]["status"] if recs else None
    if last in ("platziert", "ausgefuehrt"):
        return "ERLEDIGT (%s)" % last, verdict
    if not verdict:
        return "NICHT GEPRUEFT (erst scalable-risiko laufen lassen)", verdict
    if verdict["urteil"] != "PASS":
        return "BLOCKIERT: " + "; ".join(verdict["gruende"]), verdict
    if now is not None and not risk_fresh(risk, now):
        return "VERALTET (PASS aelter als %d Minuten: scalable-risiko neu laufen lassen)" % FRISCH_MIN, verdict
    if cfg is not None and risk.get("modus") != B.modus(cfg):
        return "VERALTET (Modus seit der Risikopruefung geaendert: scalable-risiko neu laufen lassen)", verdict
    if last == "freigegeben":
        ok, why = ja_gueltig(recs[-1], risk, cfg, now) if (cfg is not None and now is not None) else (True, "")
        if ok:
            return "FREIGEGEBEN (jetzt ueber Scalable ausfuehren)" if B.modus(cfg or {}) == "live" \
                else "FREIGEGEBEN (Papiermodus: mit ticket.py papier simulieren, keine echte Order)", verdict
        return "BEREIT (wartet auf ein neues Ja: %s)" % why, verdict
    return "BEREIT (wartet auf dein Ja)", verdict


def ja_nach_ticket(o, risk, state, day, cfg, ja_zeit):
    """Kam das Ja NACH dem gezeigten Ticket? -> (ok, grund oder ""). Am 14.12.2026 kam das "ja" dreimal
    2-4 Sekunden vor der Order-Uebersicht: so ein Ja bestaetigt nichts, was der Nutzer gelesen hat.
    Im Modus live ist --ja-zeit Pflicht (Zeitstempel der Nachricht des Nutzers)."""
    live = B.modus(cfg) == "live"
    if not ja_zeit:
        if live:
            return False, "im Modus live fehlt --ja-zeit (Zeitstempel der Ja-Nachricht des Nutzers)"
        return True, ""
    fp = B.fingerprint(o)
    shown = [r for r in B.today_records(state, day) if r.get("fingerprint") == fp and r.get("status") == "gezeigt"
             and r.get("pass_zeit_utc") == risk.get("zeit_utc")]
    if not shown:
        return False, "das Ticket wurde zu dieser Risikopruefung noch nicht gezeigt (erst ticket.py show)"
    try:
        ja = B._ts(ja_zeit)
    except (TypeError, ValueError):
        return False, "--ja-zeit %r ist kein Zeitstempel" % ja_zeit
    zeigt = B._ts(shown[-1]["zeit_utc"])
    if ja <= zeigt:
        return False, ("das Ja (%s UTC) kam vor oder mit dem Ticket (%s UTC): Ticket lesen lassen und neu fragen"
                       % (ja.strftime("%H:%M:%S"), zeigt.strftime("%H:%M:%S")))
    return True, ""


def live_bestaetigt(state):
    """Hat der Nutzer den Live-Modus mit ticket.py live freigegeben (und nicht nur jemand die Config geaendert)?"""
    return any(r.get("status") == "live_freigegeben" for r in (state or {}).get("log", []))


def freigegeben_live(d, side=None, now=None):
    """Tickets, fuer die genau jetzt eine echte Order zu Scalable darf. Nur echte Uhr.
    Benutzt der Hook order_tor.py."""
    now = now or B.now_utc()
    cfg = B.load_config(os.path.join(d, "config.json"))
    if B.modus(cfg) != "live":
        return [], "Papiermodus: keine echte Order (trader/config.json \"modus\")"
    orders, risk, state = load(d)
    day = B.berlin_day(now).isoformat()
    ok = [o for o in orders if (side is None or o.get("side") == side)
          and status_of(o, risk, state, day, now, cfg)[0].startswith("FREIGEGEBEN (jetzt")]
    return ok, "" if ok else "kein Ticket ist FREIGEGEBEN (frisches PASS und frisches Ja fuer genau diese Order fehlen)"


def mcp_steps(o, cfg):
    sell = o["side"] == "sell"
    pre, sub = ("preview_sell_order", "submit_sell_order") if sell else ("preview_buy_order", "submit_buy_order")
    steps = ["search_securities \"%s\" -> ISIN und Name muessen zum Ticket passen%s; weicht etwas ab, stoppen"
             % (o["symbol"], " (%s)" % o["isin"] if o.get("isin") else ""),
             "get_portfolio_overview -> Cash und Bestand mit trader/portfolio.json abgleichen; weicht es ab, stoppen "
             "und zuerst mit ticket.py fill nachbuchen",
             "list_order_venues -> pruefen, dass %s fuer dieses Wertpapier und Depot freigeschaltet ist; sonst stoppen"
             % o.get("handelsplatz"),
             "get_security_quote -> aktuellen EUR-Kurs, Geld und Brief am Handelsplatz %s mit dem Ticket vergleichen "
             "und nach trader/prices.json schreiben (scalable-risiko prueft damit den Spread)" % o.get("handelsplatz"),
             "%s mit ISIN, %d Stueck, %s, Handelsplatz %s -> Kosten, Basisinformationsblatt und Warnungen zeigen"
             % (pre, o["stueck"], TYP.get(o.get("ordertyp"), o.get("ordertyp")), o.get("handelsplatz")),
             "%s erst nach deinem Ja und Scalables eigener Bestaetigung" % sub]
    if o.get("instrument") == "turbo" and not sell:
        steps[2:2] = ["Basisinformationsblatt des Turbos: Typ %s, Knock-out %s, Bezugsverhaeltnis %s und Emittent %s "
                      "mit dem Ticket abgleichen; weicht etwas ab, stoppen"
                      % (str(o.get("typ")).upper(), B.zahl(o.get("knockout")), B.zahl(o.get("bezugsverhaeltnis"), 3),
                         o.get("emittent") or "?"),
                      "Scalable prueft Derivate-Freischaltung und Angemessenheit selbst; lehnt die Vorschau ab, stoppen. "
                      "Ob Derivate-Orders ueber den MCP gehen, zeigt erst preview_buy_order"]
    if not sell:
        steps.append("Gueltigkeit: wenn die Vorschau es anbietet, nur heute. Sonst gilt ein Limit bis zu 360 Tage: "
                     "nicht ausgefuehrt bis %s Uhr -> cancel_order" % (o.get("glatt_bis") or "zur Glattstellzeit"))
    if not sell and o.get("stop_eur"):
        steps.append("nach der Ausfuehrung: ticket.py stop --symbol %s -> Stop-Loss-Verkauf %s (eigenes Ja)"
                     % (o["symbol"], B.preis(o["stop_eur"])))
        if o.get("ziel_eur"):
            if o.get("instrument") == "turbo":
                steps.append("scalable-alarme add --from-plan (Alarme auf den Basiswert %s) und create_price_alert "
                             "fuer %s bei %s" % (o["basiswert"], o["basiswert"], B.zahl(o.get("basis_ziel"))))
            else:
                steps.append("create_price_alert fuer das Ziel %s und scalable-alarme fuer %s Uhr"
                             % (B.eur(o["ziel_eur"]), o.get("glatt_bis")))
    if str(cfg.get("modus")) != "live":
        steps = ["PAPIERMODUS: keine echte Order. Nach dem Ja: ticket.py papier --index N --kurs PREIS"]
    return steps


def render(i, o, st, verdict, cfg):
    lines = ["Ticket %d: %s" % (i, plain(o))]
    isin = o.get("isin") or (o["symbol"] if B.ist_isin(o["symbol"]) else None)
    lines.append("  Wertpapier: %s%s" % (isin or "ISIN FEHLT (search_securities, dann ticket.py isin --index %d --isin ...)" % i,
                                        ", " + str(o["name"]) if o.get("name") else ""))
    if o["side"] == "buy":
        if o.get("stop_eur"):
            lines.append("  Stop-Loss danach %s, Ziel %s, glatt bis %s Uhr" % (
                B.preis(o["stop_eur"]), B.preis(o.get("ziel_eur")), o.get("glatt_bis")))
            if o.get("instrument") == "turbo":
                lines.append("  Basiswert %s %s: Stop %s, Ziel %s; Hebel %s, Knock-out %sx so weit weg wie der Stop" % (
                    o["basiswert"], str(o.get("richtung", "")).upper(), B.zahl(o.get("basis_stop")),
                    B.zahl(o.get("basis_ziel")), B.zahl(o.get("hebel"), 1), B.zahl(o.get("ko_faktor"), 1)))
        if o.get("max_verlust_eur") is not None:
            lines.append("  Max-Verlust am Stop ca. %s inkl. %s Gebuehren (kann bei Kursluecken schlechter fuellen)"
                         % (B.eur(o["max_verlust_eur"]), B.eur(o.get("gebuehren_eur"))))
    lines.append("  Status: %s" % st)
    for w in (verdict or {}).get("warnungen", []):
        lines.append("  Hinweis: %s" % w)
    if st.startswith(("BEREIT", "FREIGEGEBEN")):
        for n, s in enumerate(mcp_steps(o, cfg), 1):
            lines.append("  %d) %s" % (n, s))
    return "\n".join(lines)


def log(state, now, **rec):
    rec.update(datum=B.berlin_day(now).isoformat(), zeit=B.fmt_berlin(now, True), zeit_utc=utc_iso(now))
    state.setdefault("log", []).append(rec)
    return rec


def apply_fill(d, cfg, symbol, side, qty, price, venue, now, art="aktie", state=None, risiko=None, extra=None):
    """Bucht eine Ausfuehrung in portfolio.json; ein Verkauf schreibt den Trade ins Journal.
    risiko: geplanter Max-Verlust des Kaufs in EUR; das Journal rechnet damit in R."""
    pf = B.read_json(os.path.join(d, "portfolio.json")) or {"cash_eur": cfg["budget_eur"], "bestand": {}}
    pf.setdefault("bestand", {})
    pos = pf["bestand"].get(symbol, {"stueck": 0, "einstand_eur": 0.0, "kaufgebuehren_eur": 0.0})
    if side == "buy" and extra:
        pos.update({k: v for k, v in extra.items() if v is not None})
    fee = B.order_gebuehr(venue, qty * price, cfg, bool(pos.get("partner")))
    result = None
    if side == "buy":
        total = pos["stueck"] * pos["einstand_eur"] + qty * price
        pos["stueck"] += qty
        pos["einstand_eur"] = round(total / pos["stueck"], 4)
        pos["kaufgebuehren_eur"] = round(pos.get("kaufgebuehren_eur", 0) + fee, 2)
        pos["art"] = art
        pos.pop("stop_eur", None)
        pos.pop("stop_start_eur", None)
        if risiko:
            pos["risiko_eur"] = round(pos.get("risiko_eur", 0) + float(risiko), 2)
        pf["cash_eur"] = round(pf["cash_eur"] - qty * price - fee, 2)
        pf["bestand"][symbol] = pos
    else:
        if qty > pos["stueck"]:
            raise B.BoersenFehler("Verkauf %d > Bestand %d" % (qty, pos["stueck"]))
        share = qty / float(pos["stueck"])
        buy_fee = round(pos.get("kaufgebuehren_eur", 0) * share, 2)
        risk_share = round(pos.get("risiko_eur", 0) * share, 2) if pos.get("risiko_eur") else None
        if risk_share:
            pos["risiko_eur"] = round(pos["risiko_eur"] - risk_share, 2)
        result = round(qty * (price - pos["einstand_eur"]) - fee - buy_fee, 2)
        pos["stueck"] -= qty
        pos["kaufgebuehren_eur"] = round(pos.get("kaufgebuehren_eur", 0) - buy_fee, 2)
        pf["cash_eur"] = round(pf["cash_eur"] + qty * price - fee, 2)
        if pos["stueck"] == 0:
            pf["bestand"].pop(symbol, None)
        else:
            pf["bestand"][symbol] = pos
        jpath = os.path.join(d, "journal.json")
        journal = B.read_json(jpath, {"trades": []})
        journal["trades"].append({"datum": B.berlin_day(now).isoformat(), "symbol": symbol, "art": pos.get("art", art),
                                  "stueck": qty, "kauf_eur": pos["einstand_eur"], "verkauf_eur": price,
                                  "gebuehren_eur": round(fee + buy_fee, 2), "ergebnis_eur": result,
                                  "risiko_eur": risk_share, "modus": "live" if cfg.get("modus") == "live" else "papier"})
        B.write_json(jpath, journal)
    B.write_json(os.path.join(d, "portfolio.json"), pf)
    return fee, result, pf


def main(argv=None):
    p = argparse.ArgumentParser(description="Order-Tickets fuer Scalable Capital")
    p.add_argument("cmd", choices=["show", "approve", "result", "fill", "papier", "stop", "flatten", "nachziehen", "isin", "live", "log"])
    p.add_argument("--index", type=int)
    p.add_argument("--reply")
    p.add_argument("--ja-zeit", help="approve: wann der Nutzer sein Ja geschickt hat (UTC, ISO), im Modus live Pflicht")
    p.add_argument("--status", choices=["platziert", "ausgefuehrt", "fehlgeschlagen", "storniert"])
    p.add_argument("--order-id")
    p.add_argument("--symbol")
    p.add_argument("--side", choices=["buy", "sell"])
    p.add_argument("--stueck", type=int)
    p.add_argument("--kurs", type=float)
    p.add_argument("--stop", type=float, help="nachziehen: neuer Stop in EUR (Standard: Einstand inkl. Gebuehren)")
    p.add_argument("--handelsplatz")
    p.add_argument("--isin", help="isin: ISIN aus search_securities fuer das Ticket")
    p.add_argument("--name", help="isin: Name des Wertpapiers laut Scalable")
    p.add_argument("--art", default="aktie", choices=["aktie", "etf", "derivat", "sonstige"])
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = a.trader_dir
    try:
        now = B.tor_uhr(a.now)
        day = B.berlin_day(now).isoformat()
        cfg = B.load_config(os.path.join(d, "config.json"))
        orders, risk, state = load(d)
        spath = os.path.join(d, "state", "broker.json")

        def pick():
            if not a.index or not (1 <= a.index <= len(orders)):
                raise B.BoersenFehler("--index 1..%d angeben" % len(orders))
            return orders[a.index - 1]

        if a.cmd == "show":
            if not orders:
                print("Keine Tickets in trader/orders.json")
                return 1
            out = []
            gezeigt = False
            for i, o in enumerate(orders, 1):
                st, v = status_of(o, risk, state, day, now, cfg)
                if st.startswith("BEREIT"):
                    # Ab jetzt zaehlt ein Ja; eines, das vorher geschrieben wurde, nicht (ticket.py approve --ja-zeit)
                    log(state, now, symbol=o["symbol"], side=o["side"], stueck=o["stueck"], fingerprint=B.fingerprint(o),
                        status="gezeigt", pass_zeit_utc=risk.get("zeit_utc"), modus=B.modus(cfg))
                    gezeigt = True
                out.append({"index": i, "order": o, "status": st, "fingerprint": B.fingerprint(o),
                            "klartext": plain(o), "mcp_ablauf": mcp_steps(o, cfg)})
                if not a.json:
                    print(render(i, o, st, v, cfg))
            if gezeigt:
                B.write_json(spath, state)
            if a.json:
                print(json.dumps(out, indent=2, ensure_ascii=False))
            print("Modus: %s. %s" % ("LIVE" if cfg.get("modus") == "live" else "Papier", B.HINWEIS))
            if B.modus(cfg) == "live" and not live_bestaetigt(state):
                print("ACHTUNG: Modus live steht in der Config, wurde aber nie mit \"ja, live handeln\" freigegeben "
                      "(ticket.py live). Bis dahin gibt es kein Ja und keine Order.")
            return 0
        if a.cmd == "approve":
            o = pick()
            st, _ = status_of(o, risk, state, day, now, cfg)
            if not st.startswith("BEREIT"):
                raise B.BoersenFehler("Ticket %d ist nicht bereit: %s" % (a.index, st))
            if B.modus(cfg) == "live" and not live_bestaetigt(state):
                raise B.BoersenFehler("Modus live steht in der Config, ist aber nicht freigegeben: der Nutzer muss "
                                      "woertlich \"ja, live handeln\" antworten (ticket.py live --reply ...)")
            if B.modus(cfg) == "live" and not (o.get("isin") or B.ist_isin(o["symbol"])):
                raise B.BoersenFehler("Ticket %d hat keine ISIN: erst search_securities, dann ticket.py isin --index %d "
                                      "--isin ..., dann scalable-risiko neu. Das Ja gilt fuer genau ein Wertpapier"
                                      % (a.index, a.index))
            others = [x["symbol"] for x in orders] + [x["isin"] for x in orders if x.get("isin")]
            ok, why = parse_yes(a.reply, o, [x for x in others if x not in (o["symbol"], o.get("isin"))] + [o["symbol"]])
            if ok:
                ok, why2 = ja_nach_ticket(o, risk, state, day, cfg, a.ja_zeit)
                why = why2 or why
            log(state, now, symbol=o["symbol"], side=o["side"], stueck=o["stueck"], fingerprint=B.fingerprint(o),
                status="freigegeben" if ok else "abgelehnt", antwort=a.reply, grund=why, modus=B.modus(cfg),
                pass_zeit_utc=risk.get("zeit_utc"))
            B.write_json(spath, state)
            print(("FREIGEGEBEN: " if ok else "KEIN JA: ") + why)
            return 0 if ok else 1
        if a.cmd in ("result", "papier"):
            o = pick()
            fp = B.fingerprint(o)
            recs = [r for r in B.today_records(state, day) if r.get("fingerprint") == fp and r.get("status") != "gezeigt"]
            ja = next((r for r in reversed(recs) if r["status"] in ("freigegeben", "abgelehnt")), None)
            if not ja or ja["status"] != "freigegeben" or not recs or recs[-1]["status"] not in ("freigegeben", "platziert"):
                raise B.BoersenFehler("Ticket %d hat heute kein protokolliertes Ja" % a.index)
            if a.cmd == "papier":
                if cfg.get("modus") == "live":
                    raise B.BoersenFehler("modus ist live: papier gibt es nur im Papiermodus")
                if a.kurs is None:
                    raise B.BoersenFehler("papier braucht --kurs")
                if not risk_fresh(risk, now):
                    raise B.BoersenFehler("Risikopruefung aelter als %d Minuten: scalable-risiko neu laufen lassen" % FRISCH_MIN)
                ok, why = ja_gueltig(recs[-1], risk, cfg, now)
                if not ok:
                    raise B.BoersenFehler("Ticket %d braucht ein neues Ja: %s" % (a.index, why))
                status, qty, price = "ausgefuehrt", o["stueck"], a.kurs
            else:
                # result bucht nur, was bei Scalable schon passiert ist. Darum hier keine Frist:
                # eine Limit-Order darf spaeter fuellen und muss trotzdem in die Tageslimits.
                if not a.status:
                    raise B.BoersenFehler("result braucht --status")
                if B.modus(cfg) != "live" or ja.get("modus") != "live":
                    raise B.BoersenFehler("result bucht echte Orders: das Ja fuer Ticket %d wurde im Papiermodus gegeben "
                                          "(Papier: ticket.py papier)" % a.index)
                status, qty, price = a.status, a.stueck, a.kurs
            rec = log(state, now, symbol=o["symbol"], side=o["side"], stueck=o["stueck"], fingerprint=fp,
                      status=status, order_id=a.order_id or ("PAPIER" if a.cmd == "papier" else None),
                      max_verlust_eur=o.get("max_verlust_eur"))
            if status == "ausgefuehrt" and qty and price:
                extra = {k: o.get(k) for k in ("instrument", "partner", "basiswert", "richtung", "knockout", "emittent", "hebel")}
                extra["handelsplatz"] = o["handelsplatz"]
                fee, res, _ = apply_fill(d, cfg, o["symbol"], o["side"], qty, price, o["handelsplatz"], now,
                                         o.get("art") or a.art,
                                         risiko=o.get("max_verlust_eur") if o["side"] == "buy" else None, extra=extra)
                rec.update(ausgefuehrt_stueck=qty, ausgefuehrt_kurs=price, gebuehr_eur=fee)
                if res is not None:
                    log(state, now, symbol=o["symbol"], side="sell", status="geschlossen", ergebnis_eur=res)
            B.write_json(spath, state)
            print("%s: %s" % (status.upper(), plain(o)))
            return 0
        if a.cmd == "fill":
            if not (a.symbol and a.side and a.stueck and a.kurs is not None):
                raise B.BoersenFehler("fill braucht --symbol --side --stueck --kurs")
            sym = a.symbol.upper()
            held_pos = ((B.read_json(os.path.join(d, "portfolio.json"), {}) or {}).get("bestand") or {}).get(sym) or {}
            venue = a.handelsplatz or held_pos.get("handelsplatz") or B.venue_for(sym, cfg)
            fee, res, _ = apply_fill(d, cfg, sym, a.side, a.stueck, a.kurs, venue, now, held_pos.get("art") or a.art)
            plan = next((o for o in orders if o["symbol"].upper() == sym and o["side"] == "buy"), {}) if a.side == "buy" else {}
            log(state, now, symbol=sym, side=a.side, stueck=a.stueck, status="fill", kurs=a.kurs, gebuehr_eur=fee,
                max_verlust_eur=plan.get("max_verlust_eur"))
            if res is not None:
                for r in B.today_records(state, day):
                    if r.get("symbol") == sym and r.get("side") == "buy":
                        r["geschlossen"] = True
                log(state, now, symbol=sym, side="sell", status="geschlossen", ergebnis_eur=res)
            B.write_json(spath, state)
            print("Gebucht: %s %d %s zu %s (Gebuehr %s)%s" % (
                "Kauf" if a.side == "buy" else "Verkauf", a.stueck, sym, B.eur(a.kurs), B.eur(fee),
                "" if res is None else ", Ergebnis %s nach Gebuehren, vor Steuern" % B.eur(res)))
            return 0
        if a.cmd in ("stop", "flatten", "nachziehen"):
            if not a.symbol:
                raise B.BoersenFehler("--symbol angeben")
            sym = a.symbol.upper()
            pf = B.read_json(os.path.join(d, "portfolio.json"), {}) or {}
            pos = (pf.get("bestand") or {}).get(sym)
            if not pos:
                raise B.BoersenFehler("Kein Bestand in %s" % sym)
            plan_order = next((o for o in orders if o["symbol"] == sym and o["side"] == "buy"), {})
            venue = a.handelsplatz or plan_order.get("handelsplatz") or pos.get("handelsplatz") or B.venue_for(sym, cfg)
            same = {k: pos.get(k) for k in ("art", "partner", "instrument", "basiswert") if pos.get(k) is not None}
            if a.cmd == "nachziehen":
                qty = int(pos["stueck"])
                if a.stop is not None:
                    stop = round(a.stop, 2)
                else:
                    # Einstand: Kaufkurs plus Kauf- und Verkaufsgebuehr je Stueck, aufgerundet auf den Cent
                    sell_fee = B.ordergebuehr(venue, qty * pos["einstand_eur"], cfg.get("preismodell"), cfg.get("gebuehren"))
                    per = pos["einstand_eur"] + (pos.get("kaufgebuehren_eur", 0) + sell_fee) / qty
                    stop = int(per * 100 + 0.999999) / 100.0
                old = pos.get("stop_eur") or plan_order.get("stop_eur")
                if old is not None and stop <= float(old):
                    raise B.BoersenFehler("Neuer Stop %s liegt nicht ueber dem alten %s: nachziehen heisst nur nach oben"
                                          % (B.preis(stop), B.preis(old)))
                prices = B.read_json(os.path.join(d, "prices.json"), {}) or {}
                q = B.frischer_kurs(prices, sym, now, float(cfg.get("kurs_max_alter_min", 15)))
                if q and q.get("waehrung") == "EUR" and stop >= float(q.get("geld") or q["kurs"]):
                    raise B.BoersenFehler("Neuer Stop %s liegt nicht unter dem Kurs %s: die Stop-Order wuerde sofort ausloesen"
                                          % (B.eur(stop), B.eur(float(q.get("geld") or q["kurs"]))))
                new = {"symbol": sym, "side": "sell", "stueck": qty, "ordertyp": "stop",
                       "stop_preis_eur": stop, "limit_eur": None, "stop_eur": None, "handelsplatz": venue,
                       "gueltig": "heute",
                       "zweck": "Stop nachziehen (vorher den alten Stop-Loss bei Scalable mit cancel_order loeschen)", **same}
                apath = os.path.join(d, "alerts.json")
                alerts = B.read_json(apath, {}) or {}
                for r in alerts.get("alarme", []):
                    if r.get("symbol") == sym and r.get("typ") == "stop":
                        r["wert"] = stop
                if alerts:
                    B.write_json(apath, alerts)
                if old is not None:
                    pos.setdefault("stop_start_eur", float(old))
                pos["stop_eur"] = stop
                B.write_json(os.path.join(d, "portfolio.json"), pf)
                B.write_json(os.path.join(d, "orders.json"), {"erstellt_von": "scalable-order", "orders": [new]})
                print("Neues Ticket in trader/orders.json: %s (%s). Jetzt scalable-risiko, dann show."
                      % (plain(new), new["zweck"]))
                return 0
            if a.cmd == "stop":
                stop = pos.get("stop_eur") or plan_order.get("stop_eur")
                if not stop:
                    raise B.BoersenFehler("Kein Stop im Kauf-Ticket fuer %s" % sym)
                pos["stop_eur"] = stop
                pos.setdefault("stop_start_eur", stop)
                B.write_json(os.path.join(d, "portfolio.json"), pf)
                new = {"symbol": sym, "side": "sell", "stueck": int(pos["stueck"]), "ordertyp": "stop",
                       "stop_preis_eur": stop, "limit_eur": None, "stop_eur": None, "handelsplatz": venue,
                       "gueltig": "heute", "zweck": "Stop-Loss", **same}
            else:
                new = {"symbol": sym, "side": "sell", "stueck": int(pos["stueck"]), "ordertyp": "market",
                       "limit_eur": None, "stop_eur": None, "handelsplatz": venue, "gueltig": "heute",
                       "zweck": "Glattstellen (vorher offenen Stop-Loss bei Scalable mit cancel_order loeschen)", **same}
            B.write_json(os.path.join(d, "orders.json"), {"erstellt_von": "scalable-order", "orders": [new]})
            print("Neues Ticket in trader/orders.json: %s (%s). Jetzt scalable-risiko, dann show." % (plain(new), new["zweck"]))
            return 0
        if a.cmd == "isin":
            o = pick()
            if not B.ist_isin(a.isin):
                raise B.BoersenFehler("--isin braucht eine ISIN (12 Zeichen), nicht %r" % a.isin)
            o["isin"] = a.isin.upper()
            if a.name:
                o["name"] = a.name
            doc = B.read_json(os.path.join(d, "orders.json"), {}) or {}
            doc["orders"] = orders
            B.write_json(os.path.join(d, "orders.json"), doc)
            print("Ticket %d: ISIN %s gesetzt. Die Order hat jetzt einen neuen Fingerabdruck: scalable-risiko neu, dann show."
                  % (a.index, o["isin"]))
            return 0
        if a.cmd == "live":
            raw = " ".join((a.reply or "").lower().replace(",", " ").split())
            if raw != "ja live handeln":
                log(state, now, status="live_abgelehnt", antwort=a.reply)
                B.write_json(spath, state)
                raise B.BoersenFehler("Live-Modus nur mit der woertlichen Antwort \"ja, live handeln\" des Nutzers")
            cpath = os.path.join(d, "config.json")
            user = B.read_json(cpath, {}) or {}
            user["modus"] = "live"
            B.write_json(cpath, user)
            log(state, now, status="live_freigegeben", antwort=a.reply)
            B.write_json(spath, state)
            print("Modus ist jetzt LIVE. Jedes Ja aus dem Papiermodus ist verfallen; jede Order braucht eine neue "
                  "Risikopruefung und ein neues Ja. Zurueck: \"modus\": \"papier\" in trader/config.json.")
            return 0
        if a.cmd == "log":
            for r in state.get("log", [])[-30:]:
                print("%s %s %s %s %s" % (r.get("zeit"), r.get("status"), r.get("side"), r.get("stueck", ""), r.get("symbol")))
            return 0
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
