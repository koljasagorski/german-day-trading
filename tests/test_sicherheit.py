"""Das Order-Tor: was vor einer echten Order alles stimmen muss (Sicherheitsreview Dezember 2026)."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _load import B, ROOT, load

risk = load("scalable-risiko", "check")
ticket = load("scalable-order", "ticket")
sys.path.insert(0, os.path.join(ROOT, "scalable-order"))
import order_tor  # noqa: E402

NOW = "2026-12-07 09:40"
BUY = {"symbol": "SAP.DE", "isin": "DE0007164600", "side": "buy", "stueck": 36, "ordertyp": "limit", "limit_eur": 101.0,
       "stop_eur": 99.75, "ziel_eur": 102.9, "handelsplatz": "xetra", "max_verlust_eur": 48.98, "glatt_bis": "17:20"}
TURBO = {"symbol": "DE000HS0CAL1", "isin": "DE000HS0CAL1", "name": "Turbo Call SAP", "instrument": "turbo",
         "art": "derivat", "side": "buy", "stueck": 410, "ordertyp": "limit", "limit_eur": 0.602, "stop_eur": 0.485,
         "handelsplatz": "gettex", "basiswert": "SAP.DE", "richtung": "long", "typ": "call", "knockout": 95.0,
         "emittent": "HSBC Trinkaus"}
KURS = {"kurse": {"SAP.DE": {"kurs": 100.9, "geld": 100.85, "brief": 100.95, "waehrung": "EUR",
                             "zeit_utc": "2026-12-07T08:39:00Z"}}}


def run(mod, argv, auto_ja_zeit=True):
    # Seit 1.6 zaehlt ein Ja im Modus live nur nach dem gezeigten Ticket: die Tests zeigen es vorher
    # und schicken das Ja 5 Sekunden spaeter (ausser auto_ja_zeit=False)
    if auto_ja_zeit and mod is ticket and argv and argv[0] == "approve" and "--ja-zeit" not in argv:
        rest = [x for i, x in enumerate(argv) if i > 0 and x not in ("--index",) and argv[i - 1] not in ("--index", "--reply")
                and x != "--reply"]
        run(ticket, ["show"] + rest, False)
        now = argv[argv.index("--now") + 1] if "--now" in argv else None
        t = (B.parse_now(now) if now else B.now_utc()) + B.TD(seconds=5)
        argv = argv + ["--ja-zeit", t.strftime("%Y-%m-%dT%H:%M:%SZ")]
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = mod.main(argv)
    return code, out.getvalue()


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.t = os.path.join(self.tmp, "trader")
        self.T = ["--trader-dir", self.t]
        os.makedirs(os.path.join(self.t, "state"))
        self.orders([BUY])
        B.write_json(os.path.join(self.t, "prices.json"), KURS)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def orders(self, orders):
        B.write_json(os.path.join(self.t, "orders.json"), {"orders": orders})

    def cfg(self, **kw):
        B.write_json(os.path.join(self.t, "config.json"), kw)

    def j(self, name):
        return B.read_json(os.path.join(self.t, name))

    def live(self):
        code, out = run(ticket, ["live", "--reply", "ja, live handeln", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)

    def status(self, now=NOW):
        return run(ticket, ["show", "--now", now] + self.T)[1]


class Uhr(Tmp):
    def test_now_ist_im_tor_gesperrt(self):
        old = os.environ.pop(B.TEST_ENV)
        try:
            code, out = run(risk, ["--now", NOW] + self.T)
            self.assertEqual(code, 1)
            self.assertIn("gesperrt", out)
            self.assertFalse(os.path.exists(os.path.join(self.t, "state", "risk.json")))
            for cmd in (["show"], ["approve", "--index", "1", "--reply", "ja"]):
                code, out = run(ticket, cmd + ["--now", NOW] + self.T)
                self.assertEqual(code, 1, cmd)
                self.assertIn("gesperrt", out)
            # zum Ausprobieren ohne Speichern bleibt es erlaubt
            code, out = run(risk, ["--no-write", "--now", NOW] + self.T)
            self.assertEqual(code, 0, out)
            self.assertFalse(os.path.exists(os.path.join(self.t, "state", "risk.json")))
        finally:
            os.environ[B.TEST_ENV] = old


class JaHaengtAnPassModusUndZeit(Tmp):
    def test_papier_ja_gilt_nicht_live(self):
        run(risk, ["--now", NOW] + self.T)
        self.assertEqual(run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)[0], 0)
        self.assertIn("FREIGEGEBEN (Papiermodus", self.status())
        self.live()
        self.assertIn("VERALTET (Modus", self.status())
        run(risk, ["--now", NOW] + self.T)
        out = self.status()
        self.assertIn("BEREIT (wartet auf ein neues Ja", out)
        self.assertNotIn("FREIGEGEBEN", out)
        self.assertEqual(ticket.freigegeben_live(self.t, "buy", B.parse_now(NOW))[0], [])

    def test_config_von_hand_auf_live_reicht_nicht(self):
        self.cfg(modus="live")
        run(risk, ["--now", NOW] + self.T)
        self.assertIn("nie mit", self.status())
        code, out = run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("ja, live handeln", out)
        ok, why = order_tor.pruefe("buy", {}, self.t, B.parse_now(NOW))
        self.assertFalse(ok)

    def test_live_braucht_den_woertlichen_satz(self):
        for no in ("ja", "live", "ja mach live", ""):
            self.assertEqual(run(ticket, ["live", "--reply", no, "--now", NOW] + self.T)[0], 1, no)
        self.assertNotEqual((self.j("config.json") or {}).get("modus"), "live")

    def test_altes_ja_lebt_nicht_wieder_auf(self):
        run(risk, ["--now", NOW] + self.T)
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        run(risk, ["--now", "2026-12-07 16:00"] + self.T)
        out = self.status("2026-12-07 16:01")
        self.assertIn("neues Ja", out)
        code, out = run(ticket, ["papier", "--index", "1", "--kurs", "101", "--now", "2026-12-07 16:01"] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("neues Ja", out)

    def test_ja_verfaellt_nach_zehn_minuten_auch_bei_neuem_check_gleich_danach(self):
        run(risk, ["--now", NOW] + self.T)
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", "2026-12-07 09:41"] + self.T)
        self.assertIn("FREIGEGEBEN", self.status("2026-12-07 09:49"))
        run(risk, ["--now", "2026-12-07 09:45"] + self.T)   # neuer PASS: das Ja gehoerte zum alten
        self.assertIn("neues Ja", self.status("2026-12-07 09:46"))


class Fingerabdruck(unittest.TestCase):
    def test_isin_gueltigkeit_stop_preis_und_turbo_felder(self):
        fp = B.fingerprint(BUY)
        for change in ({"isin": "XS0000000001"}, {"gueltig": "360 Tage"}, {"isin": None}):
            self.assertNotEqual(fp, B.fingerprint(dict(BUY, **change)), change)
        self.assertEqual(fp, B.fingerprint(dict(BUY, gueltig="heute", notiz="egal")))
        fp = B.fingerprint(TURBO)
        for change in ({"knockout": 99.0}, {"typ": "put"}, {"isin": "DE000HS0PUT1"}):
            self.assertNotEqual(fp, B.fingerprint(dict(TURBO, **change)), change)
        stop = {"symbol": "SAP.DE", "side": "sell", "stueck": 36, "ordertyp": "stop", "stop_preis_eur": 99.75,
                "handelsplatz": "xetra"}
        self.assertNotEqual(B.fingerprint(stop), B.fingerprint(dict(stop, stop_preis_eur=150.0)))


class Ja(unittest.TestCase):
    def test_absagen_sind_kein_ja(self):
        for no in ("ja ne lass mal", "ja nee", "ja halt", "ja stop", "Ja, storniere das", "ja bitte nochmal von vorne",
                   "ja kauf lieber BMW.DE", "ja quatsch", "j", "ja, verkaufen", "ja limit", "ja 100 Stück",
                   "ja DE000HS0PUT1", "ja, 36 Stück zu 99"):
            self.assertFalse(ticket.parse_yes(no, BUY, ["SAP.DE"])[0], no)

    def test_klare_ja(self):
        for yes in ("ja", "Ja.", "JA!", "ja, kaufen", "ja bitte", "ja 36 SAP.DE", "ja, 36 Stück, Limit 101,00",
                    "ja, DE0007164600", "ja, kaufen auf Xetra", "yes"):
            self.assertTrue(ticket.parse_yes(yes, BUY, ["SAP.DE"])[0], yes)
        sell = {"symbol": "SAP.DE", "side": "sell", "stueck": 36, "ordertyp": "stop", "stop_preis_eur": 99.75,
                "handelsplatz": "xetra"}
        self.assertTrue(ticket.parse_yes("ja, verkaufen, Stop 99,75", sell)[0])
        self.assertFalse(ticket.parse_yes("ja, kaufen", sell)[0])

    def test_turbo(self):
        self.assertTrue(ticket.parse_yes("ja, 410 Stück DE000HS0CAL1, Limit 0,602", TURBO)[0])
        self.assertTrue(ticket.parse_yes("ja, Turbo Call auf SAP.DE kaufen", TURBO)[0])
        self.assertFalse(ticket.parse_yes("ja, Put", TURBO)[0])
        self.assertFalse(ticket.parse_yes("ja, 400 Stück", TURBO)[0])


class Risiko(Tmp):
    def stats(self):
        return {"trades": 0, "orders": 0, "realisiert": 0.0, "offenes_risiko": 0.0, "fingerprints": set()}

    def test_stop_verkauf_ohne_preis(self):
        pf = {"cash_eur": 1000, "bestand": {"SAP.DE": {"stueck": 36}, "DE000HS0CAL1": {"stueck": 410}}}
        for sym, venue in (("SAP.DE", "xetra"), ("DE000HS0CAL1", "gettex")):
            o = {"symbol": sym, "side": "sell", "stueck": 36, "ordertyp": "stop", "handelsplatz": venue}
            block, _ = risk.check_order(o, B.load_config(), pf, self.stats(), B.parse_now(NOW))
            self.assertTrue(any("Stop-Preis" in b for b in block), sym)
            block, _ = risk.check_order(dict(o, stop_preis_eur=0.4), B.load_config(), pf, self.stats(), B.parse_now(NOW))
            self.assertEqual(block, [])

    def test_market_kauf_ist_aus(self):
        o = dict(BUY, ordertyp="market", limit_eur=None, einstieg_eur=101.0)
        block, _ = risk.check_order(o, B.load_config(), None, self.stats(), B.parse_now(NOW), KURS)
        self.assertTrue(any("Market-Kauf" in b for b in block))
        # erlaubt: dann zaehlt das Schutzlimit 4 % ueber dem Kurs, der Verlust am Stop ist zu gross
        block, _ = risk.check_order(o, dict(B.load_config(), market_kauf_erlaubt=True), None, self.stats(),
                                    B.parse_now(NOW), KURS)
        self.assertTrue(any("Verlust am Stop" in b for b in block), block)

    def test_live_ohne_frischen_kurs_und_limit_weit_ueber_brief(self):
        cfg = dict(B.load_config(), modus="live")
        block, _ = risk.check_order(BUY, cfg, None, self.stats(), B.parse_now(NOW), {})
        self.assertTrue(any("kein frischer" in b for b in block))
        self.assertEqual(risk.check_order(BUY, cfg, None, self.stats(), B.parse_now(NOW), KURS)[0], [])
        billig = {"kurse": {"SAP.DE": dict(KURS["kurse"]["SAP.DE"], geld=95.0, brief=95.05)}}
        block, _ = risk.check_order(BUY, cfg, None, self.stats(), B.parse_now(NOW), billig)
        self.assertTrue(any("ueber dem Brief" in b for b in block), block)

    def test_spaete_ausfuehrung_und_fill_zaehlen(self):
        self.cfg()
        self.live()
        run(risk, ["--now", NOW] + self.T)
        self.assertEqual(run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)[0], 0)
        code, out = run(ticket, ["result", "--index", "1", "--status", "platziert", "--order-id", "X",
                                 "--now", "2026-12-07 09:42"] + self.T)
        self.assertEqual(code, 0, out)
        code, out = run(ticket, ["result", "--index", "1", "--status", "ausgefuehrt", "--order-id", "X", "--stueck", "36",
                                 "--kurs", "101", "--now", "2026-12-07 11:30"] + self.T)   # fast zwei Stunden spaeter
        self.assertEqual(code, 0, out)
        st = risk.day_stats(self.j("state/broker.json"), "2026-12-07")
        self.assertEqual((st["trades"], st["orders"], st["offenes_risiko"]), (1, 1, 48.98))
        # ein zweiter Kauf, nur mit fill nachgetragen
        self.orders([dict(BUY, symbol="SIE.DE", isin="DE0007236101", max_verlust_eur=40.0)])
        code, out = run(ticket, ["fill", "--symbol", "SIE.DE", "--side", "buy", "--stueck", "5", "--kurs", "200",
                                 "--now", "2026-12-07 11:40"] + self.T)
        self.assertEqual(code, 0, out)
        st = risk.day_stats(self.j("state/broker.json"), "2026-12-07")
        self.assertEqual((st["trades"], st["orders"], round(st["offenes_risiko"], 2)), (2, 2, 88.98))

    def test_result_bucht_kein_papier_ja(self):
        run(risk, ["--now", NOW] + self.T)
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        code, out = run(ticket, ["result", "--index", "1", "--status", "ausgefuehrt", "--stueck", "36", "--kurs", "101",
                                 "--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("Papiermodus", out)


class Isin(Tmp):
    def test_live_ja_braucht_isin_und_isin_aendert_den_fingerabdruck(self):
        self.orders([dict(BUY, isin=None)])
        self.live()
        run(risk, ["--now", NOW] + self.T)
        self.assertIn("ISIN FEHLT", self.status())
        code, out = run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        self.assertEqual(code, 1)
        self.assertIn("keine ISIN", out)
        code, out = run(ticket, ["isin", "--index", "1", "--isin", "de0007164600", "--name", "SAP SE", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        self.assertIn("NICHT GEPRUEFT", self.status())
        run(risk, ["--now", NOW] + self.T)
        self.assertIn("Wertpapier: DE0007164600, SAP SE", self.status())
        self.assertEqual(run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)[0], 0)
        self.assertEqual(run(ticket, ["isin", "--index", "1", "--isin", "SAP", "--now", NOW] + self.T)[0], 1)


class Hook(Tmp):
    def frei(self, order=BUY, cfg=None):
        self.orders([order])
        self.cfg(**(cfg or {}))
        self.live()
        code, out = run(risk, ["--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        code, out = run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        self.assertEqual(code, 0, out)

    def test_papiermodus_blockiert(self):
        run(risk, ["--now", NOW] + self.T)
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        ok, why = order_tor.pruefe("buy", {}, self.t, B.parse_now(NOW))
        self.assertFalse(ok)
        self.assertIn("Papiermodus", why)

    def test_ohne_ja_blockiert_mit_ja_frei_und_nur_zehn_minuten(self):
        self.orders([BUY])
        self.cfg()
        self.live()
        run(risk, ["--now", NOW] + self.T)
        self.assertFalse(order_tor.pruefe("buy", {}, self.t, B.parse_now(NOW))[0])
        run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + self.T)
        self.assertTrue(order_tor.pruefe("buy", {"isin": "DE0007164600", "quantity": 36}, self.t, B.parse_now(NOW))[0])
        self.assertFalse(order_tor.pruefe("sell", {}, self.t, B.parse_now(NOW))[0])
        self.assertFalse(order_tor.pruefe("buy", {}, self.t, B.parse_now("2026-12-07 09:51"))[0])

    def test_aufruf_muss_zum_ticket_passen(self):
        self.frei()
        now = B.parse_now(NOW)
        ok, why = order_tor.pruefe("buy", {"order": {"isin": "US0378331005", "quantity": 36}}, self.t, now)
        self.assertFalse(ok)
        self.assertIn("US0378331005", why)
        ok, why = order_tor.pruefe("buy", {"isin": "DE0007164600", "quantity": 360}, self.t, now)
        self.assertFalse(ok)
        self.assertIn("360", why)

    def test_geaenderte_order_blockiert(self):
        self.frei()
        self.orders([dict(BUY, stueck=360)])
        self.assertFalse(order_tor.pruefe("buy", {}, self.t, B.parse_now(NOW))[0])

    def test_turbo(self):
        full = dict(TURBO, basis_einstieg=100.8, basis_stop=99.75, hebel=16.7, produkt_zeit_utc="2026-12-07T08:39:00Z",
                    ziel_eur=0.8, bezugsverhaeltnis=0.1, max_verlust_eur=49.95, glatt_bis="17:20")
        self.orders([full])
        self.cfg(derivate_erlaubt=True, max_verlust_pro_trade_eur=60, min_chance_risiko=0.5)
        self.live()
        B.write_json(os.path.join(self.t, "prices.json"), {"kurse": {"DE000HS0CAL1": {
            "geld": 0.598, "brief": 0.60, "waehrung": "EUR", "zeit_utc": "2026-12-07T08:39:00Z"}}})
        code, out = run(risk, ["--now", NOW] + self.T)
        self.assertEqual(code, 0, out)
        run(ticket, ["approve", "--index", "1", "--reply", "ja, 410 Stück", "--now", NOW] + self.T)
        now = B.parse_now(NOW)
        self.assertTrue(order_tor.pruefe("buy", {"isin": "DE000HS0CAL1", "quantity": 410}, self.t, now)[0])
        self.assertFalse(order_tor.pruefe("buy", {"isin": "DE000HS0PUT1", "quantity": 410}, self.t, now)[0])
        # anderer Knock-out im Ticket: neuer Fingerabdruck, kein PASS, kein Ja
        self.orders([dict(full, knockout=99.0)])
        self.assertFalse(order_tor.pruefe("buy", {}, self.t, now)[0])

    def test_als_prozess_mit_echter_uhr(self):
        # Echte Uhr: ein PASS vom 7. Dezember 2026 ist nie frisch -> Exit 2. Andere Tools laesst der Hook durch.
        self.frei()
        env = dict(os.environ, SCALABLE_TRADER_DIR=self.t)
        script = os.path.join(ROOT, "scalable-order", "order_tor.py")
        r = subprocess.run([sys.executable, script], input=json.dumps(
            {"tool_name": "mcp__scalable__submit_buy_order", "tool_input": {"isin": "DE0007164600"}, "cwd": self.tmp}),
            capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("BLOCKIERT", r.stderr)
        r = subprocess.run([sys.executable, script], input=json.dumps(
            {"tool_name": "mcp__scalable__get_security_quote", "tool_input": {}}), capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        r = subprocess.run([sys.executable, script], input="kein json", capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2)

    def test_hooks_json(self):
        import re
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        h = doc["hooks"]["PreToolUse"][0]
        for name in ("mcp__scalable__submit_buy_order", "mcp__claude_ai_Scalable__submit_sell_order"):
            self.assertTrue(re.search(h["matcher"], name), name)
        self.assertFalse(re.search(h["matcher"], "mcp__scalable__preview_buy_order"))
        self.assertIn("order_tor.py", h["hooks"][0]["command"])

    def test_projekt_settings_binden_das_tor_ein(self):
        # Version 1.6: auch Sitzungen in diesem Repo (ohne installiertes Plugin) laufen durch das Tor
        with open(os.path.join(ROOT, ".claude", "settings.json"), encoding="utf-8") as fh:
            h = json.load(fh)["hooks"]["PreToolUse"][0]
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as fh:
            self.assertEqual(h["matcher"], json.load(fh)["hooks"]["PreToolUse"][0]["matcher"])
        self.assertIn("$CLAUDE_PROJECT_DIR/scalable-order/order_tor.py", h["hooks"][0]["command"])


class Symbole(unittest.TestCase):
    def test_nur_erlaubte_zeichen(self):
        for ok in ("SAP.DE", "AAPL", "BRK-B", "^GDAXI", "EURUSD=X", "DE000HS0CAL1"):
            self.assertEqual(B.symbol_ok(ok), ok)
        for bad in ("SAP.DE?x=1", "../../etc/passwd", "A B", "", "AAPL&region=US", "x/y"):
            with self.assertRaises(B.BoersenFehler):
                B.symbol_ok(bad)
        with self.assertRaises(B.BoersenFehler):
            B.chart_url("SAP.DE/../x")


if __name__ == "__main__":
    unittest.main()


class JaNachDemTicket(unittest.TestCase):
    """Version 1.6: ein Ja, das vor der Order-Uebersicht geschrieben wurde, gibt nichts frei (14.12.2026)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.t = os.path.join(self.tmp, "trader")
        self.T = ["--trader-dir", self.t]
        os.makedirs(os.path.join(self.t, "state"))
        B.write_json(os.path.join(self.t, "orders.json"), {"orders": [BUY]})
        B.write_json(os.path.join(self.t, "prices.json"), KURS)
        B.write_json(os.path.join(self.t, "config.json"), {"modus": "live"})
        self.assertEqual(run(ticket, ["live", "--reply", "ja, live handeln", "--now", NOW] + self.T)[0], 0)
        self.assertEqual(run(risk, ["--now", NOW] + self.T)[0], 0)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def approve(self, *extra):
        return run(ticket, ["approve", "--index", "1", "--reply", "ja", "--now", NOW] + list(extra) + self.T, False)

    def test_live_ohne_ja_zeit_kein_ja(self):
        run(ticket, ["show", "--now", NOW] + self.T)
        code, out = self.approve()
        self.assertEqual(code, 1)
        self.assertIn("--ja-zeit", out)

    def test_ja_vor_dem_ticket_zaehlt_nicht(self):
        run(ticket, ["show", "--now", NOW] + self.T)
        code, out = self.approve("--ja-zeit", "2026-12-07T08:39:57Z")  # 3 Sekunden vor dem Ticket
        self.assertEqual(code, 1)
        self.assertIn("vor oder mit dem Ticket", out)

    def test_ja_ohne_gezeigtes_ticket_zaehlt_nicht(self):
        code, out = self.approve("--ja-zeit", "2026-12-07T08:40:05Z")
        self.assertEqual(code, 1)
        self.assertIn("noch nicht gezeigt", out)

    def test_ja_nach_dem_ticket_gibt_frei(self):
        run(ticket, ["show", "--now", NOW] + self.T)
        code, out = self.approve("--ja-zeit", "2026-12-07T08:40:04Z")
        self.assertEqual(code, 0, out)
        self.assertIn("FREIGEGEBEN", out)
