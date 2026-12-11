"""News-Monitor mit allen Quellen, offline: ein Fake-Getter liefert synthetische Feeds
aus tests/fixtures/news_quellen statt aus dem Netz."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from _load import FIX, B, load

news = load("scalable-news", "news")
QF = os.path.join(FIX, "news_quellen")
NOW = B.parse_now("2026-12-07 14:00")  # 13:00 UTC


def datei(name):
    with open(os.path.join(QF, name), encoding="utf-8") as fh:
        return fh.read()


class FakeNetz:
    """Ordnet URLs Fixture-Dateien zu und merkt sich jeden Abruf."""

    def __init__(self, kaputt=()):
        self.urls, self.uas, self.kaputt = [], [], kaputt

    def __call__(self, url, ua=None):
        self.urls.append(url)
        self.uas.append(ua)
        for teil in self.kaputt:
            if teil in url:
                raise OSError("Netz weg")
        if "news.google.com/rss/search" in url:
            return datei("google_de.xml" if "hl=de" in url else "google_en.xml")
        if any(h in url for h in ("news.google.com", "tagesschau", "dowjones", "ecb", "federalreserve")):
            return datei("markt.xml")
        if "finanznachrichten" in url:
            return datei("adhoc.xml")
        if "data.sec.gov/submissions/CIK0000320193" in url:
            return datei("sec_320193.json")
        if "feeds.finance.yahoo.com" in url:
            return datei("yahoo_AAPL.xml")
        if "alphavantage" in url:
            return datei("termine.csv")
        raise OSError("unbekannte URL " + url)


class Quellen(unittest.TestCase):
    def test_google_titel_ohne_herausgeber_und_deutsch_fuer_de(self):
        netz = FakeNetz()
        rows, errors = news.collect(["SAP.DE"], NOW, 24, getter=netz, quellen=["google"])
        self.assertEqual(errors, [])
        self.assertTrue(any("hl=de" in u and "%22SAP%22" in u and "when%3A24h" in u for u in netz.urls))
        titel = [r["titel"] for r in rows]
        self.assertIn("SAP hebt Prognose an: Cloud-Umsatz im dritten Quartal stark", titel)
        self.assertNotIn("Was SAP 2019 vorhatte", titel)  # zu alt
        quelle = next(r["quelle"] for r in rows if r["titel"].startswith("SAP hebt"))
        self.assertEqual(quelle, "Google News / Beispiel-Zeitung")

    def test_adhoc_nur_ganzes_wort(self):
        rows, _ = news.collect(["SAP.DE"], NOW, 24, getter=FakeNetz(), quellen=["adhoc"])
        self.assertEqual(len(rows), 1)  # nicht "SAPPHIRE Mining", nicht "Beispiel Holding"
        self.assertIn("SAP SE", rows[0]["titel"])
        self.assertIn("adhoc", rows[0]["tags"])
        self.assertTrue(rows[0]["stark"])

    def test_sec_items_und_formen(self):
        rows, errors = news.collect(["AAPL"], NOW, 24, getter=FakeNetz(), quellen=["sec"])
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 3)  # Form 144 zaehlt nicht, der 10-Q ist zu alt
        zahlen = rows[0]
        self.assertTrue(zahlen["titel"].startswith("SEC 8-K: Pflichtmeldung: Zahlen (2.02)"))
        self.assertTrue(zahlen["stark"])
        self.assertTrue(zahlen["link"].endswith("/320193/000032019326000101/a8k.htm"))
        form4 = next(r for r in rows if "Form 4" in r["titel"])
        self.assertEqual(form4["tags"], ["insider"])
        vorstand = next(r for r in rows if "5.02" in r["titel"])
        self.assertIn("personalie", vorstand["tags"])

    def test_sec_nur_fuer_us_titel(self):
        netz = FakeNetz()
        news.collect(["SAP.DE"], NOW, 24, getter=netz, quellen=["sec"])
        self.assertEqual(netz.urls, [])

    def test_sec_ohne_cik_und_kontakt_sagt_was_fehlt(self):
        with mock.patch.dict(os.environ, {"SEC_KONTAKT": ""}):
            rows, errors = news.collect(["ZZZZ"], NOW, 24, getter=FakeNetz(), quellen=["sec"])
        self.assertEqual(rows, [])
        self.assertIn("SEC_KONTAKT", errors[0])

    def test_sec_kontakt_geht_in_den_user_agent(self):
        netz = FakeNetz()
        with mock.patch.dict(os.environ, {"SEC_KONTAKT": "Beispiel beispiel@example.com"}):
            news.collect(["AAPL"], NOW, 24, getter=netz, quellen=["sec"])
        self.assertIn("beispiel@example.com", netz.uas[0])

    def test_alle_quellen_doppelte_titel_einmal(self):
        rows, errors = news.collect(["AAPL"], NOW, 24, getter=FakeNetz())
        self.assertEqual(errors, [])
        rueckkauf = [r for r in rows if "buyback" in r["titel"]]
        self.assertEqual(len(rueckkauf), 1)
        self.assertTrue(rueckkauf[0]["quelle"].startswith("Google News"))  # Google vor Yahoo
        self.assertIn("kapitalmassnahme", rueckkauf[0]["tags"])
        self.assertTrue(any(r["quelle"] == "SEC EDGAR" for r in rows))
        self.assertTrue(any(r["quelle"] == "Yahoo" for r in rows))
        stark = [r["stark"] for r in rows]
        self.assertEqual(stark, sorted(stark, reverse=True))  # starke zuerst

    def test_gespeicherte_scalable_meldungen_gehen_vor(self):
        rows, _ = news.collect(["SAP.DE"], NOW, 24, getter=FakeNetz(), quellen=["google"],
                               dateien=os.path.join(FIX, "news"))
        prognose = [r for r in rows if r["titel"].startswith("SAP hebt Prognose")]
        self.assertEqual(len(prognose), 1)
        self.assertEqual(prognose[0]["quelle"], "Datei")

    def test_eine_kaputte_quelle_stoppt_nichts(self):
        rows, errors = news.collect(["AAPL"], NOW, 24, getter=FakeNetz(kaputt=["news.google.com"]))
        self.assertTrue(any(e.startswith("google AAPL") for e in errors))
        self.assertTrue(any(r["quelle"] == "SEC EDGAR" for r in rows))

    def test_max_je_titel(self):
        rows, _ = news.collect(["AAPL"], NOW, 24, getter=FakeNetz(), max_je_titel=2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["stark"] for r in rows))

    def test_offline_nutzt_kein_netz(self):
        netz = FakeNetz()
        rows, _ = news.collect(["SAP.DE"], B.parse_now("2026-12-07 09:00"), 24, os.path.join(FIX, "news"), getter=netz)
        self.assertEqual(netz.urls, [])
        self.assertEqual(len(rows), 3)

    def test_namen_eigene_datei_geht_vor(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "namen.txt"), "w", encoding="utf-8") as fh:
                fh.write("SAP.DE | SAP SE  # eigene Zeile\nASML | ASML Holding | 937966\n")
            tab = news.namen(d)
        self.assertEqual(tab["SAP.DE"], ("SAP SE", None))
        self.assertEqual(tab["ASML"], ("ASML Holding", 937966))
        self.assertEqual(tab["AAPL"][1], 320193)
        self.assertEqual(news.name_von("ASML.AS", tab), "ASML")

    def test_unbekannter_titel_sucht_mit_aktie(self):
        netz = FakeNetz()
        news.collect(["TKA.DE"], NOW, 6, getter=netz, quellen=["google"], trader_dir="/nicht/da")
        self.assertIn("%22TKA%22+Aktie", netz.urls[0])

    def test_sprache_beide(self):
        netz = FakeNetz()
        news.collect(["SAP.DE"], NOW, 72, getter=netz, quellen=["google"], sprache="beide")
        self.assertEqual(len(netz.urls), 2)
        self.assertIn("when%3A3d", netz.urls[0])


class Markt(unittest.TestCase):
    def test_markt_markiert_notenbank_und_zoelle(self):
        rows, errors = news.markt(NOW, 12, getter=FakeNetz())
        self.assertEqual(errors, [])
        titel = {r["titel"]: r for r in rows}
        self.assertIn("notenbank", titel["EZB senkt den Leitzins um 0,25 Punkte"]["tags"])
        self.assertIn("geopolitik", titel["Neue Zoelle auf Autoimporte angekuendigt"]["tags"])
        self.assertIn("adhoc", rows[0]["tags"])  # Ad-hoc ist stark und steht oben
        self.assertEqual(rows[-1]["titel"], "Rezept der Woche")  # ohne Markierung zuletzt
        self.assertEqual(len([r for r in rows if r["titel"].startswith("EZB senkt")]), 1)  # mehrfach geliefert


class Termine(unittest.TestCase):
    def test_naechste_zahlen(self):
        cal, errors = news.termine(["AAPL", "MSFT", "NVDA", "SAP.DE"], NOW, 14, getter=FakeNetz())
        self.assertEqual(errors, [])
        self.assertEqual([t["symbol"] for t in cal], ["AAPL"])
        self.assertEqual(cal[0]["in_tagen"], 1)
        self.assertEqual(cal[0]["zeitpunkt"], "nach US-Schluss")
        cal, _ = news.termine(["MSFT"], NOW, 30, getter=FakeNetz())
        self.assertEqual(cal[0]["zeitpunkt"], "vor US-Eroeffnung")

    def test_ohne_us_titel_kein_abruf(self):
        netz = FakeNetz()
        self.assertEqual(news.termine(["SAP.DE"], NOW, getter=netz), ([], []))
        self.assertEqual(netz.urls, [])

    def test_limit_meldung_statt_csv(self):
        cal, errors = news.termine(["AAPL"], NOW, getter=lambda url: '{"Information": "rate limit"}')
        self.assertEqual(cal, [])
        self.assertIn("ALPHAVANTAGE_API_KEY", errors[0])


class Cli(unittest.TestCase):
    def test_unbekannte_quelle(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(news.main(["--tickers", "AAPL", "--quellen", "twitter"]), 1)
        self.assertIn("twitter", err.getvalue())

    def test_offline_cli_zeigt_quelle(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = news.main(["--tickers", "SAP.DE", "--offline", os.path.join(FIX, "news"), "--now", "2026-12-07 09:00"])
        self.assertEqual(code, 0)
        self.assertIn("(Datei)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
