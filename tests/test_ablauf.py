"""Der ganze Ablauf auf synthetischen Daten: SAP.DE am Montag, 7. Dezember 2026."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from _load import B, FIX, load, write_charts

scan = load("scalable-scanner", "scan")
entry = load("scalable-entry", "entry")
exit_ = load("scalable-exit", "exit")
tm = load("scalable-zeitmaschine", "zeitmaschine")
size = load("scalable-budget", "size")
risk = load("scalable-risiko", "check")
ticket = load("scalable-order", "ticket")
alarme = load("scalable-alarme", "alarme")
steuer = load("scalable-steuer", "steuer")
news = load("scalable-news", "news")

NOW = "2026-12-07 09:40"


def run(mod, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = mod.main(argv)
    return code, out.getvalue()


class Ablauf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.charts = os.path.join(self.tmp, "charts")
        write_charts(self.charts)
        self.t = os.path.join(self.tmp, "trader")
        self.T = ["--trader-dir", self.t]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def j(self, name):
        return B.read_json(os.path.join(self.t, name))

    def plan_and_size(self):
        run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        run(size, ["--write", "--now", NOW] + self.T)

    def test_scanner_findet_den_ausbruch(self):
        code, out = run(scan, ["orb", "--offline", self.charts, "--now", NOW, "--symbols", "SAP.DE,RHM.DE,AAPL"] + self.T)
        self.assertEqual(code, 0)
        self.assertIn("SAP.DE", out)
        self.assertIn("09:25 Uhr", out)
        self.assertNotIn("AAPL", out)  # US-Session hat noch nicht begonnen

    def test_entry_vor_ende_der_range_wartet(self):
        code, out = run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", "2026-12-07 09:10"] + self.T)
        self.assertEqual(code, 2)
        self.assertIn("WARTEN", out)

    def test_entry_vor_ausloesung_wartet(self):
        code, out = run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", "2026-12-07 09:24"] + self.T)
        self.assertEqual(code, 2)
        self.assertIn("100,50", out)

    def test_entry_ausgeloest(self):
        code, out = run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        e = self.j("entry.json")
        self.assertEqual((e["range_hoch"], e["range_tief"], e["einstieg"], e["ausgeloest_um"]),
                         (100.5, 99.0, 100.8, "09:25"))

    def test_plan(self):
        run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        code, out = run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        p = self.j("plan.json")
        self.assertEqual((p["stop"], p["ziel"], p["risiko_je_stueck"], p["glatt_bis"]), (99.75, 102.9, 1.05, "17:20"))
        self.assertIn("kein OCO", out)

    def test_plan_lehnt_stop_ueber_einstieg_ab(self):
        code, out = run(exit_, ["plan", "--symbol", "SAP.DE", "--einstieg", "100", "--stop", "101"] + self.T)
        self.assertEqual(code, 1)

    def test_zeitmaschine_ist_reproduzierbar(self):
        run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        plan = self.j("plan.json")
        bars = B.load_bars("SAP.DE", self.charts)
        now = B.parse_now(NOW)
        a = tm.run(plan, bars, now, B.load_config(), replays=500, seed=3)
        b = tm.run(plan, bars, now, B.load_config(), replays=500, seed=3)
        self.assertEqual(a["simulation"], b["simulation"])
        mc = a["simulation"]
        self.assertAlmostEqual(mc["ziel_zuerst"] + mc["stop_zuerst"] + mc["offen_bei_glatt"], 1.0, places=6)
        self.assertEqual(a["vergangene_sitzungen"], 39)
        self.assertEqual(a["glatt_bis"], "17:20")

    def test_budget_rechnet_gebuehren_ein(self):
        self.plan_and_size()
        o = self.j("orders.json")["orders"][0]
        self.assertEqual((o["stueck"], o["limit_eur"], o["gebuehren_eur"], o["max_verlust_eur"]), (36, 101.0, 3.98, 48.98))
        self.assertLessEqual(o["max_verlust_eur"], 50)
        self.assertEqual(o["handelsplatz"], "xetra")
        self.assertAlmostEqual(o["steuer_am_ziel_eur"], round((36 * 1.9 - 3.98) * 0.26375, 2), places=2)

    def test_budget_eix_prime_ist_guenstiger(self):
        os.makedirs(self.t, exist_ok=True)
        B.write_json(os.path.join(self.t, "config.json"), {"preismodell": "prime", "handelsplatz_de": "eix"})
        self.plan_and_size()
        o = self.j("orders.json")["orders"][0]
        self.assertEqual(o["gebuehren_eur"], 0.0)
        # 50 EUR / 1,25 EUR Risiko = 40 Stueck, gedeckelt auf 75 % des Budgets (3.750 EUR) -> 37
        self.assertEqual((o["stueck"], o["max_verlust_eur"]), (37, 46.25))

    def test_us_titel_braucht_wechselkurs(self):
        os.makedirs(self.t, exist_ok=True)
        B.write_json(os.path.join(self.t, "plan.json"), {"symbol": "AAPL", "einstieg": 280.0, "stop": 277.0,
                                                          "ziel": 286.0, "glatt_bis": "15:50"})
        code, out = run(size, ["--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("eurusd", out)
        code, out = run(size, ["--now", NOW, "--eurusd", "1.08", "--json"] + self.T)
        self.assertEqual(code, 0, out)
        o = json.loads(out)["orders"][0]
        self.assertEqual(o["handelsplatz"], "gettex")
        self.assertAlmostEqual(o["stop_eur"], round(277 / 1.08, 2))

    def test_risiko_pass_und_block(self):
        self.plan_and_size()
        code, out = run(risk, ["--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)
        code, out = run(risk, ["--now", "2026-12-07 08:30"] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("geschlossen", out)
        code, out = run(risk, ["--now", "2026-12-07 16:45"] + self.T)
        self.assertIn("Einstiegsfensters", out)

    def test_risiko_blockt_us_auf_xetra(self):
        o = {"symbol": "AAPL", "side": "buy", "stueck": 5, "ordertyp": "limit", "limit_eur": 260.0,
             "stop_eur": 257.0, "ziel_eur": 268.0, "handelsplatz": "xetra"}
        block, _ = risk.check_order(o, B.load_config(), None, risk.day_stats({}, "2026-12-07"),
                                    B.parse_now("2026-12-07 16:00"))
        self.assertTrue(any("gettex" in b for b in block))

    def test_risiko_tageslimit_und_verkauf_geht_immer(self):
        cfg = B.load_config()
        stats = {"trades": 1, "orders": 1, "realisiert": -120.0, "offenes_risiko": 0.0, "fingerprints": set()}
        buy = {"symbol": "SAP.DE", "side": "buy", "stueck": 36, "ordertyp": "limit", "limit_eur": 101.0,
               "stop_eur": 99.75, "ziel_eur": 102.9, "handelsplatz": "xetra"}
        block, _ = risk.check_order(buy, cfg, None, stats, B.parse_now(NOW))
        self.assertTrue(any("Tagesrisiko" in b for b in block))
        sell = {"symbol": "SAP.DE", "side": "sell", "stueck": 36, "ordertyp": "market", "handelsplatz": "xetra"}
        pf = {"cash_eur": 1000, "bestand": {"SAP.DE": {"stueck": 36}}}
        block, _ = risk.check_order(sell, cfg, pf, stats, B.parse_now("2026-12-07 17:25"))
        self.assertEqual(block, [])
        block, _ = risk.check_order(dict(sell, stueck=40), cfg, pf, stats, B.parse_now(NOW))
        self.assertTrue(any("Leerverkauf" in b for b in block))

    def test_ja_regeln(self):
        o = {"symbol": "SAP.DE", "side": "buy", "stueck": 36, "ordertyp": "limit", "limit_eur": 101.0,
             "stop_eur": 99.75, "handelsplatz": "xetra"}
        self.assertTrue(ticket.parse_yes("ja", o)[0])
        self.assertTrue(ticket.parse_yes("Ja, 36 Stück SAP.DE", o)[0])
        self.assertTrue(ticket.parse_yes("ja, Limit 101,00", o)[0])
        for no in ("ja, 36 Stück, Limit 150", "ok", "passt", "ja?", "ja, aber erst um 10", "ja alle", "ja, 31 Stück", "", "jein",
                   "ja, wenn der Kurs hält", "ja RHM.DE"):
            self.assertFalse(ticket.parse_yes(no, o, ["SAP.DE", "RHM.DE"])[0], no)

    def test_cash_wird_ueber_mehrere_orders_reserviert(self):
        o = {"symbol": "SAP.DE", "side": "buy", "stueck": 10, "ordertyp": "limit", "limit_eur": 300.0,
             "stop_eur": 299.0, "ziel_eur": 303.0, "handelsplatz": "xetra"}
        cfg = dict(B.load_config(), max_trades_pro_tag=5, max_position_pct=100)
        doc = risk.run([o, dict(o, symbol="SIE.DE")], cfg, None, {}, B.parse_now(NOW))
        self.assertEqual([v["urteil"] for v in doc["urteile"]], ["PASS", "BLOCK"])
        self.assertIn("freiem Cash", doc["urteile"][1]["gruende"][0])

    def test_alter_pass_reicht_nicht_fuer_das_ja(self):
        self.plan_and_size()
        run(risk, ["--now", NOW] + self.T)
        code, out = run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", "2026-12-07 10:00"] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("VERALTET", out)

    def test_ticket_ablauf_papier_bis_steuer(self):
        self.plan_and_size()
        run(risk, ["--now", NOW] + self.T)
        code, out = run(ticket, ["show", "--now", NOW] + self.T)
        self.assertIn("BEREIT", out)
        code, out = run(ticket, ["papier", "--index", "1", "--kurs", "100.85", "--now", NOW] + self.T)
        self.assertEqual(code, 1)  # ohne Ja keine Ausfuehrung
        code, out = run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        code, out = run(ticket, ["papier", "--index", "1", "--kurs", "100.85", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        pf = self.j("portfolio.json")
        self.assertEqual(pf["bestand"]["SAP.DE"]["stueck"], 36)
        self.assertAlmostEqual(pf["cash_eur"], 5000 - 36 * 100.85 - 1.99, places=2)
        code, out = run(ticket, ["show", "--now", NOW] + self.T)
        self.assertIn("ERLEDIGT", out)
        # gleiche Order noch einmal: Duplikat
        code, out = run(risk, ["--now", "2026-12-07 09:45"] + self.T)
        self.assertIn("Duplikat", out)
        code, out = run(ticket, ["stop", "--symbol", "SAP.DE"] + self.T)
        self.assertIn("Stop 99,75", out)
        code, out = run(risk, ["--now", "2026-12-07 09:45"] + self.T)
        self.assertEqual(code, 0, out)
        code, out = run(ticket, ["fill", "--symbol", "SAP.DE", "--side", "sell", "--stueck", "36", "--kurs", "102.9",
                                 "--now", "2026-12-07 11:00"] + self.T)
        self.assertIn("69,82", out)
        trades = self.j("journal.json")["trades"]
        self.assertEqual(trades[0]["ergebnis_eur"], 69.82)
        self.assertEqual(trades[0]["gebuehren_eur"], 3.98)

    def test_alarme(self):
        self.plan_and_size()
        run(alarme, ["add", "--from-plan"] + self.T)
        rules = self.j("alerts.json")["alarme"]
        self.assertEqual([r["typ"] for r in rules], ["stop", "ziel", "einstand", "verfall", "glatt"])
        self.assertEqual(rules[2]["wert"], 102.25)  # Limit 101,00 + 1R (1,25)
        kurse = os.path.join(self.tmp, "kurse.json")
        B.write_json(kurse, {"kurse": {"SAP.DE": {"kurs": 103.0, "zeit_utc": "2026-12-07T10:00:00Z"}}})
        code, out = run(alarme, ["check", "--offline", kurse, "--now", "2026-12-07 11:00"] + self.T)
        self.assertEqual(code, 0)
        self.assertIn("ZIEL", out)
        self.assertIn("+1R", out)
        code, out = run(alarme, ["check", "--offline", kurse, "--now", "2026-12-07 11:05"] + self.T)
        self.assertEqual(code, 2)  # klingelt nur einmal
        code, out = run(alarme, ["check", "--offline", kurse, "--now", "2026-12-07 17:21"] + self.T)
        self.assertIn("GLATTSTELLEN", out)

    def test_news_markiert(self):
        rows, errors = news.collect(["SAP.DE"], B.parse_now("2026-12-07 09:00"), 24, os.path.join(FIX, "news"))
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0]["stark"])
        tags = {t for r in rows for t in r["tags"]}
        self.assertTrue({"prognose", "zahlen", "rating", "adhoc", "kapitalmassnahme"} <= tags)


class TagesSetups(unittest.TestCase):
    def test_ausbruch_und_flagge(self):
        closes = [100 + i * 0.1 for i in range(40)]
        self.assertIn("ausbruch_20t", scan.daily_setups(closes))
        flag = [100.0] * 25 + [100 + i * 1.5 for i in range(10)] + [115, 115.5, 114.8, 115.2, 115.1]
        self.assertIn("bull_flag", scan.daily_setups(flag))

    def test_ueberverkauft(self):
        closes = [100 - i * 1.0 for i in range(40)]
        self.assertIn("ueberverkauft", scan.daily_setups(closes))
        self.assertIn("rebound", scan.daily_setups(closes + [closes[-1] + 0.5]))

    def test_daily_scan_offline(self):
        tmp = tempfile.mkdtemp()
        try:
            from _load import daily
            B.write_json(os.path.join(tmp, "SAP.DE.json"), daily([100 + i * 0.2 for i in range(45)]))
            code, out = run(scan, ["daily", "--symbols", "SAP.DE", "--offline", tmp, "--now", "2026-12-07 08:00",
                                   "--trader-dir", os.path.join(tmp, "t"), "--min-umsatz", "0"])
            self.assertEqual(code, 0, out)
            self.assertIn("20-Tage-Hoch", out)
        finally:
            shutil.rmtree(tmp)


class Steuer(unittest.TestCase):
    cfg = dict(B.DEFAULT_CONFIG, freistellungsauftrag_eur=0)

    def test_gewinn(self):
        r = steuer.jahr([{"datum": "2026-03-01", "ergebnis_eur": 1000, "art": "aktie"}], 2026, self.cfg)
        self.assertEqual(r["steuer_geschaetzt_eur"], 263.75)

    def test_aktienverluste_nur_gegen_aktiengewinne(self):
        trades = [{"datum": "2026-03-01", "ergebnis_eur": -500, "art": "aktie"},
                  {"datum": "2026-03-02", "ergebnis_eur": 1000, "art": "sonstige"}]
        r = steuer.jahr(trades, 2026, self.cfg)
        self.assertEqual(r["steuerpflichtig_eur"], 1000)
        self.assertEqual(r["verlusttopf_aktien_eur"], 500)

    def test_allgemeine_verluste_gegen_alles(self):
        trades = [{"datum": "2026-03-01", "ergebnis_eur": 1000, "art": "aktie"},
                  {"datum": "2026-03-02", "ergebnis_eur": -400, "art": "sonstige"}]
        self.assertEqual(steuer.jahr(trades, 2026, self.cfg)["steuerpflichtig_eur"], 600)

    def test_teilfreistellung_und_freibetrag(self):
        cfg = dict(self.cfg, freistellungsauftrag_eur=1000)
        r = steuer.jahr([{"datum": "2026-03-01", "ergebnis_eur": 2000, "art": "etf"}], 2026, cfg)
        self.assertEqual(r["steuerpflichtig_eur"], 1400)
        self.assertEqual(r["steuer_geschaetzt_eur"], 105.5)  # 100,00 KapESt + 5,50 Soli

    def test_vortrag_und_jahr(self):
        cfg = dict(self.cfg, verlusttopf_aktien_vortrag_eur=300)
        trades = [{"datum": "2025-12-01", "ergebnis_eur": 5000, "art": "aktie"},
                  {"datum": "2026-03-01", "ergebnis_eur": 1000, "art": "aktie"}]
        self.assertEqual(steuer.jahr(trades, 2026, cfg)["steuerpflichtig_eur"], 700)

    def test_kirchensteuer(self):
        self.assertEqual(steuer.abgeltung(1000, 9), 244.49 + 13.44 + 22.0)

    def test_marginal(self):
        r = steuer.marginal([], 2026, self.cfg, 100.0)
        self.assertEqual(r["bleibt_eur"], 73.63)


if __name__ == "__main__":
    unittest.main()
