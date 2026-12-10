import datetime
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _load import ROOT, B, load, write_charts

R = load("scalable-routine", "routine")


def bar(t, o, h, l, c):
    return (t, o, h, l, c, 1000)


class Routine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.charts = os.path.join(self.tmp, "charts")
        write_charts(self.charts)
        self.td = os.path.join(self.tmp, "trader")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args):
        return R.main(list(args) + ["--offline", self.charts, "--trader-dir", self.td])

    def journal(self):
        with open(os.path.join(self.td, "journal.json")) as fh:
            return json.load(fh)["trades"]

    def test_beispieltag_wird_papier_gebucht(self):
        self.assertEqual(self.run_cli("tag", "--datum", "2026-12-07", "--symbols", "SAP.DE",
                                      "--now", "2026-12-07 18:00"), 0)
        t = self.journal()
        self.assertEqual(len(t), 1)
        sap = t[0]
        self.assertEqual(sap["symbol"], "SAP.DE")
        self.assertEqual(sap["modus"], "papier")
        self.assertEqual(sap["quelle"], "scalable-routine")
        self.assertEqual(sap["stueck"], 36)          # wie scalable-budget im Beispiel
        self.assertEqual(sap["kauf_um"], "09:25")    # Kerze nach dem Schluss der Ausloesekerze
        self.assertIn(sap["ausstieg"], ("stop", "ziel", "glatt"))
        self.assertLessEqual(-sap["ergebnis_eur"], sap["risiko_eur"] * 1.2)
        self.assertTrue(os.path.exists(os.path.join(self.td, "routine", "2026-12-07.md")))

    def test_kein_tag_doppelt(self):
        self.run_cli("tag", "--datum", "2026-12-07", "--symbols", "SAP.DE", "--now", "2026-12-07 18:00")
        self.run_cli("tag", "--datum", "2026-12-07", "--symbols", "SAP.DE", "--now", "2026-12-07 18:00")
        self.assertEqual(len(self.journal()), 1)

    def test_heute_erst_nach_handelsschluss(self):
        heute = datetime.date(2026, 12, 7)
        self.assertNotIn(heute, R.offene_tage(B.parse_now("2026-12-07 16:00"), self.td))
        self.assertIn(heute, R.offene_tage(B.parse_now("2026-12-07 17:30"), self.td))

    def test_nachholen_seit_letztem_tag(self):
        os.makedirs(os.path.join(self.td, "routine"))
        R.markiere(self.td, datetime.date(2026, 12, 3))
        R.markiere(self.td, datetime.date(2026, 12, 2))
        tage = R.offene_tage(B.parse_now("2026-12-08 18:00"), self.td)
        self.assertEqual(tage, [datetime.date(2026, 12, 4), datetime.date(2026, 12, 7), datetime.date(2026, 12, 8)])

    def test_luecke_bucht_nichts_und_bleibt_offen(self):
        args = ("tag", "--datum", "2026-12-07", "--symbols", "SAP.DE,FEHLT.DE", "--now", "2026-12-07 18:00")
        self.assertEqual(self.run_cli(*args), 0)
        self.assertFalse(os.path.exists(os.path.join(self.td, "journal.json")))
        self.assertIn(datetime.date(2026, 12, 7), R.offene_tage(B.parse_now("2026-12-08 12:00"), self.td))
        self.assertEqual(self.run_cli(*(args + ("--trotz-luecken",))), 0)
        self.assertEqual(len(self.journal()), 1)

    def test_alter_tag_online_abgelehnt(self):
        self.assertEqual(R.main(["tag", "--datum", "2026-10-01", "--now", "2026-12-07 18:00",
                                 "--trader-dir", self.td]), 1)

    def test_feiertag(self):
        rep = R.spiele_tag(datetime.date(2026, 12, 25), B.load_config("/nicht/da"), None, [], self.td)
        self.assertFalse(rep["handelstag"])

    def test_live_bricht_ab(self):
        os.makedirs(self.td)
        with open(os.path.join(self.td, "config.json"), "w") as fh:
            json.dump({"modus": "live"}, fh)
        self.assertEqual(self.run_cli("tag", "--datum", "2026-12-07", "--now", "2026-12-07 18:00"), 2)
        self.assertFalse(os.path.exists(os.path.join(self.td, "journal.json")))

    def test_keine_daten_ist_fehler(self):
        self.assertEqual(self.run_cli("tag", "--datum", "2026-12-08", "--symbols", "SAP.DE",
                                      "--now", "2026-12-08 18:00"), 1)


class Ausfuehrung(unittest.TestCase):
    """Kerze fuer Kerze: Limit, Luecke, Stop und Ziel in einer Kerze, Glattstellen."""

    T0 = B.berlin_to_utc(B.DT(2026, 12, 7, 9, 25))
    ORDER = {"limit_eur": 101.0, "stop_eur": 99.75, "ziel_eur": 102.9}
    GLATT = B.berlin_to_utc(B.DT(2026, 12, 7, 17, 20))

    def k(self, n, *ohlc):
        return bar(self.T0 + B.TD(minutes=5 * n), *ohlc)

    def test_limit_nicht_erreicht(self):
        self.assertIsNone(R.ausfuehren(self.ORDER, [self.k(0, 101.5, 102, 101.2, 101.8)], self.T0, self.GLATT, 0))

    def test_stop_vor_ziel_in_einer_kerze(self):
        f = R.ausfuehren(self.ORDER, [self.k(0, 100.8, 101, 100.5, 100.9), self.k(1, 101, 103, 99.5, 102)],
                         self.T0, self.GLATT, 0)
        self.assertEqual((f["ausstieg"], f["verkauf"]), ("stop", 99.75))

    def test_luecke_unter_stop(self):
        f = R.ausfuehren(self.ORDER, [self.k(0, 100.8, 101, 100.5, 100.9), self.k(1, 99.0, 99.5, 98.5, 99.2)],
                         self.T0, self.GLATT, 0)
        self.assertEqual((f["ausstieg"], f["verkauf"]), ("stop", 99.0))

    def test_ziel(self):
        f = R.ausfuehren(self.ORDER, [self.k(0, 100.8, 101, 100.5, 100.9), self.k(1, 101, 103, 100.9, 102.5)],
                         self.T0, self.GLATT, 0)
        self.assertEqual((f["ausstieg"], f["verkauf"]), ("ziel", 102.9))

    def test_glattstellen_mit_schlupf(self):
        bars = [self.k(0, 100.8, 101, 100.5, 100.9), self.k(1, 101, 101.2, 100.8, 101.1),
                self.k(2, 101.1, 101.3, 101.0, 101.2)]
        f = R.ausfuehren(self.ORDER, bars, self.T0, self.T0 + B.TD(minutes=10), 0.001)
        self.assertEqual(f["ausstieg"], "glatt")
        self.assertAlmostEqual(f["verkauf"], 101.1 * 0.999)


class Geplant(unittest.TestCase):
    def test_skript_ist_gueltiges_bash(self):
        r = subprocess.run(["bash", "-n", os.path.join(ROOT, "scalable-routine", "geplant.sh")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_keine_order_tools(self):
        for name in ("geplant.sh", "routine.py"):
            with open(os.path.join(ROOT, "scalable-routine", name), encoding="utf-8") as fh:
                text = fh.read()
            for word in ("submit_buy_order", "submit_sell_order", "ticket.py"):
                self.assertNotIn(word, text, name)


if __name__ == "__main__":
    unittest.main()
