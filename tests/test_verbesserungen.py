"""Version 1.1: Scalable als Kursquelle, Spread-Pruefung, Stop nachziehen,
Zeitmaschine nach Gebuehren, Journal-Auswertung."""

import contextlib
import io
import os
import shutil
import tempfile
import time
import unittest

from _load import B, load, write_charts

entry = load("scalable-entry", "entry")
exit_ = load("scalable-exit", "exit")
tm = load("scalable-zeitmaschine", "zeitmaschine")
size = load("scalable-budget", "size")
risk = load("scalable-risiko", "check")
ticket = load("scalable-order", "ticket")
alarme = load("scalable-alarme", "alarme")
journal = load("scalable-journal", "journal")

NOW = "2026-12-07 09:40"
BUY = {"symbol": "SAP.DE", "side": "buy", "stueck": 36, "ordertyp": "limit", "limit_eur": 101.0,
       "stop_eur": 99.75, "ziel_eur": 102.9, "handelsplatz": "xetra"}


def run(mod, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = mod.main(argv)
    return code, out.getvalue()


def no_net(url, timeout=20):
    raise AssertionError("Netz darf hier nicht gefragt werden: %s" % url)


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.charts = os.path.join(self.tmp, "charts")
        self.docs = write_charts(self.charts)
        self.t = os.path.join(self.tmp, "trader")
        self.T = ["--trader-dir", self.t]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def j(self, name):
        return B.read_json(os.path.join(self.t, name))


class Kursquelle(Tmp):
    def test_frische_scalable_datei_vor_yahoo(self):
        B.write_json(B.kerzen_datei("SAP.DE", self.t), self.docs["SAP.DE"])
        bars = B.kerzen("SAP.DE", B.load_config(), None, self.t, getter=no_net)
        self.assertGreater(len(bars), 100)

    def test_alte_datei_auto_faellt_auf_yahoo_zurueck(self):
        path = B.kerzen_datei("SAP.DE", self.t)
        B.write_json(path, self.docs["SAP.DE"])
        old = time.time() - 3600
        os.utime(path, (old, old))
        calls = []

        def fake(url, timeout=20):
            calls.append(url)
            import json
            return json.dumps(self.docs["SAP.DE"])
        B.kerzen("SAP.DE", B.load_config(), None, self.t, getter=fake)
        self.assertEqual(len(calls), 1)
        with self.assertRaises(B.BoersenFehler) as e:
            B.kerzen("SAP.DE", dict(B.load_config(), quelle="scalable"), None, self.t, getter=no_net)
        self.assertIn("get_security_chart", str(e.exception))

    def test_scalable_ohne_datei_erklaert_den_weg(self):
        with self.assertRaises(B.BoersenFehler) as e:
            B.kerzen("RHM.DE", dict(B.load_config(), quelle="scalable"), None, self.t, getter=no_net)
        self.assertIn("trader", str(e.exception))
        self.assertIn("kurse", str(e.exception))

    def test_entry_liest_trader_kurse(self):
        B.write_json(B.kerzen_datei("SAP.DE", self.t), self.docs["SAP.DE"])
        r = entry.check("SAP.DE", B.parse_now(NOW), B.load_config(), getter=no_net, trader_dir=self.t)
        self.assertEqual(r["status"], "ausgeloest")

    def test_alarme_nimmt_scalable_kurs_in_eur(self):
        cfg = dict(B.load_config(), eurusd=1.10)
        prices = {"kurse": {"AAPL": {"kurs": 250.0, "waehrung": "EUR", "zeit_utc": "2026-12-07T15:00:00Z"}}}
        q, err, fetched = alarme.get_quotes(["AAPL"], cfg=cfg, prices=prices, now=B.parse_now("2026-12-07 16:05"),
                                            getter=no_net)
        self.assertEqual(err, [])
        self.assertEqual(fetched, {})
        self.assertEqual(alarme.eur_kurs(q["AAPL"], "AAPL", cfg), 250.0)  # nicht noch einmal umrechnen
        rule = {"id": 1, "symbol": "AAPL", "typ": "ziel", "wert": 249.0}
        self.assertTrue(alarme.rings(rule, q["AAPL"], B.parse_now("2026-12-07 16:05"), cfg))

    def test_alarme_scalable_modus_ohne_kurs(self):
        cfg = dict(B.load_config(), quelle="scalable")
        q, err, _ = alarme.get_quotes(["SAP.DE"], cfg=cfg, prices={}, now=B.parse_now(NOW), getter=no_net)
        self.assertEqual(q, {})
        self.assertIn("get_security_quote", err[0])


class Spread(unittest.TestCase):
    def stats(self):
        return risk.day_stats({}, "2026-12-07")

    def test_enger_spread_passt(self):
        prices = {"kurse": {"SAP.DE": {"kurs": 100.9, "geld": 100.88, "brief": 100.92, "zeit_utc": "2026-12-07T08:38:00Z"}}}
        block, warn = risk.check_order(BUY, B.load_config(), None, self.stats(), B.parse_now(NOW), prices)
        self.assertEqual(block, [])

    def test_breiter_spread_blockt(self):
        # 0,3 % Spread auf 3.636 EUR = 10,90 EUR, gut 22 % von 48,98 EUR -> Hinweis; 0,5 % -> BLOCK
        prices = {"kurse": {"SAP.DE": {"kurs": 100.9, "geld": 100.65, "brief": 101.15, "zeit_utc": "2026-12-07T08:38:00Z"}}}
        block, _ = risk.check_order(BUY, B.load_config(), None, self.stats(), B.parse_now(NOW), prices)
        self.assertTrue(any("Spread" in b for b in block), block)
        prices["kurse"]["SAP.DE"].update(geld=100.75, brief=101.05)
        block, warn = risk.check_order(BUY, B.load_config(), None, self.stats(), B.parse_now(NOW), prices)
        self.assertEqual(block, [])
        self.assertTrue(any("Spread" in w for w in warn), warn)

    def test_alter_kurs_zaehlt_nicht_und_live_blockt(self):
        prices = {"kurse": {"SAP.DE": {"kurs": 100.9, "geld": 100.0, "brief": 102.0, "zeit_utc": "2026-12-07T07:00:00Z"}}}
        cfg = dict(B.load_config(), modus="live")
        block, warn = risk.check_order(BUY, cfg, None, self.stats(), B.parse_now(NOW), prices)
        self.assertEqual([b for b in block if "Spread" in b and "ungeprueft" not in b], [])
        self.assertTrue(any("Spread ungeprueft" in b for b in block))  # live: ohne frischen Scalable-Kurs kein PASS
        block, warn = risk.check_order(BUY, dict(cfg, kurs_pflicht_live=False), None, self.stats(), B.parse_now(NOW), prices)
        self.assertTrue(any("Spread ungeprueft" in w for w in warn))


class Nachziehen(Tmp):
    def setUp(self):
        super().setUp()
        run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        run(size, ["--write", "--now", NOW] + self.T)
        run(risk, ["--now", NOW] + self.T)
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        code, out = run(ticket, ["papier", "--index", "1", "--kurs", "100.85", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        run(alarme, ["add", "--from-plan"] + self.T)
        code, out = run(ticket, ["stop", "--symbol", "SAP.DE"] + self.T)
        self.assertEqual(code, 0, out)

    def test_stop_auf_einstand(self):
        code, out = run(ticket, ["nachziehen", "--symbol", "SAP.DE", "--now", "2026-12-07 10:30"] + self.T)
        self.assertEqual(code, 0, out)
        o = self.j("orders.json")["orders"][0]
        # Einstand 100,85 + (1,99 Kauf + 1,99 Verkauf) / 36 = 100,9606 -> 100,97
        self.assertEqual((o["ordertyp"], o["stop_preis_eur"], o["stueck"]), ("stop", 100.97, 36))
        stops = [r["wert"] for r in self.j("alerts.json")["alarme"] if r["typ"] == "stop"]
        self.assertEqual(stops, [100.97])
        self.assertEqual(self.j("portfolio.json")["bestand"]["SAP.DE"]["stop_eur"], 100.97)

    def test_nur_nach_oben(self):
        code, out = run(ticket, ["nachziehen", "--symbol", "SAP.DE", "--stop", "99.5"] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("nur nach oben", out)

    def test_nicht_ueber_den_kurs(self):
        B.write_json(os.path.join(self.t, "prices.json"), {"kurse": {"SAP.DE": {
            "kurs": 101.0, "geld": 100.95, "brief": 101.05, "waehrung": "EUR", "zeit_utc": "2026-12-07T09:29:00Z"}}})
        code, out = run(ticket, ["nachziehen", "--symbol", "SAP.DE", "--stop", "101.2",
                                 "--now", "2026-12-07 10:30"] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("sofort", out)

    def test_neuer_stop_hat_eigenen_fingerabdruck(self):
        a = {"symbol": "SAP.DE", "side": "sell", "stueck": 36, "ordertyp": "stop", "stop_preis_eur": 99.75,
             "handelsplatz": "xetra"}
        self.assertNotEqual(B.fingerprint(a), B.fingerprint(dict(a, stop_preis_eur=100.97)))

    def test_journal_bekommt_risiko_und_modus(self):
        run(ticket, ["fill", "--symbol", "SAP.DE", "--side", "sell", "--stueck", "36", "--kurs", "102.9",
                     "--now", "2026-12-07 11:00"] + self.T)
        t = self.j("journal.json")["trades"][0]
        self.assertEqual((t["risiko_eur"], t["modus"]), (48.98, "papier"))


class Zeitmaschine(Tmp):
    def test_netto_nach_gebuehren(self):
        run(entry, ["check", "SAP.DE", "--offline", self.charts, "--now", NOW] + self.T)
        run(exit_, ["plan", "--write", "--now", NOW] + self.T)
        plan = self.j("plan.json")
        doc = tm.run(plan, B.load_bars("SAP.DE", self.charts), B.parse_now(NOW), B.load_config(), replays=300, seed=3)
        mc = doc["simulation"]
        # Plan: Einstieg 100,80, Stop 99,75 -> 1,05 je Stueck; 75 % von 5.000 EUR deckeln auf 37 Stueck
        self.assertAlmostEqual(mc["gebuehren_r"], round(3.98 / (37 * 1.05), 3), places=3)
        self.assertAlmostEqual(mc["r_mittel_netto"], round(mc["r_mittel"] - mc["gebuehren_r"], 3), places=3)
        self.assertIsNotNone(doc["historie"]["r_summe_netto"])

    def test_us_ohne_kurs_bleibt_brutto(self):
        plan = {"symbol": "AAPL", "einstieg": 280.0, "stop": 277.0}
        self.assertIsNone(tm.gebuehren_in_r(plan, B.load_config()))


class Journal(unittest.TestCase):
    TRADES = [
        {"datum": "2026-11-30", "ergebnis_eur": 60.0, "gebuehren_eur": 3.98, "risiko_eur": 50.0, "modus": "papier"},
        {"datum": "2026-12-01", "ergebnis_eur": -50.0, "gebuehren_eur": 3.98, "risiko_eur": 50.0, "modus": "papier"},
        {"datum": "2026-12-02", "ergebnis_eur": -30.0, "gebuehren_eur": 3.98, "risiko_eur": 50.0, "modus": "papier"},
        {"datum": "2026-12-03", "ergebnis_eur": 100.0, "gebuehren_eur": 3.98, "risiko_eur": 50.0, "modus": "papier"},
        {"datum": "2026-12-04", "ergebnis_eur": 20.0, "gebuehren_eur": 1.98, "modus": "live"},
    ]

    def test_kennzahlen(self):
        st = journal.auswerten(journal.auswahl(self.TRADES, modus="papier"))
        self.assertEqual((st["trades"], st["gewinner"], st["verlierer"]), (4, 2, 2))
        self.assertEqual(st["ergebnis_eur"], 80.0)
        self.assertEqual(st["profitfaktor"], 2.0)
        self.assertEqual(st["max_drawdown_eur"], 80.0)
        self.assertEqual(st["laengste_verlustserie"], 2)
        self.assertEqual(st["erwartung_r"], 0.4)
        self.assertEqual(st["gebuehren_eur"], 15.92)
        self.assertEqual(set(st["monate"]), {"2026-11", "2026-12"})

    def test_filter_und_alte_eintraege(self):
        self.assertEqual(len(journal.auswahl(self.TRADES, modus="live")), 1)
        self.assertEqual(len(journal.auswahl(self.TRADES, jahr=2026, monat=12)), 4)
        self.assertEqual(len(journal.auswahl([{"datum": "2026-12-01", "ergebnis_eur": 1}], modus="papier")), 1)
        st = journal.auswerten(journal.auswahl(self.TRADES, modus="live"))
        self.assertEqual((st["trades_mit_r"], st["erwartung_r"]), (0, None))

    def test_live_check(self):
        cfg = B.load_config()
        checks = journal.live_check(journal.auswerten(journal.auswahl(self.TRADES, modus="papier")), cfg)
        self.assertEqual([ok for _, ok, _ in checks], [False, True, True, True])

    def test_cli(self):
        tmp = tempfile.mkdtemp()
        try:
            B.write_json(os.path.join(tmp, "journal.json"), {"trades": self.TRADES})
            code, out = run(journal, ["--modus", "papier", "--trader-dir", tmp])
            self.assertEqual(code, 0, out)
            self.assertIn("Trefferquote 50,0 %", out)
            self.assertIn("Live-Check", out)
            code, out = run(journal, ["--trader-dir", os.path.join(tmp, "leer")])
            self.assertIn("keine abgeschlossenen Trades", out)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
