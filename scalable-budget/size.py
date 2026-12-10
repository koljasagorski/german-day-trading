#!/usr/bin/env python3
"""Budget-Manager: Positionsgroesse in EUR aus Budget, Max-Verlust und Scalable-Gebuehren.

    python3 size.py                      # trader/plan.json + trader/config.json -> Vorschau
    python3 size.py --write              # -> trader/orders.json
    python3 size.py --eurusd 1.08        # US-Titel: USD je EUR fuer die Umrechnung

Rechnung (alles in EUR, so handelt Scalable):
  Limit              = Einstieg + limit_puffer_pct (0,2 %), damit der Kauf fuellt
  Risiko je Stueck   = Limit - Stop (US-Kurse mit eurusd umgerechnet)
  Gebuehren          = Kauf + Verkauf am gewaehlten Handelsplatz
                       (Xetra 1,99 / gettex 1,99 / EIX 0,99 bzw. PRIME+ ab 250 EUR 0)
  Stueck             = abrunden((max_verlust_pro_trade - Gebuehren) / Risiko je Stueck)
  gedeckelt durch Budget minus Cash-Puffer, max_position_pct und max_order_eur.
Max-Verlust am Stop = Stueck x Risiko + Gebuehren (ein Stop kann schlechter fuellen).
Netto am Ziel = Stueck x Chance - Gebuehren - Abgeltungsteuer+Soli(+KiSt) darauf,
ohne Verlusttopf und Sparerpauschbetrag (die rechnet scalable-steuer).

Ein frischer Kurs aus trader/prices.json (juenger als 15 Minuten) hebt den
Einstieg an, wenn der Kurs schon hoeher steht: das Risiko wird vom hoeheren
Wert gemessen.
"""

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

FRESH_MIN = 15


def fresh_price(prices, symbol, now, cfg=None):
    """Frischer Kurs in der Waehrung der Kursdaten (US-Titel: USD). Ein Scalable-Kurs
    in EUR wird dafuer mit eurusd zurueckgerechnet; mit Brief, wenn vorhanden."""
    q = B.frischer_kurs(prices, symbol, now, FRESH_MIN)
    if not q or q.get("kurs") is None:
        return None
    px = float(q.get("brief") or q["kurs"])
    if q.get("waehrung") == "EUR" and B.waehrung(symbol) == "USD":
        fx = (cfg or {}).get("eurusd")
        if not fx:
            return None
        px *= float(fx)
    return px


def size(plan, cfg, portfolio=None, prices=None, now=None):
    sym = plan["symbol"]
    if plan.get("richtung") == "short":
        raise B.BoersenFehler("Short-Plan: Leerverkauf gibt es bei Scalable nicht. Umsetzen nur ueber einen "
                              "Put-Turbo mit scalable-turbo (turbo.py order)")
    venue = B.venue_for(sym, cfg)
    entry = float(plan["einstieg"])
    warn = []
    fp = fresh_price(prices, sym, now, cfg) if now else None
    if fp and fp > entry:
        warn.append("Kurs steht schon bei %s, Risiko vom hoeheren Wert gemessen" % B.zahl(fp))
        entry = fp
    lp = cfg.get("limit_puffer_pct", 0.2)
    # Gemessen wird vom Limit: schlechter als zum Limit kann der Kauf nicht fuellen
    e_eur = round(B.to_eur(entry, sym, cfg) * (1 + lp / 100.0), 2)
    s_eur = B.to_eur(plan["stop"], sym, cfg)
    t_eur = B.to_eur(plan["ziel"], sym, cfg)
    risk = e_eur - s_eur
    if risk <= 0:
        raise B.BoersenFehler("Stop liegt nicht unter dem Einstieg")
    cash = float((portfolio or {}).get("cash_eur", cfg["budget_eur"]))
    budget = min(float(cfg["budget_eur"]), cash)
    cap = min(budget * (1 - cfg["cash_puffer_pct"] / 100.0), float(cfg["budget_eur"]) * cfg["max_position_pct"] / 100.0,
              float(cfg["max_order_eur"]))
    max_loss = float(cfg["max_verlust_pro_trade_eur"])
    qty = 0
    fees = 0.0
    # Gebuehr haengt (EIX/PRIME+) vom Volumen ab: zweimal rechnen genuegt
    for _ in range(3):
        fees = B.roundtrip_gebuehr(venue, max(qty, 1) * e_eur, cfg)
        q_loss = int(math.floor((max_loss - fees) / risk + 1e-9)) if max_loss > fees else 0
        q_cash = int(math.floor(cap / e_eur + 1e-9))
        qty = max(0, min(q_loss, q_cash))
    fees = B.roundtrip_gebuehr(venue, max(qty, 1) * e_eur, cfg)
    if qty == 0:
        raise B.BoersenFehler("Kein ganzes Stueck passt: Risiko je Stueck %s, Gebuehren %s, Max-Verlust %s, Rahmen %s"
                              % (B.eur(risk), B.eur(fees), B.eur(max_loss), B.eur(cap)))
    volume = qty * e_eur
    loss = qty * risk + fees
    gross_gain = qty * (t_eur - e_eur)
    net_pre_tax = gross_gain - fees
    tax = max(0.0, net_pre_tax) * B.steuersatz(cfg.get("kirchensteuer"))
    fee_share = fees / loss * 100 if loss else 0
    if fee_share > cfg["max_gebuehren_anteil_pct"]:
        warn.append("Gebuehren sind %s %% des Max-Verlusts (Grenze %s %%)" % (B.zahl(fee_share, 0),
                                                                           cfg["max_gebuehren_anteil_pct"]))
    if volume < float(cfg.get("min_order_eur", 0)):
        warn.append("Ordervolumen %s unter min_order_eur %s" % (B.eur(volume), B.eur(cfg["min_order_eur"])))
    if str(cfg.get("preismodell")).startswith("prime") and venue == "eix" and volume < B.PRIME_GRATIS_AB:
        warn.append("Unter 250 EUR kostet die EIX auch im PRIME+ 0,99 EUR")
    if B.waehrung(sym) == "USD":
        warn.append("US-Titel: Preise mit eurusd %s umgerechnet; den EUR-Kurs bei Scalable (get_security_quote) "
                    "vor der Order pruefen und Stop/Limit im selben Abstand setzen" % cfg.get("eurusd"))
    limit = e_eur
    order = {"symbol": sym, "isin": plan.get("isin"), "side": "buy", "stueck": qty, "ordertyp": "limit",
             "limit_eur": limit, "handelsplatz": venue, "gueltig": "heute",
             "stop_eur": round(s_eur, 2), "ziel_eur": round(t_eur, 2), "glatt_bis": plan.get("glatt_bis_berlin", plan["glatt_bis"]),
             "einstieg_eur": round(e_eur, 2), "volumen_eur": round(volume, 2), "gebuehren_eur": round(fees, 2),
             "max_verlust_eur": round(loss, 2), "chance_brutto_eur": round(gross_gain, 2),
             "netto_am_ziel_eur": round(net_pre_tax - tax, 2), "steuer_am_ziel_eur": round(tax, 2),
             "chance_risiko_netto": round(net_pre_tax / loss, 2) if loss else None,
             "datum": plan.get("datum"), "setup": plan.get("setup"), "warnungen": warn}
    return order


def say(o):
    lines = ["KAUF %d %s, Limit %s, %s, gueltig heute (Volumen %s)" % (
        o["stueck"], o["symbol"], B.eur(o["limit_eur"]), B.HANDELSPLAETZE[o["handelsplatz"]]["name"], B.eur(o["volumen_eur"])),
        "  danach Stop-Loss %s, Ziel %s (Alarm), glattstellen bis %s Uhr" % (
            B.eur(o["stop_eur"]), B.eur(o["ziel_eur"]), o["glatt_bis"]),
        "  Gebuehren Kauf+Verkauf %s; Max-Verlust am Stop %s; am Ziel netto %s nach Steuern (%s Steuer)" % (
            B.eur(o["gebuehren_eur"]), B.eur(o["max_verlust_eur"]), B.eur(o["netto_am_ziel_eur"]), B.eur(o["steuer_am_ziel_eur"])),
        "  Chance:Risiko netto vor Steuern %s" % B.zahl(o["chance_risiko_netto"])]
    for w in o["warnungen"]:
        lines.append("  Achtung: " + w)
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Budget-Manager")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--eurusd", type=float)
    p.add_argument("--now")
    p.add_argument("--write", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = a.trader_dir
    try:
        cfg = B.load_config(os.path.join(d, "config.json"))
        if a.eurusd:
            cfg["eurusd"] = a.eurusd
        plan = B.read_json(os.path.join(d, "plan.json"), required=True)
        order = size(plan, cfg, B.read_json(os.path.join(d, "portfolio.json")),
                     B.read_json(os.path.join(d, "prices.json")), B.parse_now(a.now))
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    doc = {"erstellt_von": "scalable-budget", "orders": [order]}
    if a.write:
        B.write_json(os.path.join(d, "orders.json"), doc)
    print(json.dumps(doc, indent=2, ensure_ascii=False) if a.json else say(order))
    return 0


if __name__ == "__main__":
    sys.exit(main())
