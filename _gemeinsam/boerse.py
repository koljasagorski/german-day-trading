"""Gemeinsame Bausteine fuer den Scalable Day-Trader: Boersenuhr, Handelsplaetze,
Feiertage, Gebuehren, Abgeltungsteuer, Kursdaten und Dateien. Nur Standardbibliothek.

Alle Zeiten intern in UTC (naive datetime). Angezeigt und eingegeben wird in
Berliner Zeit (MEZ/MESZ). US-Aktien haben ihre Referenz-Session an der NYSE
(New York), gehandelt werden sie bei Scalable aber in Euro ueber gettex oder
die European Investor Exchange (EIX).

Stand der Konditionen und Handelszeiten: Dezember 2026. Scalable aendert
Gebuehren und Handelszeiten gelegentlich; vor dem Livebetrieb in der App
pruefen und bei Bedarf in trader/config.json ueberschreiben ("gebuehren").
"""

import datetime
import gzip
import json
import math
import os
import re
import time
import urllib.error
import urllib.request

VERSION = "1.5.0"
UA = "Mozilla/5.0 (compatible; scalable-day-trader/%s)" % VERSION
YAHOO_HOSTS = ("https://query2.finance.yahoo.com", "https://query1.finance.yahoo.com")
PAUSE = 0.3
BACKOFF = 5.0
SLEEP = time.sleep  # Tests tauschen das aus
HINWEIS = "Keine Anlageberatung. Die meisten Daytrader verlieren Geld."

D = datetime.date
T = datetime.time
DT = datetime.datetime
TD = datetime.timedelta


class BoersenFehler(Exception):
    pass


# ------------------------------------------------------------------ Uhr

def _last_sunday(year, month):
    d = (D(year, month + 1, 1) - TD(days=1)) if month < 12 else D(year, 12, 31)
    return d - TD(days=(d.weekday() + 1) % 7)


def _nth_sunday(year, month, n):
    d = D(year, month, 1)
    d += TD(days=(6 - d.weekday()) % 7)
    return d + TD(weeks=n - 1)


def berlin_offset(utc):
    """+1 h (MEZ) oder +2 h (MESZ). EU-Regel: letzter Sonntag im Maerz bzw.
    Oktober, jeweils 01:00 UTC."""
    utc = utc.replace(tzinfo=None)
    y = utc.year
    start = DT.combine(_last_sunday(y, 3), T(1, 0))
    end = DT.combine(_last_sunday(y, 10), T(1, 0))
    return TD(hours=2 if start <= utc < end else 1)


def ny_offset(utc):
    """-4 h (EDT) oder -5 h (EST). US-Regel: zweiter Sonntag im Maerz 2:00
    Ortszeit bis erster Sonntag im November 2:00 Ortszeit."""
    utc = utc.replace(tzinfo=None)
    y = utc.year
    start = DT.combine(_nth_sunday(y, 3, 2), T(7, 0))
    end = DT.combine(_nth_sunday(y, 11, 1), T(6, 0))
    return TD(hours=-4 if start <= utc < end else -5)


def to_berlin(utc):
    utc = utc.replace(tzinfo=None)
    return utc + berlin_offset(utc)


def to_ny(utc):
    utc = utc.replace(tzinfo=None)
    return utc + ny_offset(utc)


def _local_to_utc(local, offset_fn, guesses):
    for h in guesses:
        utc = local - TD(hours=h)
        if offset_fn(utc) == TD(hours=h):
            return utc
    return local - offset_fn(local)


def berlin_to_utc(local):
    return _local_to_utc(local.replace(tzinfo=None), berlin_offset, (1, 2))


def ny_to_utc(local):
    return _local_to_utc(local.replace(tzinfo=None), ny_offset, (-5, -4))


def now_utc():
    return DT.now(datetime.timezone.utc).replace(tzinfo=None)


def parse_now(text=None):
    """--now: "2026-12-07 09:20" (Berliner Zeit) oder "...Z" (UTC). Ohne: jetzt."""
    if not text:
        return now_utc()
    t = text.strip()
    is_utc = t.endswith("Z")
    t = t.rstrip("Z").replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            v = DT.strptime(t, fmt)
            break
        except ValueError:
            continue
    else:
        raise BoersenFehler("--now versteht \"JJJJ-MM-TT HH:MM\" (Berlin) oder mit Z (UTC), nicht %r" % text)
    return v if is_utc else berlin_to_utc(v)


TEST_ENV = "SCALABLE_TRADER_TEST"


def tor_uhr(text=None):
    """Uhr fuer das Order-Tor (scalable-risiko schreibt, scalable-order prueft).
    Dort gilt immer die echte Uhr: eine gepinnte Zeit wuerde Frische, Handelszeiten
    und Einstiegsfenster aushebeln. Nur die Tests duerfen pinnen (Umgebungsvariable
    SCALABLE_TRADER_TEST=1)."""
    if text and os.environ.get(TEST_ENV) != "1":
        raise BoersenFehler("--now ist im Order-Tor gesperrt: PASS, Ja und Ausfuehrung laufen nur mit der echten Uhr "
                            "(check.py --no-write --now geht zum Ausprobieren)")
    return parse_now(text)


def parse_hhmm(text, what="Uhrzeit"):
    m = re.match(r"^([01]?\d|2[0-3]):([0-5]\d)$", str(text or "").strip())
    if not m:
        raise BoersenFehler("%s muss HH:MM sein, nicht %r" % (what, text))
    return T(int(m.group(1)), int(m.group(2)))


def fmt_berlin(utc, with_date=False):
    b = to_berlin(utc)
    return b.strftime("%d.%m.%Y %H:%M" if with_date else "%H:%M")


def berlin_day(utc):
    return to_berlin(utc).date()


def at_berlin(day, hhmm_text):
    return berlin_to_utc(DT.combine(day, parse_hhmm(hhmm_text)))


# ------------------------------------------------------------------ Kalender

# Xetra/Frankfurt. Quellen: Deutsche Boerse, Kagels Trading (Stand 12/2026).
# Christi Himmelfahrt, Pfingstmontag und der 3. Oktober sind Handelstage.
XETRA_FEIERTAGE = {
    "2026-01-01": "Neujahr",
    "2026-04-03": "Karfreitag",
    "2026-04-06": "Ostermontag",
    "2026-05-01": "Tag der Arbeit",
    "2026-12-24": "Heiligabend",
    "2026-12-25": "1. Weihnachtstag",
    "2026-12-31": "Silvester",
    "2027-01-01": "Neujahr",
    "2027-03-26": "Karfreitag",
    "2027-03-29": "Ostermontag",
    "2027-12-24": "Heiligabend",
    "2027-12-31": "Silvester",
}
# Verkuerzte Tage (Berliner Zeit, Ende des Handels bei Scalable)
FRUEHSCHLUSS = {
    "2026-12-30": T(14, 0),  # Jahresschlussboerse: Xetra-Schlussauktion ab 14:00, gettex/EIX bis 14:00
}
NYSE_FEIERTAGE = {
    "2026-01-01": "New Year's Day", "2026-01-19": "Martin Luther King Jr. Day",
    "2026-02-16": "Washington's Birthday", "2026-04-03": "Good Friday",
    "2026-05-25": "Memorial Day", "2026-06-19": "Juneteenth",
    "2026-07-03": "Independence Day (observed)", "2026-09-07": "Labor Day",
    "2026-11-26": "Thanksgiving", "2026-12-25": "Christmas",
    "2027-01-01": "New Year's Day", "2027-01-18": "Martin Luther King Jr. Day",
    "2027-02-15": "Washington's Birthday", "2027-03-26": "Good Friday",
    "2027-05-31": "Memorial Day", "2027-06-18": "Juneteenth (observed)",
    "2027-07-05": "Independence Day (observed)", "2027-09-06": "Labor Day",
    "2027-11-25": "Thanksgiving", "2027-12-24": "Christmas (observed)",
}
NYSE_FRUEHSCHLUSS = {"2026-11-27": T(13, 0), "2026-12-24": T(13, 0), "2027-11-26": T(13, 0)}
KALENDER_JAHRE = (2026, 2027)

# Handelsplaetze bei Scalable Capital (Berliner Zeit). gettex und EIX folgen
# hier dem Xetra-Feiertagskalender; die EIX handelt an einzelnen Xetra-
# Feiertagen trotzdem. Im Zweifel zeigt die Scalable-App den Status.
HANDELSPLAETZE = {
    "xetra": {"name": "Xetra", "open": T(9, 0), "close": T(17, 30),
              "note": "Scalable bietet Xetra nur 09:00-17:30 an; Schlussauktion ab 17:30"},
    "gettex": {"name": "gettex", "open": T(7, 30), "close": T(23, 0),
               "note": "Ordereingabe 06:30-23:00"},
    "eix": {"name": "European Investor Exchange", "open": T(7, 30), "close": T(23, 0),
            "note": "ausgewaehlte Aktien/ETFs schon ab 06:00"},
}

# Ordergebuehren in EUR je Ausfuehrung (Stand 12/2026, Aktien und ETFs).
# Xetra 1,99 EUR in beiden Modellen; gettex bis 1,99 EUR seit 1.9.2026
# (Verbot von Payment for Order Flow); EIX 0,99 EUR, im PRIME+ 0 EUR ab
# 250 EUR Ordervolumen.
GEBUEHREN = {
    "free": {"xetra": 1.99, "gettex": 1.99, "eix": 0.99},
    "prime": {"xetra": 1.99, "gettex": 1.99, "eix": 0.99},
}
PRIME_GRATIS_AB = 250.0


def _check_year(d):
    if d.year not in KALENDER_JAHRE:
        raise BoersenFehler("Feiertage sind nur fuer %s hinterlegt; bitte _gemeinsam/boerse.py ergaenzen"
                            % ", ".join(map(str, KALENDER_JAHRE)))


def is_handelstag(d, ref="de"):
    if isinstance(d, DT):
        d = d.date()
    if d.weekday() >= 5:
        return False
    _check_year(d)
    cal = NYSE_FEIERTAGE if ref == "us" else XETRA_FEIERTAGE
    return d.isoformat() not in cal


def feiertag(d, ref="de"):
    cal = NYSE_FEIERTAGE if ref == "us" else XETRA_FEIERTAGE
    return cal.get(d.isoformat())


def referenz(symbol):
    """'de' fuer Titel mit Boersen-Endung (Yahoo: SAP.DE, RHM.DE, TL0.DE ...),
    'us' fuer US-Ticker ohne Endung (AAPL, TSLA)."""
    return "de" if "." in str(symbol) else "us"


def session(day, ref="de"):
    """(open_utc, close_utc) der Referenz-Session an diesem Tag, oder None.
    de: Xetra 09:00-17:30 Berlin. us: NYSE 09:30-16:00 New York."""
    if isinstance(day, DT):
        day = day.date()
    if not is_handelstag(day, ref):
        return None
    key = day.isoformat()
    if ref == "us":
        close = NYSE_FRUEHSCHLUSS.get(key, T(16, 0))
        return ny_to_utc(DT.combine(day, T(9, 30))), ny_to_utc(DT.combine(day, close))
    close = FRUEHSCHLUSS.get(key, T(17, 30))
    return berlin_to_utc(DT.combine(day, T(9, 0))), berlin_to_utc(DT.combine(day, close))


def session_day(utc, ref="de"):
    return (to_ny(utc) if ref == "us" else to_berlin(utc)).date()


def venue_window(day, venue):
    """(open_utc, close_utc) des Handelsplatzes bei Scalable, oder None."""
    if isinstance(day, DT):
        day = day.date()
    v = HANDELSPLAETZE.get(venue)
    if v is None:
        raise BoersenFehler("Unbekannter Handelsplatz %r (xetra, gettex, eix)" % venue)
    if not is_handelstag(day, "de"):
        return None
    close = v["close"]
    early = FRUEHSCHLUSS.get(day.isoformat())
    if early and early < close:
        close = early
    return berlin_to_utc(DT.combine(day, v["open"])), berlin_to_utc(DT.combine(day, close))


def handelbar(symbol, venue, now, derivat=False):
    """(ok, grund): Ist der Titel jetzt an diesem Handelsplatz handelbar?
    derivat=True: ein in Deutschland begebenes Hebelprodukt (ISIN), auch auf US-Basiswerte."""
    if not derivat and referenz(symbol) == "us" and venue == "xetra":
        return False, "US-Aktien handelt Scalable ueber gettex oder EIX, nicht ueber Xetra"
    win = venue_window(berlin_day(now), venue)
    name = HANDELSPLAETZE[venue]["name"]
    if not win:
        return False, "%s handelt heute nicht (Feiertag oder Wochenende)" % name
    if not (win[0] <= now < win[1]):
        return False, "%s ist jetzt geschlossen (%s-%s Uhr)" % (name, fmt_berlin(win[0]), fmt_berlin(win[1]))
    return True, "%s offen bis %s Uhr" % (name, fmt_berlin(win[1]))


def marktstatus(now, ref="de"):
    s = session(session_day(now, ref), ref)
    if not s:
        return "geschlossen", None
    if now < s[0]:
        return "vorboerslich", s
    if now >= s[1]:
        return "nachboerslich", s
    return "offen", s


# ------------------------------------------------------------------ Gebuehren und Steuern

def ordergebuehr(venue, volumen_eur, modell="free", overrides=None):
    """Gebuehr einer Ausfuehrung in EUR (Aktien/ETFs)."""
    modell = str(modell or "free").lower().replace("+", "").replace("_plus", "")
    if modell not in GEBUEHREN:
        raise BoersenFehler("Preismodell %r unbekannt (free, prime)" % modell)
    table = dict(GEBUEHREN[modell])
    over = overrides or {}
    table.update(over)
    if venue not in table:
        raise BoersenFehler("Unbekannter Handelsplatz %r" % venue)
    if modell == "prime" and venue == "eix" and "eix" not in over and volumen_eur >= PRIME_GRATIS_AB:
        return 0.0
    return float(table[venue])


def roundtrip_gebuehr(venue, volumen_eur, cfg, partner=False):
    return 2 * order_gebuehr(venue, volumen_eur, cfg, partner)


# Derivate von PRIME-Partnern (Stand 12/2026, u. a. HSBC): 0,99 EUR im FREE Broker,
# im PRIME+ 0 EUR ab 250 EUR Ordervolumen. Andere Emittenten kosten wie Aktien am
# Handelsplatz. Welche Emittenten Partner sind, zeigt die Scalable-App; die
# Vorschau (preview_buy_order) nennt die echten Kosten.
DERIVAT_PARTNER_GEBUEHR = 0.99


def order_gebuehr(venue, volumen_eur, cfg, partner=False):
    """Gebuehr einer Ausfuehrung; partner=True fuer Derivate eines PRIME-Partners."""
    if not partner:
        return ordergebuehr(venue, volumen_eur, cfg.get("preismodell"), cfg.get("gebuehren"))
    modell = str(cfg.get("preismodell") or "free").lower()
    if modell.startswith("prime") and volumen_eur >= PRIME_GRATIS_AB:
        return 0.0
    return float((cfg.get("gebuehren") or {}).get("derivat_partner", DERIVAT_PARTNER_GEBUEHR))


def ist_partner(emittent, cfg):
    e = str(emittent or "").lower()
    return bool(e) and any(p.lower() in e for p in cfg.get("derivate_partner") or [])


ABGELTUNG = 0.25
SOLI = 0.055


def steuersatz(kirchensteuer=0.0):
    """Effektiver Satz auf positive Kapitalertraege: Abgeltungsteuer + Soli
    (+ Kirchensteuer 8 oder 9 %). Mit KiSt nach Paragraf 32d Abs. 1 EStG:
    ESt = e / (4 + k)."""
    k = float(kirchensteuer or 0)
    if k >= 1:
        k /= 100.0
    est = 1.0 / (4.0 + k) if k else ABGELTUNG
    return est * (1 + SOLI + k)


def r2(x):
    if x is None:
        return None
    return math.floor(abs(x) * 100 + 0.5) / 100.0 * (1 if x >= 0 else -1)


def eur(x):
    """1234.5 -> '1.234,50 EUR'"""
    if x is None:
        return "?"
    x = r2(x)
    s = "%.2f" % abs(x)
    whole, frac = s.split(".")
    whole = "{:,}".format(int(whole)).replace(",", ".")
    return ("-" if x < 0 else "") + whole + "," + frac + " EUR"


def preis(x):
    """Kurs in EUR mit passender Genauigkeit: unter 1 EUR drei Nachkommastellen (Turbos)."""
    if x is None:
        return "?"
    return zahl(x, 3) + " EUR" if abs(x) < 1 else eur(x)


def zahl(x, nd=2):
    if x is None:
        return "?"
    return ("%.*f" % (nd, x)).replace(".", ",")


def pct(x, nd=1):
    return zahl(x * 100, nd) + " %"


# ------------------------------------------------------------------ Dateien

def read_json(path, default=None, required=False):
    if not os.path.exists(path):
        if required:
            raise BoersenFehler("%s fehlt" % path)
        return default
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        try:
            return json.load(fh)
        except ValueError as e:
            raise BoersenFehler("%s ist kein gueltiges JSON: %s" % (path, e))


def write_json(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False, default=str)
        fh.write("\n")
    os.replace(tmp, path)


DEFAULT_CONFIG = {
    "budget_eur": 5000,
    "preismodell": "free",
    "handelsplatz_de": "xetra",
    "handelsplatz_us": "gettex",
    "eurusd": None,
    "cash_puffer_pct": 10,
    "max_position_pct": 75,
    "max_order_eur": 4000,
    "min_order_eur": 250,
    "max_verlust_pro_trade_eur": 50,
    "max_tagesverlust_eur": 150,
    "max_trades_pro_tag": 3,
    "max_orders_pro_tag": 10,
    "min_chance_risiko": 1.0,
    "max_gebuehren_anteil_pct": 20,
    "stop_pflicht": True,
    "einstieg_de": {"nicht_vor": "09:15", "nicht_nach": "16:30", "glatt_bis": "17:20"},
    "einstieg_us": {"nicht_vor": "09:45", "nicht_nach": "15:00", "glatt_bis": "15:50"},  # New Yorker Zeit
    "modus": "papier",
    "gesperrt": [],
    "kirchensteuer": 0,
    "sparerpauschbetrag_eur": 1000,
    "freistellungsauftrag_eur": 1000,
    "quelle": "auto",
    "max_spread_anteil_pct": 25,
    "kurs_max_alter_min": 15,
    "derivate_erlaubt": False,
    "handelsplatz_derivate": "gettex",
    "derivate_partner": ["HSBC"],
    "ko_abstand_faktor": 2.0,
    "max_hebel": 20,
    "kurs_pflicht_live": True,
    "max_limit_ueber_brief_pct": 2,
    "market_kauf_erlaubt": False,
    "pruefen_aktie_min": 60,
    "pruefen_turbo_min": 60,
    "pruefen_kritisch_min": 30,
    "ko_kritisch_pct": 1.5,
    # Version 1.6: Lehren aus dem Live-Tag am 14.12.2026
    "ko_min_abstand_pct": 1.5,
    "max_verlusttrades_pro_tag": 2,
    "min_konto_live_eur": 50,
    "einstieg_spaetestens_berlin": "21:30",
    "termin_sperre_vor_min": 30,
    "termin_sperre_nach_min": 15,
    "signal_max_alter_min": 15,
}

# Harte Grenzen: gelten auch, wenn die Config hoeher steht (keine Ausnahme auf Zuruf im Chat)
HEBEL_HART = 50
KO_ABSTAND_HART_PCT = 1.5
GEBUEHREN_ANTEIL_HART_PCT = 20


def load_config(path="trader/config.json"):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    user = read_json(path, {}) or {}
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def modus(cfg):
    """"live" nur bei genau diesem Wert, alles andere ist Papier."""
    return "live" if (cfg or {}).get("modus") == "live" else "papier"


def venue_for(symbol, cfg):
    return cfg["handelsplatz_us"] if referenz(symbol) == "us" else cfg["handelsplatz_de"]


def ist_isin(text):
    """DE000HS0ABC1 und Co.: 2 Buchstaben, 9 Zeichen, 1 Pruefziffer."""
    return bool(re.match(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$", str(text or "").upper()))


def basis(order):
    """Symbol, nach dem sich Uhr, Fenster und Waehrung richten: bei Hebelprodukten
    der Basiswert (SAP.DE, AAPL), sonst das Symbol selbst."""
    return order.get("basiswert") or order.get("symbol")


def fenster(symbol, cfg):
    """Einstiegsfenster und Glattstellzeit. Deutsche Titel in Berliner Zeit,
    US-Titel in New Yorker Zeit (so passt es auch in den Wochen, in denen
    die Zeitumstellung in den USA und in Europa auseinanderfaellt)."""
    return cfg["einstieg_us"] if referenz(symbol) == "us" else cfg["einstieg_de"]


def zeit_utc(symbol, day, hhmm_text):
    """Uhrzeit aus dem Einstiegsfenster an diesem Sitzungstag als UTC."""
    local = DT.combine(day, parse_hhmm(hhmm_text))
    return ny_to_utc(local) if referenz(symbol) == "us" else berlin_to_utc(local)


def waehrung(symbol):
    """Waehrung der Yahoo-Kursdaten: US-Ticker in USD, deutsche Listings in EUR."""
    return "USD" if referenz(symbol) == "us" else "EUR"


def to_eur(price, symbol, cfg):
    """Preis der Kursdaten in EUR. US-Kurse brauchen "eurusd" (USD je 1 EUR)."""
    if price is None or waehrung(symbol) == "EUR":
        return price
    fx = cfg.get("eurusd")
    if not fx:
        raise BoersenFehler("%s notiert bei Yahoo in USD. Setze \"eurusd\" (USD je EUR, z. B. 1.08) in "
                            "trader/config.json oder per --eurusd; Scalable handelt in EUR." % symbol)
    return price / float(fx)


# ------------------------------------------------------------------ Kursdaten

SYMBOL_RX = re.compile(r"^[A-Za-z0-9^][A-Za-z0-9.\-=^]{0,19}$")


def symbol_ok(sym):
    """Symbole kommen aus Dateien und Tool-Ausgaben und landen in URLs und Dateinamen."""
    if not SYMBOL_RX.match(str(sym or "")):
        raise BoersenFehler("Symbol %r enthaelt unerlaubte Zeichen" % (sym,))
    return str(sym)


def chart_url(sym, rng="5d", interval="5m", host=YAHOO_HOSTS[0]):
    symbol_ok(sym)
    return "%s/v8/finance/chart/%s?range=%s&interval=%s&includePrePost=false" % (host, sym, rng, interval)


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_chart(sym, rng="5d", interval="5m", getter=None):
    """Yahoo v8 Chart: query2 zuerst, query1 bei 429/5xx/Netzfehler, ein Retry nach Pause."""
    get = getter or http_get
    last = None
    for attempt in range(2):
        for host in YAHOO_HOSTS:
            try:
                return get(chart_url(sym, rng, interval, host))
            except urllib.error.HTTPError as e:
                last = e
                if e.code == 404:
                    raise BoersenFehler("Yahoo kennt %s nicht" % sym)
                if e.code != 429 and e.code < 500:
                    raise BoersenFehler("Yahoo antwortet %s fuer %s" % (e.code, sym))
            except (urllib.error.URLError, OSError) as e:
                last = e
        if attempt == 0:
            SLEEP(BACKOFF)
    raise BoersenFehler("Keine Kursdaten fuer %s (%s). Alternative: Kerzen ueber Scalables "
                        "get_security_chart laden, als JSON speichern und mit --offline einlesen." % (sym, last))


def _ts(v):
    if isinstance(v, str):
        return DT.strptime(v.rstrip("Z").replace(" ", "T")[:19], "%Y-%m-%dT%H:%M:%S")
    return DT(1970, 1, 1) + TD(seconds=int(v))


def parse_bars(doc, symbol=None):
    """Kerzen als Liste [ts_utc, open, high, low, close, volume], aufsteigend.
    Versteht Yahoo v8 ({"chart":{"result":[...]}}), ein Buendel {"SAP.DE": <v8>}
    und das einfache Format {"symbol": .., "bars": [[ts, o, h, l, c, v], ...]}
    mit ts als Unix-Sekunden oder ISO-UTC (z. B. aus Scalables get_security_chart)."""
    if isinstance(doc, str):
        doc = json.loads(doc)
    if isinstance(doc, dict) and symbol and isinstance(doc.get(symbol), dict):
        doc = doc[symbol]
    out = []
    if isinstance(doc, dict) and "bars" in doc:
        for row in doc["bars"]:
            ts, o, h, l, c = row[:5]
            v = row[5] if len(row) > 5 else 0
            if c is None:
                continue
            out.append([_ts(ts), float(c if o is None else o), float(c if h is None else h),
                        float(c if l is None else l), float(c), float(v or 0)])
        return sorted(out, key=lambda b: b[0])
    try:
        res = doc["chart"]["result"][0]
    except (KeyError, IndexError, TypeError):
        err = (doc.get("chart") or {}).get("error") if isinstance(doc, dict) else None
        raise BoersenFehler("Keine Kerzen im Chart%s" % (": %s" % err if err else ""))
    ts = res.get("timestamp") or []
    q = ((res.get("indicators") or {}).get("quote") or [{}])[0]

    def col(name, i, fallback):
        arr = q.get(name) or []
        v = arr[i] if i < len(arr) else None
        return fallback if v is None else v

    for i, t in enumerate(ts):
        c = col("close", i, None)
        if c is None:
            continue
        out.append([_ts(t), float(col("open", i, c)), float(col("high", i, c)), float(col("low", i, c)),
                    float(c), float(col("volume", i, 0))])
    return sorted(out, key=lambda b: b[0])


def load_bars(symbol, offline=None, rng="5d", interval="5m", getter=None):
    symbol_ok(symbol)
    if offline:
        path = offline
        if os.path.isdir(offline):
            for cand in (symbol + ".json", symbol + ".json.gz"):
                if os.path.exists(os.path.join(offline, cand)):
                    path = os.path.join(offline, cand)
                    break
            else:
                raise BoersenFehler("Keine Datei fuer %s in %s" % (symbol, offline))
        return parse_bars(read_json(path, required=True), symbol)
    return parse_bars(fetch_chart(symbol, rng, interval, getter), symbol)


QUELLEN = ("auto", "scalable", "yahoo")
SCALABLE_HOLEN = ("Ist Scalables Connector verbunden: Kerzen mit get_security_chart holen und als "
                  "{\"symbol\": \"%s\", \"bars\": [[ts_utc, open, high, low, close, volume], ...]} nach %s speichern.")


def kerzen_datei(symbol, trader_dir="trader", interval="5m"):
    """Wo Claude die Kerzen aus Scalables get_security_chart ablegt:
    trader/kurse/SYMBOL.json (5 Minuten) bzw. trader/kurse/tag/SYMBOL.json (Tageskerzen)."""
    sub = ["kurse"] + (["tag"] if interval == "1d" else [])
    return os.path.join(trader_dir, *(sub + [symbol + ".json"]))


def kerzen(symbol, cfg, offline=None, trader_dir="trader", rng="5d", interval="5m", getter=None):
    """Kerzen aus der besten Quelle.

    --offline gewinnt immer. Sonst entscheidet "quelle" in der Config:
      auto      frische Datei aus Scalables get_security_chart, sonst Yahoo (Standard)
      scalable  nur Scalable; fehlt die Datei oder ist sie veraltet, Fehler mit Anleitung
      yahoo     nur Yahoo (inoffiziell, kann verzoegert sein oder gesperrt)
    Frisch heisst: Datei juenger als kurs_max_alter_min (Tageskerzen: 12 Stunden)."""
    if offline:
        return load_bars(symbol, offline, rng, interval, getter)
    q = str((cfg or {}).get("quelle") or "auto").lower()
    if q not in QUELLEN:
        raise BoersenFehler("quelle %r unbekannt (%s)" % (q, ", ".join(QUELLEN)))
    path = kerzen_datei(symbol, trader_dir, interval)
    max_age = 12 * 60 if interval == "1d" else float((cfg or {}).get("kurs_max_alter_min", 15))
    if q != "yahoo" and os.path.exists(path):
        age = (time.time() - os.path.getmtime(path)) / 60.0
        if age <= max_age:
            return parse_bars(read_json(path, required=True), symbol)
        if q == "scalable":
            raise BoersenFehler("%s ist %d Minuten alt (Grenze %d). " % (path, age, max_age)
                                + SCALABLE_HOLEN % (symbol, path))
    if q == "scalable":
        raise BoersenFehler("Keine Kerzen fuer %s (quelle: scalable). " % symbol + SCALABLE_HOLEN % (symbol, path))
    return load_bars(symbol, None, rng, interval, getter)


def spread(quote):
    """Spread in Prozent der Mitte aus {"geld": .., "brief": ..}, sonst None."""
    try:
        g, b = float(quote["geld"]), float(quote["brief"])
    except (KeyError, TypeError, ValueError):
        return None
    if g <= 0 or b < g:
        return None
    return (b - g) / ((b + g) / 2.0)


def frischer_kurs(prices, symbol, now, max_min=15):
    """Kurs-Eintrag aus trader/prices.json, wenn er nicht aelter als max_min Minuten ist."""
    q = ((prices or {}).get("kurse") or {}).get(symbol)
    if not q or not q.get("zeit_utc"):
        return None
    try:
        t = _ts(q["zeit_utc"])
    except ValueError:
        return None
    if now - t > TD(minutes=max_min) or t > now + TD(minutes=1):
        return None
    return q


def complete_bars(bars, now, minutes=5):
    """Nur Kerzen auf dem Raster, die zum Zeitpunkt now abgeschlossen sind."""
    step = TD(minutes=minutes)
    return [b for b in bars if b[0].minute % minutes == 0 and b[0].second == 0 and b[0] + step <= now]


def by_session(bars, ref="de"):
    """{datum: [kerzen der Referenz-Session]} fuer jeden Handelstag in den Daten."""
    days = {}
    for b in bars:
        d = session_day(b[0], ref)
        try:
            s = session(d, ref)
        except BoersenFehler:
            continue
        if s and s[0] <= b[0] < s[1]:
            days.setdefault(d, []).append(b)
    return days


def opening_range(bars, open_utc, minutes=15):
    end = open_utc + TD(minutes=minutes)
    rng = [b for b in bars if open_utc <= b[0] < end]
    if len(rng) < max(1, minutes // 5):
        return None
    return {"high": max(b[2] for b in rng), "low": min(b[3] for b in rng), "end_utc": end}


def orb_trigger(bars, open_utc, now, minutes=15, side="buy"):
    """Erste abgeschlossene 5-Minuten-Kerze nach der Range, die ueber (Kauf)
    bzw. unter (Leerverkauf, nur Analyse) der Range SCHLIESST.
    Gibt (status, info) zurueck: "warten", "ausgeloest" oder "keine_range"."""
    done = complete_bars(bars, now)
    orr = opening_range(done, open_utc, minutes)
    if not orr:
        return "keine_range", None
    for b in done:
        if b[0] < orr["end_utc"]:
            continue
        if (side == "buy" and b[4] > orr["high"]) or (side == "sell" and b[4] < orr["low"]):
            return "ausgeloest", dict(orr, bar_utc=b[0], close_utc=b[0] + TD(minutes=5), price=b[4])
    return "warten", orr


def ensure_trader_dir(base="trader"):
    os.makedirs(os.path.join(base, "state"), exist_ok=True)
    return base


# ------------------------------------------------------------------ Orders

ORDER_KEYS = ("symbol", "isin", "side", "stueck", "ordertyp", "limit_eur", "stop_eur", "stop_preis_eur", "handelsplatz",
              "gueltig", "instrument", "typ", "knockout")


def fingerprint(order):
    """Kurzer Fingerabdruck der Felder, die eine Order ausmachen. Aendert sich
    eines davon, braucht die Order eine neue Risikopruefung und ein neues Ja."""
    import hashlib
    core = {k: order.get(k) for k in ORDER_KEYS}
    core["gueltig"] = core["gueltig"] or "heute"
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def today_records(state, day):
    return [r for r in (state or {}).get("log", []) if r.get("datum") == day]
