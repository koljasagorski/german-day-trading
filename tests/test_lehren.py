"""Version 1.6: Lehren aus dem Live-Tag am 14.12.2026 (harte Grenzen, Gebuehren, Tagesstopp,
Termine, Kontogrenze, frisches Signal)."""

import contextlib
import io
import os
import shutil
import tempfile
import unittest

from _load import B, intraday, load, write_charts

entry = load("scalable-entry", "entry")
risk = load("scalable-risiko", "check")

NOW = "2026-12-07 09:40"
BUY = {"symbol": "SAP.DE", "side": "buy", "stueck": 36, "ordertyp": "limit", "limit_eur": 101.0,
       "stop_eur": 99.75, "ziel_eur": 102.9, "handelsplatz": "xetra"}


def stats(**kw):
    s = {"trades": 0, "orders": 0, "realisiert": 0.0, "reserviert": 0.0, "offenes_risiko": 0.0,
         "fingerprints": set(), "verlusttrades": 0}
    s.update(kw)
    return s


def check(o=BUY, now=NOW, cfg=None, portfolio=None, termine=None, **st):
    return risk.check_order(o, dict(B.load_config(), **(cfg or {})), portfolio, stats(**st), B.parse_now(now),
                            None, termine)


def run(mod, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = mod.main(argv)
    return code, out.getvalue()


class Risiko(unittest.TestCase):
    def test_grundfall_pass(self):
        block, _ = check()
        self.assertEqual(block, [])

    def test_gebuehren_ueber_20_prozent_sind_block_mit_mindesteinsatz(self):
        block, _ = check(dict(BUY, stueck=10, stop_eur=100.5, ziel_eur=103.0))
        txt = " ".join(block)
        self.assertIn("Gebuehren", txt)
        self.assertIn("lohnt sich der Trade erst ab", txt)

    def test_mindesteinsatz_rechnung(self):
        # Turbo mit Stop 30 % unter Kauf, 1,98 EUR Gebuehren, Grenze 20 %: ab ~26 EUR (Gebuehren <= 20 % des Verlusts)
        self.assertAlmostEqual(risk.mindesteinsatz(1.98, 1.0, 0.7, 20), 26.4, places=1)

    def test_gebuehrengrenze_ist_hart(self):
        block, _ = check(dict(BUY, stueck=10, stop_eur=100.5, ziel_eur=103.0), cfg={"max_gebuehren_anteil_pct": 90})
        self.assertTrue(any("Gebuehren" in b for b in block))

    def test_tagesstopp_nach_zwei_verlusten(self):
        block, _ = check(verlusttrades=2)
        self.assertTrue(any("Tagesstopp" in b for b in block))
        self.assertEqual(check(verlusttrades=1)[0], [])

    def test_day_stats_zaehlt_verlusttrades(self):
        day = "2026-12-07"
        state = {"log": [{"datum": day, "status": "geschlossen", "ergebnis_eur": -5.68},
                         {"datum": day, "status": "geschlossen", "ergebnis_eur": 0.09},
                         {"datum": day, "status": "geschlossen", "ergebnis_eur": -3.51}]}
        self.assertEqual(risk.day_stats(state, day)["verlusttrades"], 2)

    def test_kein_einstieg_spaet_am_abend(self):
        block, _ = check(now="2026-12-07 21:45")
        self.assertTrue(any("21:30" in b for b in block))

    def test_termin_sperre(self):
        t = {"termine": [{"zeit": "2026-12-07 10:00", "name": "EZB-Zinsentscheid"}]}
        block, _ = check(termine=t)
        self.assertTrue(any("EZB-Zinsentscheid" in b for b in block))
        block, _ = check(now="2026-12-07 10:10", termine=t)  # 10 Min. danach: noch gesperrt
        self.assertTrue(any("EZB" in b for b in block))
        block, _ = check(now="2026-12-07 10:20", termine=t)  # 20 Min. danach: frei
        self.assertFalse(any("EZB" in b for b in block))

    def test_kontogrenze_live(self):
        block, _ = check(cfg={"modus": "live"}, portfolio={"cash_eur": 12.22, "bestand": {}})
        self.assertTrue(any("min_konto_live_eur" in b for b in block))
        block, _ = check(cfg={"modus": "papier"}, portfolio={"cash_eur": 12.22, "bestand": {}})
        self.assertFalse(any("min_konto_live_eur" in b for b in block))


class HarteTurboGrenzen(unittest.TestCase):
    # Gold long vom 14.12.2026: Hebel ~230, Knock-out 0,3 % entfernt
    GOLD = {"basiswert": "GC=F", "richtung": "long", "typ": "call", "knockout": 3652.0, "basis_einstieg": 3663.0,
            "basis_stop": 3640.0, "hebel": 230, "produkt_zeit_utc": "2026-12-07T08:39:00Z"}

    def turbo(self, o, **cfg):
        block, warn = [], []
        risk.turbo_check(o, dict(B.load_config(), derivate_erlaubt=True, **cfg), B.parse_now(NOW), block, warn)
        return " ".join(block)

    def test_hebel_ueber_50_auch_wenn_config_mehr_erlaubt(self):
        txt = self.turbo(self.GOLD, max_hebel=300)
        self.assertIn("harte Grenze 50", txt)

    def test_knockout_zu_nah(self):
        txt = self.turbo(dict(self.GOLD, hebel=20), ko_min_abstand_pct=0.1)
        self.assertIn("vom Basiswert entfernt", txt)

    def test_weiter_knockout_ist_ok(self):
        o = dict(self.GOLD, hebel=20, knockout=3500.0, basis_stop=3600.0)
        self.assertEqual(self.turbo(o), "")


class Einstieg(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.t = os.path.join(self.tmp, "trader")
        os.makedirs(self.t)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_altes_signal_ist_veraltet(self):
        charts = os.path.join(self.tmp, "charts")
        write_charts(charts)
        code, out = run(entry, ["check", "SAP.DE", "--offline", charts, "--now", "2026-12-07 09:50",
                                "--trader-dir", self.t])
        self.assertEqual(code, 1)
        self.assertIn("VERALTET", out)
        self.assertFalse(os.path.exists(os.path.join(self.t, "entry.json")))

    def test_gescheiterter_ausbruch(self):
        d = os.path.join(self.tmp, "rhm")
        os.makedirs(d)
        today = [(100.5, 101.0, 100.2, 100.6), (100.6, 100.9, 100.0, 100.4), (100.4, 100.8, 100.1, 100.7),
                 (100.7, 101.4, 100.6, 101.2), (101.2, 101.2, 100.1, 100.3)]
        B.write_json(os.path.join(d, "SAP.DE.json"), intraday("SAP.DE", today=today))
        code, out = run(entry, ["check", "SAP.DE", "--offline", d, "--now", "2026-12-07 09:26", "--trader-dir", self.t])
        self.assertEqual(code, 1, out)
        self.assertIn("ZURUECK IN DER RANGE", out)
        # Vor dem Ruecklauf (09:21) war das Signal frisch
        code, out = run(entry, ["check", "SAP.DE", "--offline", d, "--now", "2026-12-07 09:21", "--trader-dir", self.t])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
