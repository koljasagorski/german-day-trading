#!/usr/bin/env python3
"""Steuer-Rechner: was von deinen Daytrading-Gewinnen nach Abgeltungsteuer bleibt.

    python3 steuer.py                       # laufendes Jahr aus trader/journal.json
    python3 steuer.py --jahr 2026 --json
    python3 steuer.py trade --ergebnis 120  # was bleibt von +120 EUR, gegeben das bisherige Jahr?

Regeln (Privatvermoegen, Depot in Deutschland, Stand 2026):
  - Abgeltungsteuer 25 % + Soli 5,5 % darauf = 26,375 %; mit Kirchensteuer
    (8 oder 9 %) ESt = Ertrag / (4 + k) nach Paragraf 32d EStG.
  - Haltedauer spielt keine Rolle; Daytrading-Gewinne sind Kapitalertraege.
  - Verluste aus Aktienverkaeufen gehen in den Aktienverlusttopf und
    verrechnen sich nur mit Aktiengewinnen. Andere Verluste (ETFs, Anleihen,
    Derivate) im allgemeinen Topf verrechnen sich mit allem.
  - Aktien-ETFs: 30 % Teilfreistellung (nur 70 % des Ergebnisses steuerpflichtig).
  - Sparerpauschbetrag 1.000 EUR (Zusammenveranlagung 2.000 EUR), soweit per
    Freistellungsauftrag bei Scalable eingetragen.
  - Scalable Capital ist ein deutsches Institut und fuehrt die Steuer selbst ab;
    Verlusttoepfe werden zum Jahresende vorgetragen. Anlage KAP nur fuer
    Guenstigerpruefung, Verrechnung ueber Banken oder Kirchensteuer-Sonderfaelle.
Das ist eine Schaetzung zur Orientierung, keine Steuerberatung.
"""

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

TEILFREI = {"aktie": 0.0, "etf": 0.30, "derivat": 0.0, "sonstige": 0.0}


def _cent(x):
    """Bruchteile eines Cents bleiben ausser Ansatz."""
    return math.floor(x * 100 + 1e-6) / 100.0


def abgeltung(ertrag, kirchensteuer=0):
    """Kapitalertragsteuer + Soli (+ KiSt) auf einen positiven Ertrag, je auf Cent abgerundet."""
    if ertrag <= 0:
        return 0.0
    k = float(kirchensteuer or 0)
    if k >= 1:
        k /= 100.0
    kapest = _cent(ertrag / (4.0 + k) if k else ertrag * B.ABGELTUNG)
    return round(kapest + _cent(kapest * B.SOLI) + _cent(kapest * k), 2)


def jahr(trades, year, cfg):
    # Vortraege aus dem Vorjahr (positive Zahlen in der Config) starten als Verlust
    aktien = -float(cfg.get("verlusttopf_aktien_vortrag_eur") or 0)
    allgemein = -float(cfg.get("verlusttopf_allgemein_vortrag_eur") or 0)
    brutto = gebuehren = 0.0
    n = gewinner = 0
    for t in trades:
        if not str(t.get("datum", "")).startswith(str(year)):
            continue
        res = float(t["ergebnis_eur"])
        n += 1
        gewinner += res > 0
        brutto += res
        gebuehren += float(t.get("gebuehren_eur", 0))
        art = t.get("art", "aktie")
        if art == "aktie":
            aktien += res
        else:
            allgemein += res * (1 - TEILFREI.get(art, 0.0))
    if aktien >= 0:
        basis = aktien + allgemein
        topf_aktien, topf_allg = 0.0, min(0.0, basis)
    else:
        basis = allgemein
        topf_aktien, topf_allg = aktien, min(0.0, allgemein)
    basis = max(0.0, basis)
    frei = min(float(cfg.get("freistellungsauftrag_eur", 0)), float(cfg.get("sparerpauschbetrag_eur", 1000)), basis)
    satz = B.steuersatz(cfg.get("kirchensteuer"))
    steuer = abgeltung(basis - frei, cfg.get("kirchensteuer"))
    return {"jahr": year, "trades": n, "gewinner": gewinner, "ergebnis_nach_gebuehren_eur": round(brutto, 2),
            "darin_gebuehren_eur": round(gebuehren, 2), "steuerpflichtig_eur": round(basis, 2),
            "freistellung_genutzt_eur": round(frei, 2), "steuersatz": round(satz, 5),
            "steuer_geschaetzt_eur": round(steuer, 2), "netto_nach_steuern_eur": round(brutto - steuer, 2),
            "verlusttopf_aktien_eur": round(-topf_aktien, 2), "verlusttopf_allgemein_eur": round(-topf_allg, 2)}


def marginal(trades, year, cfg, ergebnis, art="aktie"):
    before = jahr(trades, year, cfg)
    after = jahr(trades + [{"datum": "%d-12-31" % year, "ergebnis_eur": ergebnis, "art": art}], year, cfg)
    tax = after["steuer_geschaetzt_eur"] - before["steuer_geschaetzt_eur"]
    return {"ergebnis_eur": ergebnis, "steuer_darauf_eur": round(tax, 2), "bleibt_eur": round(ergebnis - tax, 2),
            "vorher": before, "nachher": after}


def say(r):
    return "\n".join([
        "Steuerjahr %d: %d Trades, %d Gewinner" % (r["jahr"], r["trades"], r["gewinner"]),
        "  Ergebnis nach Gebuehren      %s (darin Gebuehren %s)" % (B.eur(r["ergebnis_nach_gebuehren_eur"]), B.eur(r["darin_gebuehren_eur"])),
        "  steuerpflichtig              %s, davon frei %s" % (B.eur(r["steuerpflichtig_eur"]), B.eur(r["freistellung_genutzt_eur"])),
        "  Steuer (Satz %s)        %s" % (B.pct(r["steuersatz"], 3), B.eur(r["steuer_geschaetzt_eur"])),
        "  bleibt netto                 %s" % B.eur(r["netto_nach_steuern_eur"]),
        "  Verlusttopf Aktien %s, allgemein %s" % (B.eur(r["verlusttopf_aktien_eur"]), B.eur(r["verlusttopf_allgemein_eur"])),
        "  Schaetzung, keine Steuerberatung. Scalable fuehrt die Steuer selbst ab."])


def main(argv=None):
    p = argparse.ArgumentParser(description="Steuer-Rechner (Abgeltungsteuer)")
    p.add_argument("cmd", nargs="?", default="jahr", choices=["jahr", "trade"])
    p.add_argument("--jahr", type=int)
    p.add_argument("--ergebnis", type=float)
    p.add_argument("--art", default="aktie", choices=sorted(TEILFREI))
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        cfg = B.load_config(os.path.join(a.trader_dir, "config.json"))
        trades = (B.read_json(os.path.join(a.trader_dir, "journal.json"), {"trades": []}) or {}).get("trades", [])
        year = a.jahr or B.berlin_day(B.parse_now(a.now)).year
        if a.cmd == "trade":
            if a.ergebnis is None:
                raise B.BoersenFehler("trade braucht --ergebnis")
            r = marginal(trades, year, cfg, a.ergebnis, a.art)
            out = r if a.json else "Von %s bleiben %s (Steuer %s), gegeben das bisherige Jahr %d." % (
                B.eur(r["ergebnis_eur"]), B.eur(r["bleibt_eur"]), B.eur(r["steuer_darauf_eur"]), year)
        else:
            r = jahr(trades, year, cfg)
            out = r if a.json else say(r)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2, ensure_ascii=False) if a.json else out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
