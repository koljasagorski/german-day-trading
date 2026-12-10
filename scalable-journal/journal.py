#!/usr/bin/env python3
"""Trade-Journal auswerten: Trefferquote, Ergebnis in Euro und in R, Gebuehren, Drawdown.

    python3 journal.py                         # alle Trades aus trader/journal.json
    python3 journal.py --modus papier          # nur Papiertrades (oder live)
    python3 journal.py --jahr 2026 --monat 12  # Zeitraum
    python3 journal.py --letzte 20 --json

Rechnet nach Gebuehren und vor Steuern (die schaetzt scalable-steuer).
R = Ergebnis / geplanter Max-Verlust des Kaufs (scalable-budget); Trades ohne
geplanten Max-Verlust zaehlen in Euro, nicht in R.

Live-Check: Nach den Papierwochen zeigt die Auswertung, ob die Regel sich nach
Gebuehren getragen hat. Das ist eine Statistik, keine Erlaubnis und keine
Anlageberatung. Die Grenzen stehen in trader/config.json:
  live_min_trades (30), live_min_profitfaktor (1.2),
  live_max_drawdown_tage (3: Drawdown hoechstens 3 x max_tagesverlust_eur).
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402


def auswahl(trades, jahr=None, monat=None, modus=None, letzte=None):
    out = []
    for t in trades:
        d = str(t.get("datum", ""))
        if jahr and not d.startswith("%04d" % jahr):
            continue
        if monat and d[5:7] != "%02d" % monat:
            continue
        if modus and modus != "alle" and t.get("modus", "papier") != modus:
            continue
        out.append(t)
    out.sort(key=lambda t: str(t.get("datum", "")))
    return out[-letzte:] if letzte else out


def auswerten(trades):
    n = len(trades)
    res = [float(t.get("ergebnis_eur", 0)) for t in trades]
    fees = sum(float(t.get("gebuehren_eur", 0)) for t in trades)
    win = [r for r in res if r > 0]
    loss = [r for r in res if r <= 0]
    rs = [float(t["ergebnis_eur"]) / float(t["risiko_eur"]) for t in trades if t.get("risiko_eur")]
    eq = peak = dd = 0.0
    streak = longest = 0
    for r in res:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
        streak = streak + 1 if r <= 0 else 0
        longest = max(longest, streak)
    monate = {}
    for t in trades:
        m = monate.setdefault(str(t.get("datum", ""))[:7], {"trades": 0, "ergebnis_eur": 0.0, "gebuehren_eur": 0.0})
        m["trades"] += 1
        m["ergebnis_eur"] = round(m["ergebnis_eur"] + float(t.get("ergebnis_eur", 0)), 2)
        m["gebuehren_eur"] = round(m["gebuehren_eur"] + float(t.get("gebuehren_eur", 0)), 2)
    return {
        "trades": n,
        "gewinner": len(win), "verlierer": len(loss),
        "trefferquote": round(len(win) / n, 4) if n else None,
        "ergebnis_eur": round(sum(res), 2),
        "gebuehren_eur": round(fees, 2),
        "ergebnis_ohne_gebuehren_eur": round(sum(res) + fees, 2),
        "gebuehren_anteil_brutto_pct": round(fees / (sum(res) + fees) * 100, 1) if sum(res) + fees > 0 else None,
        "schnitt_gewinn_eur": round(sum(win) / len(win), 2) if win else None,
        "schnitt_verlust_eur": round(sum(loss) / len(loss), 2) if loss else None,
        "profitfaktor": round(sum(win) / -sum(loss), 2) if loss and sum(loss) < 0 else None,
        "erwartung_eur": round(sum(res) / n, 2) if n else None,
        "trades_mit_r": len(rs),
        "erwartung_r": round(sum(rs) / len(rs), 3) if rs else None,
        "summe_r": round(sum(rs), 2) if rs else None,
        "max_drawdown_eur": round(dd, 2),
        "laengste_verlustserie": longest,
        "monate": monate,
    }


def live_check(st, cfg):
    min_n = int(cfg.get("live_min_trades", 30))
    min_pf = float(cfg.get("live_min_profitfaktor", 1.2))
    max_dd = float(cfg.get("live_max_drawdown_tage", 3)) * float(cfg["max_tagesverlust_eur"])
    pf = st["profitfaktor"]
    if pf is None and st["trades"] and st["verlierer"] == 0:
        pf = float("inf")
    return [
        ("mindestens %d Papiertrades" % min_n, st["trades"] >= min_n, "%d" % st["trades"]),
        ("Erwartung nach Gebuehren ueber 0", (st["erwartung_eur"] or 0) > 0, B.eur(st["erwartung_eur"])),
        ("Profitfaktor mindestens %s" % B.zahl(min_pf), pf is not None and pf >= min_pf,
         "-" if pf is None else ("unendlich" if pf == float("inf") else B.zahl(pf))),
        ("Drawdown hoechstens %s" % B.eur(max_dd), st["max_drawdown_eur"] <= max_dd, B.eur(st["max_drawdown_eur"])),
    ]


def say(st, checks, titel):
    if not st["trades"]:
        return "%s: keine abgeschlossenen Trades." % titel
    lines = ["%s: %d Trades, %d Gewinner, %d Verlierer, Trefferquote %s" % (
        titel, st["trades"], st["gewinner"], st["verlierer"], B.pct(st["trefferquote"])),
        "  Ergebnis %s nach %s Gebuehren (ohne Gebuehren %s)" % (
            B.eur(st["ergebnis_eur"]), B.eur(st["gebuehren_eur"]), B.eur(st["ergebnis_ohne_gebuehren_eur"])),
        "  Schnitt: Gewinn %s, Verlust %s, Erwartung je Trade %s, Profitfaktor %s" % (
            B.eur(st["schnitt_gewinn_eur"]), B.eur(st["schnitt_verlust_eur"]), B.eur(st["erwartung_eur"]),
            B.zahl(st["profitfaktor"]) if st["profitfaktor"] is not None else "-"),
        "  In R (%d Trades mit geplantem Risiko): Erwartung %s R, Summe %s R" % (
            st["trades_mit_r"], B.zahl(st["erwartung_r"], 3) if st["erwartung_r"] is not None else "-",
            B.zahl(st["summe_r"]) if st["summe_r"] is not None else "-"),
        "  Groesster Rueckgang %s, laengste Verlustserie %d" % (B.eur(st["max_drawdown_eur"]), st["laengste_verlustserie"])]
    if st["gebuehren_anteil_brutto_pct"] is not None:
        lines.append("  Gebuehren fressen %s %% des Ergebnisses vor Gebuehren" % B.zahl(st["gebuehren_anteil_brutto_pct"], 0))
    if len(st["monate"]) > 1:
        for m, v in sorted(st["monate"].items()):
            lines.append("  %s: %d Trades, %s (Gebuehren %s)" % (m, v["trades"], B.eur(v["ergebnis_eur"]), B.eur(v["gebuehren_eur"])))
    if checks:
        lines.append("  Live-Check (Statistik, keine Erlaubnis):")
        for name, ok, val in checks:
            lines.append("    [%s] %s: %s" % ("x" if ok else " ", name, val))
    lines.append("  Nach Gebuehren, vor Steuern. " + B.HINWEIS)
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Trade-Journal auswerten")
    p.add_argument("--jahr", type=int)
    p.add_argument("--monat", type=int)
    p.add_argument("--modus", choices=["papier", "live", "alle"], default="alle")
    p.add_argument("--letzte", type=int)
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        cfg = B.load_config(os.path.join(a.trader_dir, "config.json"))
        journal = B.read_json(os.path.join(a.trader_dir, "journal.json"), {"trades": []}) or {"trades": []}
        trades = auswahl(journal.get("trades", []), a.jahr, a.monat, a.modus, a.letzte)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    st = auswerten(trades)
    checks = live_check(st, cfg) if a.modus == "papier" else None
    if a.json:
        doc = dict(st, live_check=[{"pruefung": n, "erfuellt": ok, "wert": v} for n, ok, v in (checks or [])])
        print(json.dumps(doc, indent=2, ensure_ascii=False))
    else:
        titel = {"papier": "Papiertrades", "live": "Live-Trades"}.get(a.modus, "Alle Trades")
        print(say(st, checks, titel))
    return 0


if __name__ == "__main__":
    sys.exit(main())
