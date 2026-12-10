#!/usr/bin/env python3
"""Papier-Routine: ein ganzer Handelstag ohne dich, nur simuliert. Nur Standardbibliothek.

    python3 routine.py tag                         # heute (ab 17:25 Uhr) und verpasste Tage
    python3 routine.py tag --datum 2026-12-09      # einen bestimmten Tag nachspielen
    python3 routine.py tag --offline tests/fixtures/charts --datum 2026-12-07
    python3 routine.py bericht                     # letzten Tagesbericht noch einmal zeigen

Was passiert (deutsche Titel, Xetra-Session, Regeln aus trader/config.json):
  1. Kalender: kein Xetra-Handelstag -> nichts zu tun.
  2. Kerzen: 5-Minuten-Kerzen des Tages fuer das Universum (trader/universum.txt
     oder das Standard-Universum des Scanners, nur .DE). Quelle wie bei allen
     Skills: trader/kurse/ aus Scalables get_security_chart, sonst Yahoo.
  3. Scan + Einstieg: Opening Range 09:00-09:15 Uhr, erster Schluss UEBER dem
     Range-Hoch im Einstiegsfenster (wie scalable-entry, nur long).
  4. Plan: Stop an der Range-Mitte, Ziel 2R, glatt bis 17:20 Uhr (scalable-exit).
  5. Stueckzahl: scalable-budget aus Max-Verlust inklusive Gebuehren.
  6. Pruefung: scalable-risiko check_order zum Ausloesezeitpunkt, mit Tageslimit,
     Cash und offenen Positionen dieses Tages. BLOCK -> kein Trade.
  7. Ausfuehrung simuliert, Kerze fuer Kerze nur mit dem, was bis dahin bekannt war:
     Kauflimit in der naechsten Kerze, sonst verfaellt die Order. Danach Stop
     (bei Kursluecke zum Eroeffnungskurs), Ziel, sonst Glattstellen um 17:20 Uhr.
     Liegen Stop und Ziel in derselben Kerze, zaehlt der Stop.
     Stop und Glattstellen kosten papier_schlupf_pct (Standard 0,05 %).
  8. Journal: jeder Trade in trader/journal.json mit "modus": "papier",
     Tagesbericht in trader/routine/DATUM.md mit Bilanz und Live-Check.

Die Routine spricht nie mit Scalable und platziert nie eine Order. Steht
"modus": "live" in der Config, bricht sie ab: Papier und live mischen sich nicht.
Exit-Code 0 bei Erfolg (auch ohne Trade), 1 bei Fehlern, 2 bei modus live.
"""

import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "_gemeinsam"))
import boerse as B  # noqa: E402

QUELLE = "scalable-routine"
TAG_FERTIG_AB = "17:25"  # vorher ist der Handelstag nicht vorbei
NACHHOLEN_TAGE = 5


def _load(folder, name):
    spec = importlib.util.spec_from_file_location("routine_" + name, os.path.join(ROOT, folder, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EXIT = _load("scalable-exit", "exit")
SIZE = _load("scalable-budget", "size")
RISK = _load("scalable-risiko", "check")
JOURNAL = _load("scalable-journal", "journal")


def universum(trader_dir):
    path = os.path.join(trader_dir, "universum.txt")
    if not os.path.exists(path):
        path = os.path.join(ROOT, "scalable-scanner", "universum.txt")
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.split("#", 1)[0].strip().upper()
            if s and B.referenz(s) == "de" and s not in out:
                out.append(s)
    return out


def kandidaten(symbols, day, cfg, bars_of, or_min=15):
    """ORB-Ausloesungen des Tages, sortiert nach Uhrzeit. Fuer die Entscheidung
    zaehlen nur Kerzen bis zum Ausloesezeitpunkt (orb_trigger nimmt die erste)."""
    s = B.session(day, "de")
    out, fehler = [], []
    for sym in symbols:
        try:
            bars = [b for b in bars_of(sym) if s[0] <= b[0] < s[1]]
        except B.BoersenFehler as e:
            fehler.append("%s: %s" % (sym, e))
            if len(fehler) >= 3 and len(fehler) == symbols.index(sym) + 1:
                # Die ersten drei Titel ohne Daten: Quelle gesperrt, nicht 40-mal warten
                raise B.BoersenFehler("Keine Kursdaten, z. B. %s" % fehler[0])
            continue
        if not bars:
            fehler.append("%s: keine Kerzen fuer %s" % (sym, day.isoformat()))
            continue
        win = B.fenster(sym, cfg)
        status, info = B.orb_trigger(bars, s[0], s[1], or_min, side="buy")
        if status != "ausgeloest":
            continue
        if not (B.zeit_utc(sym, day, win["nicht_vor"]) <= info["close_utc"] <= B.zeit_utc(sym, day, win["nicht_nach"])):
            continue
        out.append({"symbol": sym, "setup": "orb", "side": "buy", "richtung": "long", "datum": day.isoformat(),
                    "waehrung": B.waehrung(sym), "referenz": "de", "einstieg": round(info["price"], 4),
                    "range_hoch": round(info["high"], 4), "range_tief": round(info["low"], 4),
                    "zeit": info["close_utc"], "bars": bars})
    out.sort(key=lambda c: (c["zeit"], c["symbol"]))
    return out, fehler


def ausfuehren(order, bars, t_signal, glatt_utc, schlupf):
    """Simuliert Kauf und Ausstieg. None, wenn das Kauflimit nicht fuellt."""
    nach = [b for b in bars if b[0] >= t_signal]
    if not nach:
        return None
    lim = float(order["limit_eur"])
    k = nach[0]
    if k[1] <= lim:
        kauf = k[1]
    elif k[3] <= lim:
        kauf = lim
    else:
        return None
    stop, ziel = float(order["stop_eur"]), float(order["ziel_eur"])
    for i, b in enumerate(nach):
        if b[0] >= glatt_utc:
            return dict(kauf=kauf, verkauf=b[1] * (1 - schlupf), ausstieg="glatt", zeit=b[0], kauf_zeit=k[0])
        o = kauf if i == 0 else b[1]
        if o <= stop:
            return dict(kauf=kauf, verkauf=o * (1 - schlupf), ausstieg="stop", zeit=b[0], kauf_zeit=k[0])
        if b[3] <= stop:
            return dict(kauf=kauf, verkauf=stop * (1 - schlupf), ausstieg="stop", zeit=b[0], kauf_zeit=k[0])
        # In der Kaufkerze ist unklar, ob das Hoch vor oder nach dem Fuellen lag: kein Ziel
        if i > 0 and b[2] >= ziel:
            return dict(kauf=kauf, verkauf=ziel, ausstieg="ziel", zeit=b[0], kauf_zeit=k[0])
    last = nach[-1]
    return dict(kauf=kauf, verkauf=last[4] * (1 - schlupf), ausstieg="glatt",
                zeit=last[0] + B.TD(minutes=5), kauf_zeit=k[0])


def spiele_tag(day, cfg, bars_of, symbols, trader_dir, trotz_luecken=False):
    """Ein Handelstag. Schreibt das Journal und gibt den Bericht als dict zurueck.
    Fehlen Kerzen einzelner Titel, bucht er nichts (unvollstaendig) und der Tag
    bleibt offen fuer den naechsten Lauf, ausser trotz_luecken."""
    if not B.is_handelstag(day, "de"):
        return {"datum": day.isoformat(), "handelstag": False, "grund": B.feiertag(day, "de") or "Wochenende",
                "trades": [], "abgelehnt": [], "fehler": []}
    schlupf = float(cfg.get("papier_schlupf_pct", 0.05)) / 100.0
    cands, fehler = kandidaten(symbols, day, cfg, bars_of)
    pf = B.read_json(os.path.join(trader_dir, "routine", "portfolio.json")) or {}
    cash0 = float(pf.get("cash_eur", cfg["budget_eur"]))
    trades, abgelehnt = [], []
    for c in cands:
        t = c["zeit"]
        offen = [x for x in trades if x["_aus"] > t]
        realisiert = sum(x["ergebnis_eur"] for x in trades if x["_aus"] <= t)
        stats = {"trades": len(trades), "orders": len(trades) * 2, "realisiert": realisiert,
                 "reserviert": sum(x["stueck"] * x["kauf_eur"] for x in offen),
                 "offenes_risiko": sum(x["risiko_eur"] for x in offen),
                 "fingerprints": {x["_fp"] for x in trades}}
        portfolio = {"cash_eur": cash0 + realisiert, "bestand": {x["symbol"]: {"stueck": x["stueck"]} for x in offen}}
        zeit = B.fmt_berlin(t)
        if c["symbol"] in portfolio["bestand"]:
            abgelehnt.append({"symbol": c["symbol"], "zeit": zeit, "gruende": ["schon im Bestand"]})
            continue
        try:
            plan = EXIT.make_plan(c, "or-mitte", "2R", cfg, t)
            order = SIZE.size(plan, cfg, portfolio, None, t)
        except B.BoersenFehler as e:
            abgelehnt.append({"symbol": c["symbol"], "zeit": zeit, "gruende": [str(e)]})
            continue
        block, _warn = RISK.check_order(order, cfg, portfolio, stats, t)
        if block:
            abgelehnt.append({"symbol": c["symbol"], "zeit": zeit, "gruende": block})
            continue
        glatt = B.zeit_utc(c["symbol"], day, B.fenster(c["symbol"], cfg)["glatt_bis"])
        f = ausfuehren(order, c["bars"], t, glatt, schlupf)
        if not f:
            abgelehnt.append({"symbol": c["symbol"], "zeit": zeit,
                              "gruende": ["Kauflimit %s in der naechsten Kerze nicht erreicht" % B.eur(order["limit_eur"])]})
            continue
        qty, venue = order["stueck"], order["handelsplatz"]
        kauf, verkauf = round(f["kauf"], 4), round(f["verkauf"], 4)
        fee = B.order_gebuehr(venue, qty * kauf, cfg) + B.order_gebuehr(venue, qty * verkauf, cfg)
        erg = round(qty * (verkauf - kauf) - fee, 2)
        risiko = order["max_verlust_eur"]
        trades.append({"datum": day.isoformat(), "symbol": c["symbol"], "art": "aktie", "stueck": qty,
                       "kauf_eur": kauf, "verkauf_eur": verkauf, "gebuehren_eur": round(fee, 2),
                       "ergebnis_eur": erg, "risiko_eur": risiko, "modus": "papier",
                       "quelle": QUELLE, "setup": "orb", "handelsplatz": venue,
                       "stop_eur": order["stop_eur"], "ziel_eur": order["ziel_eur"], "ausstieg": f["ausstieg"],
                       "kauf_um": B.fmt_berlin(f["kauf_zeit"]), "verkauf_um": B.fmt_berlin(f["zeit"]),
                       "r": round(erg / risiko, 2) if risiko else None,
                       "_aus": f["zeit"], "_fp": B.fingerprint(order)})
    clean = [{k: v for k, v in x.items() if not k.startswith("_")} for x in trades]
    ergebnis = round(sum(x["ergebnis_eur"] for x in clean), 2)
    if fehler and not trotz_luecken:
        return {"datum": day.isoformat(), "handelstag": True, "unvollstaendig": True, "kandidaten": len(cands),
                "universum": len(symbols), "trades": [], "abgelehnt": [], "fehler": fehler, "ergebnis_eur": 0.0}
    jpath = os.path.join(trader_dir, "journal.json")
    journal = B.read_json(jpath, {"trades": []}) or {"trades": []}
    journal.setdefault("trades", []).extend(clean)
    B.write_json(jpath, journal)
    B.write_json(os.path.join(trader_dir, "routine", "portfolio.json"),
                 {"cash_eur": round(cash0 + ergebnis, 2), "stand": day.isoformat()})
    return {"datum": day.isoformat(), "handelstag": True, "kandidaten": len(cands), "universum": len(symbols),
            "trades": clean, "abgelehnt": abgelehnt, "fehler": fehler, "ergebnis_eur": ergebnis,
            "cash_eur": round(cash0 + ergebnis, 2)}


def status(trader_dir):
    return B.read_json(os.path.join(trader_dir, "routine", "status.json"), {}) or {}


def markiere(trader_dir, day):
    tage = sorted(set(status(trader_dir).get("tage", [])) | {day.isoformat()})
    B.write_json(os.path.join(trader_dir, "routine", "status.json"), {"tage": tage, "letzter": tage[-1]})


def offene_tage(now, trader_dir):
    """Heute (erst nach Handelsschluss) und die letzten NACHHOLEN_TAGE Xetra-
    Handelstage, die noch nicht gebucht sind: verpasste und unvollstaendige.
    Vor dem ersten gebuchten Tag wird nichts nachgeholt."""
    heute = B.berlin_day(now)
    done = set(status(trader_dir).get("tage", []))
    erster = min(done) if done else None
    out, d = [], heute
    while len(out) < NACHHOLEN_TAGE and (heute - d).days <= 14:
        if erster and d.isoformat() < erster:
            break
        if (B.is_handelstag(d, "de") and d.isoformat() not in done
                and (d != heute or now >= B.at_berlin(heute, TAG_FERTIG_AB))):
            out.append(d)
        d -= B.TD(days=1)
    return sorted(out)


def bericht_text(rep, gesamt, checks):
    d = rep["datum"]
    if not rep["handelstag"]:
        return "# Papier-Routine %s\n\nKein Xetra-Handelstag (%s).\n" % (d, rep["grund"])
    L = ["# Papier-Routine %s" % d, "", "Papiermodus, keine echte Order. %s" % B.HINWEIS, "",
         "Universum %d deutsche Titel, %d Ausloesungen (ORB long), %d Trades, Tagesergebnis **%s** nach Gebuehren."
         % (rep["universum"], rep["kandidaten"], len(rep["trades"]), B.eur(rep["ergebnis_eur"])), ""]
    if rep["trades"]:
        L += ["| Titel | Stueck | Kauf | Verkauf | Ausstieg | Gebuehren | Ergebnis | R |",
              "| --- | ---: | --- | --- | --- | ---: | ---: | ---: |"]
        for t in rep["trades"]:
            L.append("| %s | %d | %s um %s | %s um %s | %s | %s | %s | %s |" % (
                t["symbol"], t["stueck"], B.eur(t["kauf_eur"]), t["kauf_um"], B.eur(t["verkauf_eur"]), t["verkauf_um"],
                t["ausstieg"], B.eur(t["gebuehren_eur"]), B.eur(t["ergebnis_eur"]),
                B.zahl(t["r"]) if t["r"] is not None else "-"))
        L.append("")
    if rep["abgelehnt"]:
        L.append("Nicht gehandelt:")
        for a in rep["abgelehnt"]:
            L.append("- %s (%s Uhr): %s" % (a["symbol"], a["zeit"], "; ".join(a["gruende"])))
        L.append("")
    if rep["fehler"]:
        L += ["Datenprobleme bei %d Titeln, z. B. %s" % (len(rep["fehler"]), rep["fehler"][0]), ""]
    L += ["## Alle Papiertrades bisher", "", "```", JOURNAL.say(gesamt, checks, "Papiertrades"), "```", ""]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description="Papier-Routine: Handelstag simuliert durchspielen")
    p.add_argument("cmd", choices=["tag", "bericht"])
    p.add_argument("--datum", help="YYYY-MM-DD; sonst heute (ab 17:25 Uhr) und verpasste Tage")
    p.add_argument("--offline")
    p.add_argument("--now")
    p.add_argument("--symbols", help="Komma-Liste statt Universum")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--trotz-luecken", action="store_true",
                   help="Tag auch buchen, wenn Kerzen einzelner Titel fehlen (diese Titel fallen weg)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = a.trader_dir
    try:
        cfg = B.load_config(os.path.join(d, "config.json"))
        if str(cfg.get("modus")) == "live":
            print("Abbruch: \"modus\": \"live\" in %s. Die Routine laeuft nur im Papiermodus."
                  % os.path.join(d, "config.json"), file=sys.stderr)
            return 2
        if a.cmd == "bericht":
            letzter = status(d).get("letzter")
            if not letzter:
                print("Noch kein Tagesbericht.")
                return 0
            with open(os.path.join(d, "routine", letzter + ".md"), encoding="utf-8") as fh:
                print(fh.read())
            return 0
        now = B.parse_now(a.now)
        if a.datum:
            tage = [B.D.fromisoformat(a.datum)]
            if a.datum in status(d).get("tage", []):
                print("%s ist schon im Journal; nichts doppelt gebucht." % a.datum)
                return 0
        else:
            tage = offene_tage(now, d)
        if not tage:
            print("Nichts zu tun: kein offener Handelstag (heute erst ab %s Uhr)." % TAG_FERTIG_AB)
            return 0
        symbols = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else universum(d)
        symbols = [s for s in symbols if B.referenz(s) == "de"]
        alter = (B.berlin_day(now) - tage[0]).days
        if alter > 28 and not a.offline:
            raise B.BoersenFehler("%s liegt %d Tage zurueck; 5-Minuten-Kerzen gibt es online nur fuer rund einen "
                                  "Monat. Aeltere Tage nur mit --offline." % (tage[0].isoformat(), alter))
        rng = "5d" if alter <= 4 else "1mo"
        cache = {}

        def bars_of(sym):
            if sym not in cache:
                try:
                    cache[sym] = B.kerzen(sym, cfg, a.offline, d, rng, "5m")
                finally:
                    if not a.offline:
                        B.SLEEP(B.PAUSE)
            return cache[sym]

        reports = []
        for day in tage:
            rep = spiele_tag(day, cfg, bars_of, symbols, d, a.trotz_luecken)
            if rep["handelstag"] and symbols and len(rep["fehler"]) == len(symbols):
                raise B.BoersenFehler("Keine Kursdaten fuer %s, z. B. %s" % (day.isoformat(), rep["fehler"][0]))
            if rep.get("unvollstaendig"):
                text = ("# Papier-Routine %s\n\nUnvollstaendig, nichts gebucht: Kerzen fehlen bei %d von %d Titeln, "
                        "z. B. %s. Der Tag bleibt offen und wird beim naechsten Lauf erneut versucht "
                        "(oder mit --trotz-luecken ohne diese Titel gebucht).\n"
                        % (day.isoformat(), len(rep["fehler"]), len(symbols), rep["fehler"][0]))
                reports.append((rep, text))
                continue
            journal = B.read_json(os.path.join(d, "journal.json"), {"trades": []}) or {"trades": []}
            gesamt = JOURNAL.auswerten(JOURNAL.auswahl(journal.get("trades", []), modus="papier"))
            text = bericht_text(rep, gesamt, JOURNAL.live_check(gesamt, cfg))
            B.write_json(os.path.join(d, "routine", day.isoformat() + ".json"), rep)
            with open(os.path.join(d, "routine", day.isoformat() + ".md"), "w", encoding="utf-8") as fh:
                fh.write(text)
            markiere(d, day)
            reports.append((rep, text))
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps([r for r, _ in reports], indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(t for _, t in reports))
    return 0


if __name__ == "__main__":
    sys.exit(main())
