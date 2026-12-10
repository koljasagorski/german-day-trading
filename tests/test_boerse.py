import datetime
import unittest

from _load import B

DT = datetime.datetime
D = datetime.date


class Uhr(unittest.TestCase):
    def test_winterzeit_und_sommerzeit(self):
        self.assertEqual(B.berlin_to_utc(DT(2026, 12, 7, 9, 0)), DT(2026, 12, 7, 8, 0))
        self.assertEqual(B.berlin_to_utc(DT(2026, 7, 7, 9, 0)), DT(2026, 7, 7, 7, 0))

    def test_umstellung_eu_letzter_sonntag(self):
        self.assertEqual(B.berlin_offset(DT(2026, 3, 29, 0, 59)), datetime.timedelta(hours=1))
        self.assertEqual(B.berlin_offset(DT(2026, 3, 29, 1, 0)), datetime.timedelta(hours=2))
        self.assertEqual(B.berlin_offset(DT(2026, 10, 25, 1, 0)), datetime.timedelta(hours=1))

    def test_nyse_oeffnet_meist_1530_berlin(self):
        s = B.session(D(2026, 12, 7), "us")
        self.assertEqual(B.fmt_berlin(s[0]), "15:30")
        self.assertEqual(B.fmt_berlin(s[1]), "22:00")

    def test_versetzte_zeitumstellung_1430(self):
        # 16.3.2026: USA schon Sommerzeit, Europa noch nicht
        s = B.session(D(2026, 3, 16), "us")
        self.assertEqual(B.fmt_berlin(s[0]), "14:30")

    def test_parse_now(self):
        self.assertEqual(B.parse_now("2026-12-07 09:20"), DT(2026, 12, 7, 8, 20))
        self.assertEqual(B.parse_now("2026-12-07 09:20Z"), DT(2026, 12, 7, 9, 20))
        with self.assertRaises(B.BoersenFehler):
            B.parse_now("morgen")


class Kalender(unittest.TestCase):
    def test_xetra_feiertage(self):
        for d in ("2026-04-03", "2026-04-06", "2026-05-01", "2026-12-24", "2026-12-25", "2026-12-31",
                  "2027-03-26", "2027-03-29"):
            self.assertFalse(B.is_handelstag(D.fromisoformat(d)), d)

    def test_kein_feiertag_an_der_boerse(self):
        for d in ("2026-05-14", "2026-05-25", "2026-10-05"):  # Himmelfahrt, Pfingstmontag, normaler Montag
            self.assertTrue(B.is_handelstag(D.fromisoformat(d)), d)
        self.assertTrue(B.is_handelstag(D(2026, 5, 25), "de"))
        self.assertFalse(B.is_handelstag(D(2026, 5, 25), "us"))  # Memorial Day

    def test_jahresschlussboerse(self):
        s = B.session(D(2026, 12, 30), "de")
        self.assertEqual(B.fmt_berlin(s[1]), "14:00")
        w = B.venue_window(D(2026, 12, 30), "gettex")
        self.assertEqual(B.fmt_berlin(w[1]), "14:00")

    def test_unbekanntes_jahr_sagt_bescheid(self):
        with self.assertRaises(B.BoersenFehler):
            B.is_handelstag(D(2029, 1, 3))

    def test_handelbar(self):
        now = B.parse_now("2026-12-07 09:20")
        self.assertTrue(B.handelbar("SAP.DE", "xetra", now)[0])
        ok, why = B.handelbar("AAPL", "xetra", now)
        self.assertFalse(ok)
        self.assertIn("gettex", why)
        self.assertTrue(B.handelbar("AAPL", "gettex", now)[0])
        self.assertFalse(B.handelbar("SAP.DE", "xetra", B.parse_now("2026-12-07 18:00"))[0])
        self.assertTrue(B.handelbar("SAP.DE", "gettex", B.parse_now("2026-12-07 22:30"))[0])
        self.assertFalse(B.handelbar("SAP.DE", "gettex", B.parse_now("2026-12-24 10:00"))[0])


class Gebuehren(unittest.TestCase):
    def test_tabelle(self):
        self.assertEqual(B.ordergebuehr("xetra", 1000, "free"), 1.99)
        self.assertEqual(B.ordergebuehr("gettex", 1000, "prime"), 1.99)
        self.assertEqual(B.ordergebuehr("eix", 1000, "free"), 0.99)
        self.assertEqual(B.ordergebuehr("eix", 250, "prime+"), 0.0)
        self.assertEqual(B.ordergebuehr("eix", 249.99, "prime"), 0.99)

    def test_ueberschreiben(self):
        self.assertEqual(B.ordergebuehr("gettex", 1000, "free", {"gettex": 0.99}), 0.99)

    def test_unbekannt(self):
        with self.assertRaises(B.BoersenFehler):
            B.ordergebuehr("nyse", 100)


class Steuersatz(unittest.TestCase):
    def test_ohne_kirchensteuer(self):
        self.assertAlmostEqual(B.steuersatz(0), 0.26375)

    def test_mit_kirchensteuer(self):
        self.assertAlmostEqual(B.steuersatz(9), 0.279951, places=5)
        self.assertAlmostEqual(B.steuersatz(8), 0.278186, places=5)


class Format(unittest.TestCase):
    def test_eur(self):
        self.assertEqual(B.eur(1234.5), "1.234,50 EUR")
        self.assertEqual(B.eur(-3.98), "-3,98 EUR")

    def test_fingerprint_aendert_sich_mit_der_order(self):
        a = {"symbol": "SAP.DE", "side": "buy", "stueck": 36, "ordertyp": "limit", "limit_eur": 101.0,
             "stop_eur": 99.75, "handelsplatz": "xetra"}
        b = dict(a, stueck=37)
        self.assertNotEqual(B.fingerprint(a), B.fingerprint(b))
        self.assertEqual(B.fingerprint(a), B.fingerprint(dict(a, notiz="egal")))


class Kerzen(unittest.TestCase):
    def test_einfaches_format_und_v8(self):
        simple = {"symbol": "X.DE", "bars": [[1796630400, 1, 2, 0.5, 1.5, 10], ["2026-12-07T08:05:00Z", 1.5, 2, 1, 1.8, 5]]}
        bars = B.parse_bars(simple)
        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[1][0], DT(2026, 12, 7, 8, 5))
        v8 = {"chart": {"result": [{"timestamp": [1796630400, 1796630700],
                                    "indicators": {"quote": [{"open": [1, None], "high": [2, None], "low": [0.5, None],
                                                              "close": [1.5, None], "volume": [10, None]}]}}]}}
        self.assertEqual(len(B.parse_bars(v8)), 1)

    def test_nur_abgeschlossene_kerzen(self):
        bars = [[DT(2026, 12, 7, 8, 0), 1, 1, 1, 1, 0], [DT(2026, 12, 7, 8, 5), 1, 1, 1, 1, 0],
                [DT(2026, 12, 7, 8, 7, 30), 1, 1, 1, 1, 0]]
        self.assertEqual(len(B.complete_bars(bars, DT(2026, 12, 7, 8, 9))), 1)


if __name__ == "__main__":
    unittest.main()
