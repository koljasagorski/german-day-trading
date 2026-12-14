"""Version 1.2: Long und Short mit Knock-out-Turbos (synthetische Daten, Montag 7. Dezember 2026)."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from _load import B, intraday, load, write_charts, SAP_TODAY

entry = load("scalable-entry", "entry")
exit_ = load("scalable-exit", "exit")
tm = load("scalable-zeitmaschine", "zeitmaschine")
size = load("scalable-budget", "size")
risk = load("scalable-risiko", "check")
ticket = load("scalable-order", "ticket")
alarme = load("scalable-alarme", "alarme")
steuer = load("scalable-steuer", "steuer")
turbo = load("scalable-turbo", "turbo")

NOW = "2026-12-07 09:40"
Q_ZEIT = "2026-12-07T08:39:00Z"  # 09:39 Uhr Berlin
# Range 09:00-09:15 Uhr: 100,00 bis 101,00. Die 09:15-Kerze schliesst um 09:20 Uhr bei 99,70 darunter.
SAP_SHORT = [(100.5, 101.0, 100.2, 100.6), (100.6, 100.9, 100.1, 100.3), (100.3, 100.8, 100.0, 100.4),
             (100.4, 100.45, 99.6, 99.7), (99.7, 99.9, 99.5, 99.6)]

CALL = {"isin": "DE000HS0CAL1", "name": "Turbo Call SAP", "emittent": "HSBC Trinkaus", "typ": "call",
        "basispreis": 95.0, "knockout": 95.0, "bezugsverhaeltnis": 0.1, "geld": 0.59, "brief": 0.60, "zeit_utc": Q_ZEIT}


def run(mod, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = mod.main(argv)
    return code, out.getvalue()


class Basis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.charts = os.path.join(self.tmp, "charts")
        write_charts(self.charts)
        self.t = os.path.join(self.tmp, "trader")
        self.T = ["--trader-dir", self.t]
        os.makedirs(self.t)
        B.write_json(os.path.join(self.t, "config.json"), {"derivate_erlaubt": True})

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def j(self, name):
        return B.read_json(os.path.join(self.t, name))

    def kandidaten(self, items, basiswert="SAP.DE"):
        path = os.path.join(self.tmp, "kandidaten.json")
        B.write_json(path, {"basiswert": basiswert, "kandidaten": items})
        return path

    def long_plan(self):
        run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        code, out = run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)

    def short_plan(self):
        short = os.path.join(self.tmp, "short")
        os.makedirs(short)
        B.write_json(os.path.join(short, "SAP.DE.json"), intraday("SAP.DE", today=SAP_SHORT))
        code, out = run(entry, ["check", "SAP.DE", "--richtung", "short", "--offline", short, "--now", "2026-12-07 09:30"] + self.T)
        self.assertEqual(code, 0, out)
        code, out = run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        return short


class Short(Basis):
    def test_entry_und_plan_short(self):
        short = self.short_plan()
        e = self.j("entry.json")
        self.assertEqual((e["richtung"], e["einstieg"], e["range_tief"]), ("short", 99.7, 100.0))
        p = self.j("plan.json")
        self.assertEqual((p["richtung"], p["stop"], p["ziel"]), ("short", 100.5, 98.1))
        self.assertEqual(p["chance_risiko"], 2.0)
        bars = B.load_bars("SAP.DE", short)
        doc = tm.run(p, bars, B.parse_now(NOW), B.load_config(), replays=300, seed=3)
        mc = doc["simulation"]
        self.assertAlmostEqual(mc["ziel_zuerst"] + mc["stop_zuerst"] + mc["offen_bei_glatt"], 1.0, places=3)

    def test_short_braucht_put_turbo(self):
        self.short_plan()
        code, out = run(size, ["--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("Put-Turbo", out)

    def test_or_tief_passt_nicht_zu_short(self):
        code, out = run(exit_, ["plan", "--symbol", "SAP.DE", "--einstieg", "99.7", "--range-hoch", "101",
                                "--range-tief", "100", "--richtung", "short", "--stop", "or-tief"] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("or-hoch", out)

    def test_walk_short(self):
        self.assertEqual(tm.walk([(99.7, 100.6, 99.5, 100.0)], 100.5, 98.1), ("stop", 100.5))
        self.assertEqual(tm.walk([(99.7, 99.9, 98.0, 98.2)], 100.5, 98.1), ("ziel", 98.1))
        self.assertEqual(tm.walk([(100.7, 100.9, 100.6, 100.8)], 100.5, 98.1), ("stop", 100.7))

    def test_put_kandidat_und_order(self):
        self.short_plan()
        put = dict(CALL, isin="DE000HS0PUT1", typ="put", basispreis=106.0, knockout=106.0, geld=0.63, brief=0.64)
        code, out = run(turbo, ["kandidaten", "--datei", self.kandidaten([CALL, put]), "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        self.assertIn("call passt nicht zu short", out)
        code, out = run(turbo, ["order", "--write", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        o = self.j("orders.json")["orders"][0]
        self.assertEqual((o["isin"], o["richtung"], o["typ"], o["side"]), ("DE000HS0PUT1", "short", "put", "buy"))
        # Kurs am Stop: 0,63 - 0,8 x 0,1 = 0,55; am Ziel 0,63 + 1,6 x 0,1 = 0,79
        self.assertEqual((o["stop_eur"], o["ziel_eur"]), (0.55, 0.79))
        code, out = run(risk, ["--now", NOW] + self.T)
        self.assertEqual(code, 0, out)


class Kandidaten(Basis):
    def test_aus_ohne_freigabe(self):
        B.write_json(os.path.join(self.t, "config.json"), {})
        self.long_plan()
        code, out = run(turbo, ["kandidaten", "--datei", self.kandidaten([CALL]), "--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("derivate_erlaubt", out)

    def test_bewertung(self):
        self.long_plan()
        plan, cfg, now = self.j("plan.json"), B.load_config(os.path.join(self.t, "config.json")), B.parse_now(NOW)
        r = turbo.bewerten(CALL, plan, cfg, now)
        self.assertTrue(r["ok"], r["gruende"])
        self.assertEqual((r["limit_eur"], r["stop_eur"], r["ziel_eur"]), (0.602, 0.485, 0.8))
        self.assertAlmostEqual(r["hebel"], 16.8, places=1)
        self.assertTrue(r["partner"])
        nah = turbo.bewerten(dict(CALL, knockout=98.5, basispreis=98.5, geld=0.24, brief=0.25), plan, cfg, now)
        self.assertTrue(any("so weit weg" in g for g in nah["gruende"]) or any("Hebel" in g for g in nah["gruende"]))
        vor = turbo.bewerten(dict(CALL, knockout=100.0, basispreis=100.0), plan, cfg, now)
        self.assertTrue(any("nicht hinter dem Stop" in g for g in vor["gruende"]))
        hebel = turbo.bewerten(dict(CALL, knockout=97.0, basispreis=97.0, geld=0.39, brief=0.40), plan, cfg, now)
        self.assertTrue(any("Hebel" in g for g in hebel["gruende"]))
        alt = turbo.bewerten(dict(CALL, zeit_utc="2026-12-07T07:00:00Z"), plan, cfg, now)
        self.assertTrue(any("aelter" in g for g in alt["gruende"]))

    def test_bester_nach_spread(self):
        self.long_plan()
        weit = dict(CALL, isin="DE000UC0CAL2", emittent="UniCredit", geld=0.57, brief=0.62)
        rows, best = turbo.auswaehlen({"basiswert": "SAP.DE", "kandidaten": [weit, CALL]}, self.j("plan.json"),
                                      B.load_config(os.path.join(self.t, "config.json")), B.parse_now(NOW))
        self.assertEqual(best["isin"], "DE000HS0CAL1")

    def test_falscher_basiswert(self):
        self.long_plan()
        code, out = run(turbo, ["kandidaten", "--datei", self.kandidaten([CALL], "RHM.DE"), "--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("RHM.DE", out)


class LongAblauf(Basis):
    def order(self):
        self.long_plan()
        run(turbo, ["kandidaten", "--datei", self.kandidaten([CALL]), "--now", NOW] + self.T)
        code, out = run(turbo, ["order", "--write", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        return self.j("orders.json")["orders"][0]

    def test_stueckzahl(self):
        o = self.order()
        # Risiko je Stueck 0,602 - 0,485 = 0,117; Partner: 2 x 0,99; (50 - 1,98) / 0,117 = 410
        self.assertEqual((o["stueck"], o["gebuehren_eur"], o["max_verlust_eur"]), (410, 1.98, 49.95))
        self.assertEqual((o["instrument"], o["art"], o["handelsplatz"]), ("turbo", "derivat", "gettex"))

    def test_risiko_turbo(self):
        o = self.order()
        cfg = B.load_config(os.path.join(self.t, "config.json"))
        stats = risk.day_stats({}, "2026-12-07")
        block, warn = risk.check_order(o, cfg, None, stats, B.parse_now(NOW))
        self.assertEqual(block, [])
        self.assertTrue(any("Totalverlust" in w for w in warn))
        self.assertTrue(any("Emittentenrisiko" in w for w in warn))
        block, _ = risk.check_order(o, dict(cfg, derivate_erlaubt=False), None, stats, B.parse_now(NOW))
        self.assertTrue(any("derivate_erlaubt" in b for b in block))
        block, _ = risk.check_order(o, cfg, None, stats, B.parse_now("2026-12-07 10:10"))
        self.assertTrue(any("Turbo-Kurs" in b for b in block))
        block, _ = risk.check_order(dict(o, knockout=99.0), cfg, None, stats, B.parse_now(NOW))
        self.assertTrue(any("so weit weg" in b for b in block))
        block, _ = risk.check_order(dict(o, typ="put"), cfg, None, stats, B.parse_now(NOW))
        self.assertTrue(any("long = Call" in b for b in block))
        block, _ = risk.check_order(dict(o, instrument=None), cfg, None, stats, B.parse_now(NOW))
        self.assertTrue(any("ohne Turbo-Angaben" in b for b in block))
        # Fenster richtet sich nach dem Basiswert: 16:45 Uhr ist nach 16:30
        block, _ = risk.check_order(o, cfg, None, stats, B.parse_now("2026-12-07 16:45"))
        self.assertTrue(any("Einstiegsfensters" in b for b in block))

    def test_papier_bis_steuer(self):
        self.order()
        run(risk, ["--now", NOW] + self.T)
        code, out = run(ticket, ["show", "--now", NOW] + self.T)
        self.assertIn("Turbo CALL auf SAP.DE", out)
        self.assertIn("Limit 0,602 EUR", out)
        self.assertIn("Stop-Loss danach 0,485 EUR", out)
        o = self.j("orders.json")["orders"][0]
        live = ticket.mcp_steps(o, dict(B.load_config(), modus="live"))
        self.assertTrue(any("Basisinformationsblatt des Turbos" in s for s in live))
        self.assertTrue(ticket.parse_yes("ja, 410 Stück, Limit 0,602", o)[0])
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        code, out = run(ticket, ["papier", "--index", "1", "--kurs", "0.602", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        pos = self.j("portfolio.json")["bestand"]["DE000HS0CAL1"]
        self.assertEqual((pos["stueck"], pos["art"], pos["handelsplatz"], pos["basiswert"]),
                         (410, "derivat", "gettex", "SAP.DE"))
        run(alarme, ["add", "--from-plan"] + self.T)
        rules = self.j("alerts.json")["alarme"]
        self.assertEqual([(r["symbol"], r["typ"], r["wert"]) for r in rules[:3]],
                         [("SAP.DE", "unter", 99.75), ("SAP.DE", "ueber", 102.9), ("SAP.DE", "ueber", 101.85)])
        self.assertTrue(all(r["produkt"] == "DE000HS0CAL1" for r in rules))
        code, out = run(ticket, ["stop", "--symbol", "DE000HS0CAL1"] + self.T)
        self.assertEqual(code, 0, out)
        o = self.j("orders.json")["orders"][0]
        self.assertEqual((o["stop_preis_eur"], o["art"], o["handelsplatz"]), (0.485, "derivat", "gettex"))
        code, out = run(ticket, ["fill", "--symbol", "DE000HS0CAL1", "--side", "sell", "--stueck", "410",
                                 "--kurs", "0.80", "--now", "2026-12-07 11:00"] + self.T)
        self.assertEqual(code, 0, out)
        t = self.j("journal.json")["trades"][0]
        # 410 x (0,80 - 0,602) - 2 x 0,99
        self.assertEqual((t["art"], t["ergebnis_eur"]), ("derivat", round(410 * 0.198 - 1.98, 2)))
        cfg = B.load_config(os.path.join(self.t, "config.json"))
        r = steuer.jahr([dict(t), {"datum": "2026-12-08", "art": "aktie", "ergebnis_eur": -100.0}], 2026,
                        dict(cfg, freistellungsauftrag_eur=0, sparerpauschbetrag_eur=0))
        self.assertIn("allgemein", json.dumps(r).lower())


class Isin(unittest.TestCase):
    def test_isin(self):
        self.assertTrue(B.ist_isin("DE000HS0CAL1"))
        self.assertFalse(B.ist_isin("SAP.DE"))
        self.assertFalse(B.ist_isin("AAPL"))

    def test_partner_gebuehr(self):
        cfg = B.load_config()
        self.assertEqual(B.order_gebuehr("gettex", 100, cfg, partner=True), 0.99)
        self.assertEqual(B.order_gebuehr("gettex", 300, dict(cfg, preismodell="prime"), partner=True), 0.0)
        self.assertEqual(B.order_gebuehr("gettex", 300, cfg, partner=False), 1.99)


if __name__ == "__main__":
    unittest.main()


class Takt(unittest.TestCase):
    """Pruefintervall: Aktien 15 Min., Knock-outs 5 Min., nah an Stop/Knock-out/Glattstellen 2 Min."""
    PLAN = {"symbol": "SAP.DE", "richtung": "long", "einstieg": 100.8, "stop": 99.75, "ziel": 102.9,
            "glatt_bis": "17:15"}
    TURBO = {"symbol": "DE000HS0CAL1", "stueck": 410, "instrument": "turbo", "basiswert": "SAP.DE",
             "richtung": "long", "knockout": 95.0, "hebel": 16.8, "stop_eur": 0.485, "stop_start_eur": 0.485}

    # Die Logik wird mit dem alten, engen Takt geprueft; die Standardwerte seit 1.6 prueft test_standard_takt_v16
    ALT = {"pruefen_aktie_min": 15, "pruefen_turbo_min": 5, "pruefen_kritisch_min": 2}

    def t(self, pos, kurs, now="2026-12-07 10:00", plan=None, **cfg):
        return alarme.takt(pos, self.PLAN if plan is None else plan, kurs, B.parse_now(now),
                           dict(B.load_config(), **dict(self.ALT, **cfg)))

    def test_standard_takt_v16(self):
        r = alarme.takt({"symbol": "SAP.DE", "stueck": 10}, self.PLAN, 100.9, B.parse_now("2026-12-07 10:00"), B.load_config())
        self.assertEqual(r["minuten"], 60)
        r = alarme.takt(self.TURBO, self.PLAN, 100.9, B.parse_now("2026-12-07 10:00"), B.load_config())
        self.assertEqual(r["minuten"], 60)
        r = alarme.takt(self.TURBO, self.PLAN, 100.2, B.parse_now("2026-12-07 10:00"), B.load_config())
        self.assertEqual((r["minuten"], r["stufe"]), (30, "kritisch"))

    def test_aktie_15_turbo_5(self):
        r = self.t({"symbol": "SAP.DE", "stueck": 10}, 100.9)
        self.assertEqual((r["minuten"], r["stufe"], r["aktionen"]), (15, "aktie", []))
        r = self.t(self.TURBO, 100.9)
        self.assertEqual((r["minuten"], r["stufe"], r["pruefungen_pro_tag"]), (5, "turbo", 96))
        self.assertAlmostEqual(r["ko_abstand_pct"], 5.85, places=2)

    def test_eng_am_stop_mit_hebel(self):
        # Hebel 16,8: unter 0,5R bis zum Stop wird es kritisch
        r = self.t(self.TURBO, 100.2)
        self.assertEqual((r["minuten"], r["stufe"]), (2, "kritisch"))
        r = self.t(dict(self.TURBO, hebel=8), 100.2)
        self.assertEqual(r["minuten"], 5)

    def test_knockout_nah_und_beruehrt(self):
        plan = dict(self.PLAN, stop=97.0, ziel=110.0)
        r = self.t(dict(self.TURBO, knockout=99.5), 100.8, plan=plan)
        self.assertEqual(r["minuten"], 2)
        self.assertTrue(any("Knock-out nur" in g for g in r["gruende"]))
        r = self.t(dict(self.TURBO, knockout=99.5), 99.4, plan=plan)
        self.assertTrue(any("KNOCK-OUT" in a for a in r["aktionen"]))
        self.assertEqual(r["stufe"], "jetzt handeln")

    def test_short_put(self):
        plan = {"symbol": "SAP.DE", "richtung": "short", "einstieg": 99.7, "stop": 100.5, "ziel": 98.1}
        put = dict(self.TURBO, richtung="short", knockout=105.0, hebel=12)
        r = self.t(put, 99.6, plan=plan)
        self.assertEqual(r["minuten"], 5)
        r = self.t(put, 98.9, plan=plan)
        self.assertTrue(any("Stop auf Einstand" in a for a in r["aktionen"]))

    def test_nachziehen_und_ziel(self):
        r = self.t(self.TURBO, 101.6)  # 0,76R: kurz vor +1R
        self.assertEqual(r["minuten"], 5)
        self.assertTrue(any("kurz vor" in g for g in r["gruende"]))
        r = self.t(self.TURBO, 101.9)
        self.assertTrue(any("Stop auf Einstand" in a for a in r["aktionen"]))
        r = self.t(dict(self.TURBO, stop_eur=0.61), 101.9)
        self.assertEqual(r["aktionen"], [])
        self.assertTrue(r["stop_nachgezogen"])
        r = self.t(self.TURBO, 103.0)
        self.assertTrue(any("ZIEL" in a for a in r["aktionen"]))

    def test_glattstellen(self):
        r = self.t({"symbol": "SAP.DE", "stueck": 10}, 100.9, now="2026-12-07 16:50")
        self.assertEqual(r["minuten"], 5)
        r = self.t(self.TURBO, 100.9, now="2026-12-07 17:05")
        self.assertEqual((r["minuten"], r["stufe"]), (2, "kritisch"))
        r = self.t(self.TURBO, 100.9, now="2026-12-07 17:14")
        self.assertEqual(r["minuten"], 1)
        r = self.t(self.TURBO, 100.9, now="2026-12-07 17:16")
        self.assertTrue(any("GLATTSTELLEN" in a for a in r["aktionen"]))

    def test_cli(self):
        tmp = tempfile.mkdtemp()
        try:
            T = ["--trader-dir", tmp]
            self.assertEqual(run(alarme, ["takt", "--now", "2026-12-07 10:00"] + T)[0], 2)
            B.write_json(os.path.join(tmp, "config.json"), self.ALT)
            B.write_json(os.path.join(tmp, "plan.json"), self.PLAN)
            pos = {k: v for k, v in self.TURBO.items() if k != "symbol"}
            B.write_json(os.path.join(tmp, "portfolio.json"), {"cash_eur": 10, "bestand": {"DE000HS0CAL1": pos}})
            code, out = run(alarme, ["takt", "--now", "2026-12-07 10:00"] + T)
            self.assertEqual(code, 1)
            self.assertIn("get_security_quote", out)
            B.write_json(os.path.join(tmp, "prices.json"),
                         {"kurse": {"SAP.DE": {"kurs": 100.9, "zeit_utc": "2026-12-07T08:58:00Z"}}})
            code, out = run(alarme, ["takt", "--now", "2026-12-07 10:00"] + T)
            self.assertEqual(code, 0, out)
            self.assertIn("naechste Pruefung in 5 Min. (10:05 Uhr)", out)
        finally:
            shutil.rmtree(tmp)
