#!/usr/bin/env python3
"""News-Monitor: Meldungen zu deinen Titeln und zum Markt, markiert nach dem, was Kurse bewegt.

    python3 news.py --tickers SAP.DE,AAPL --stunden 12
    python3 news.py --watchlist                        # Symbole aus trader/watchlist.json
    python3 news.py --markt                            # allgemeine Lage: Wirtschaft, Notenbanken, Ad-hoc
    python3 news.py --tickers NVDA --quellen sec,termine
    python3 news.py --tickers SAP.DE --dateien trader/news   # + gespeicherte Scalable-Meldungen
    python3 news.py --tickers SAP.DE --offline tests/fixtures/news --now "2026-12-07 09:00"

Quellen je Titel (alle frei, ohne Bezahl-API):
  google   Google News RSS, Suche nach dem Firmennamen (deutsch fuer .DE-Titel, englisch fuer US)
  yahoo    Yahoo-Finance-RSS je Symbol
  sec      SEC EDGAR: 8-K (mit Item-Nummern), 6-K, 10-Q/10-K, Form 4, 13D/13G, Emissionen (US-Titel)
  adhoc    Ad-hoc-Mitteilungen (EQS, PTA, IRW ...) ueber den Ad-hoc-Feed von finanznachrichten.de
  termine  Quartalszahlen-Termine ueber Alpha Vantage (US-Titel; Schluessel ALPHAVANTAGE_API_KEY optional)
Dazu --markt: Google News Wirtschaft (DE und US), tagesschau Wirtschaft, MarketWatch,
Ad-hoc-Feed, EZB und Fed.

Ist Scalables MCP verbunden, liefert get_security_news Meldungen direkt aus dem Depot.
Claude speichert sie als {"items":[{"titel":..,"zeit_utc":..,"link":..}]} unter
<ordner>/<SYMBOL>.json; --dateien <ordner> mischt sie zu den Online-Quellen,
--offline <ordner> liest nur diese Dateien (kein Netz).

Markierungen (deutsch und englisch): adhoc, gewinnwarnung, insolvenz, zahlen, prognose,
uebernahme, kapitalmassnahme, dividende, rating, insider, personalie, rechtliches,
notenbank, makro, geopolitik.
Eine Ad-hoc-Meldung (Art. 17 MAR), ein 8-K oder Zahlen am selben Tag heissen: Spread,
Luecken und Tempo sind anders als in der Historie. Die Zeitmaschine kennt das nicht.
"""

import argparse
import csv
import email.utils
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HIER, "..", "_gemeinsam"))
import boerse as B  # noqa: E402

YAHOO = "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%s&region=%s&lang=%s"
GOOGLE = "https://news.google.com/rss/search?q=%s&hl=%s&gl=%s&ceid=%s"
GOOGLE_LANG = {"de": ("de", "DE", "DE:de"), "en": ("en-US", "US", "US:en")}
ADHOC = "https://www.finanznachrichten.de/rss-aktien-adhoc"
SEC_SUB = "https://data.sec.gov/submissions/CIK%010d.json"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_DOC = "https://www.sec.gov/Archives/edgar/data/%d/%s/%s"
AV_TERMINE = "https://www.alphavantage.co/query?function=EARNINGS_CALENDAR&horizon=3month&apikey=%s"
MARKT = [
    ("Google News Wirtschaft", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=de&gl=DE&ceid=DE:de"),
    ("Google News Business", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en"),
    ("tagesschau", "https://www.tagesschau.de/wirtschaft/index~rss2.xml"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
    ("Ad-hoc", ADHOC),
    ("EZB", "https://www.ecb.europa.eu/rss/press.html"),
    ("Fed", "https://www.federalreserve.gov/feeds/press_all.xml"),
]
QUELLEN = ("google", "yahoo", "sec", "adhoc", "termine")
# Gleicher Titel aus mehreren Quellen: die verbindlichere bleibt stehen
RANG = {"Datei": 0, "SEC EDGAR": 1, "Ad-hoc (finanznachrichten.de)": 2, "Google News": 3, "Yahoo": 4}

TAGS = [
    ("adhoc", r"ad[- ]?hoc|insiderinformation|art\. ?17 mar"),
    ("gewinnwarnung", r"gewinnwarnung|profit warning|senkt (die )?prognose|cuts? (its )?(guidance|outlook)"),
    ("insolvenz", r"insolvenz|bankruptcy|chapter 11|ueberschuldung|überschuldung"),
    ("zahlen", r"quartal|q[1-4]\b|halbjahr|jahreszahlen|earnings|results|umsatz|revenue|ergebnis|10-q|10-k|20-f"),
    ("prognose", r"prognose|ausblick|guidance|outlook|forecast"),
    ("uebernahme", r"übernahme|uebernahme|takeover|acquisition|acquire|merger|fusion|übernahmeangebot|bid for"),
    ("kapitalmassnahme", r"kapitalerhöhung|kapitalerhoehung|aktienrückkauf|rueckkauf|buyback|share offering|"
                         r"platzierung|wandelanleihe|convertible"),
    ("dividende", r"dividende|dividend"),
    ("rating", r"kursziel|hochgestuft|abgestuft|upgrade|downgrade|price target|kaufempfehlung|rating"),
    ("insider", r"directors'? dealings|eigengeschäft|managers'? transactions|insider|form 4|13d|13g"),
    ("personalie", r"\bceo\b|\bcfo\b|vorstandschef|finanzchef|rücktritt|ruecktritt|steps down|resigns?\b|appoint"),
    ("rechtliches", r"klage|ermittlung|bafin|sec probe|lawsuit|investigation|kartell|antitrust"),
    ("notenbank", r"leitzins|zinsentscheid|\bezb\b|\becb\b|\bfed\b|fomc|federal reserve|interest rate|"
                  r"rate (cut|hike)|geldpolitik|monetary policy|lagarde|powell"),
    ("makro", r"inflation|verbraucherpreise|\bcpi\b|\bppi\b|arbeitsmarkt|payrolls|jobs report|"
              r"\bbip\b|\bgdp\b|\bifo\b|\bzew\b|\bpmi\b|einkaufsmanager|rezession|recession"),
    ("geopolitik", r"\bzoll|zölle|zoelle|tariff|sanktion|sanction|krieg|\bwar\b|waffenruhe|ceasefire|embargo"),
]
STARK = {"adhoc", "gewinnwarnung", "insolvenz", "uebernahme", "zahlen", "kapitalmassnahme"}

# 8-K-Items: was die Pflichtmeldung bedeutet und welche Markierung sie bekommt
ITEMS_8K = {
    "1.01": ("wesentlicher Vertrag", None), "1.02": ("Vertrag beendet", None),
    "1.03": ("Insolvenz", "insolvenz"), "1.05": ("Cyber-Vorfall", "rechtliches"),
    "2.01": ("Kauf/Verkauf abgeschlossen", "uebernahme"), "2.02": ("Zahlen", "zahlen"),
    "2.03": ("neue Verbindlichkeit", "kapitalmassnahme"), "2.04": ("Kreditereignis", "gewinnwarnung"),
    "2.05": ("Restrukturierung", "gewinnwarnung"), "2.06": ("Wertminderung", "gewinnwarnung"),
    "3.01": ("Boersennotiz gefaehrdet", "gewinnwarnung"), "3.02": ("Aktienausgabe", "kapitalmassnahme"),
    "3.03": ("Aktionaersrechte geaendert", None), "4.01": ("Prueferwechsel", "rechtliches"),
    "4.02": ("Abschluesse nicht verlaesslich", "gewinnwarnung"), "5.01": ("Kontrollwechsel", "uebernahme"),
    "5.02": ("Vorstand/Direktoren", "personalie"), "5.03": ("Satzung geaendert", None),
    "5.07": ("Hauptversammlung", None), "7.01": ("Reg FD", None), "8.01": ("sonstige Ereignisse", None),
    "9.01": ("Anlagen", None),
}
FORMEN = {
    "8-K": "Pflichtmeldung", "8-K/A": "Pflichtmeldung (Korrektur)", "6-K": "Auslands-Meldung",
    "10-Q": "Quartalsbericht", "10-K": "Jahresbericht", "20-F": "Jahresbericht (Ausland)",
    "4": "Insider-Geschaeft (Form 4)",
    "SC 13D": "Beteiligung ueber 5%, aktiv (13D)", "SC 13D/A": "Beteiligung 13D geaendert",
    "SC 13G": "Beteiligung ueber 5% (13G)", "SC 13G/A": "Beteiligung 13G geaendert",
    "SCHEDULE 13D": "Beteiligung ueber 5%, aktiv (13D)", "SCHEDULE 13D/A": "Beteiligung 13D geaendert",
    "SCHEDULE 13G": "Beteiligung ueber 5% (13G)", "SCHEDULE 13G/A": "Beteiligung 13G geaendert",
    "S-1": "Emission (S-1)", "S-3": "Emissionsrahmen (S-3)",
    "424B2": "Emission (424B)", "424B3": "Emission (424B)", "424B4": "Emission (424B)", "424B5": "Emission (424B)",
}
FORM_TAGS = {"4": ["insider"], "10-Q": ["zahlen"], "10-K": ["zahlen"], "20-F": ["zahlen"]}


def tag(title):
    low = title.lower()
    return [name for name, rx in TAGS if re.search(rx, low)]


def http(url, ua=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": ua or B.UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def sec_ua():
    """Die SEC bittet um einen User-Agent mit Kontakt ("Name email"). Ohne SEC_KONTAKT
    gilt der allgemeine; data.sec.gov nimmt ihn (Stand Dezember 2026), die Tickerliste nicht."""
    kontakt = os.environ.get("SEC_KONTAKT", "").strip()
    return ("scalable-day-trader/%s %s" % (B.VERSION, kontakt)) if kontakt else None


def _zeit(text):
    if not text:
        return None
    text = text.strip()
    try:
        ts = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            ts = B.DT.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if ts.tzinfo:
        ts = ts.astimezone(B.datetime.timezone.utc).replace(tzinfo=None)
    return ts


def parse_rss(text):
    out = []
    root = ET.fromstring(text)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        ts = _zeit(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
        herausgeber = (it.findtext("source") or "").strip()
        isin = next((c.text.strip() for c in it if str(c.tag).endswith("isin") and c.text), None)
        if title:
            out.append({"titel": title, "link": link, "zeit": ts, "herausgeber": herausgeber, "isin": isin})
    return out


def _ohne_herausgeber(item):
    """Google News haengt " - Herausgeber" an den Titel; der kommt in ein eigenes Feld."""
    pub = item.get("herausgeber")
    if pub and item["titel"].endswith(" - " + pub):
        item["titel"] = item["titel"][: -len(pub) - 3].rstrip()
    return item


def namen(trader_dir="trader"):
    """{symbol: (name, cik)} aus namen.txt neben diesem Skript; trader/namen.txt geht vor."""
    out = {}
    for path in (os.path.join(HIER, "namen.txt"), os.path.join(trader_dir, "namen.txt")):
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                parts = [x.strip() for x in line.split("|")]
                sym = parts[0].upper()
                name = parts[1] if len(parts) > 1 and parts[1] else sym.split(".")[0]
                cik = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
                out[sym] = (name, cik)
    return out


def name_von(sym, tabelle):
    return tabelle.get(sym, (sym.split(".")[0], None))[0]


def sprachen(sym, wahl):
    if wahl == "beide":
        return ["de", "en"]
    if wahl in ("de", "en"):
        return [wahl]
    return ["de"] if B.referenz(sym) == "de" else ["en"]


def google_url(query, hours, lang):
    hl, gl, ceid = GOOGLE_LANG[lang]
    when = "when:%dh" % max(1, round(hours)) if hours <= 48 else "when:%dd" % max(1, round(hours / 24))
    return GOOGLE % (urllib.parse.quote_plus("%s %s" % (query, when)), hl, gl, ceid)


def google_items(sym, name, hours, lang, get):
    # Nur das Kuerzel bekannt: mit "Aktie"/"stock" eingrenzen, sonst trifft "SAP" alles Moegliche
    if name.upper() == sym.split(".")[0]:
        query = '"%s" %s' % (name, "Aktie" if lang == "de" else "stock")
    else:
        query = '"%s"' % name
    items = [_ohne_herausgeber(i) for i in parse_rss(get(google_url(query, hours, lang)))]
    for i in items:
        i["quelle"] = "Google News"
    return items


def yahoo_items(sym, get):
    region, lang = ("DE", "de-DE") if B.referenz(sym) == "de" else ("US", "en-US")
    items = parse_rss(get(YAHOO % (B.symbol_ok(sym), region, lang)))
    for i in items:
        i["quelle"] = "Yahoo"
    return items


class Laufcache(dict):
    """Pro Lauf einmal laden: Ad-hoc-Feed, SEC-Tickerliste."""

    def hole(self, key, fn):
        if key not in self:
            self[key] = fn()
        return self[key]


def adhoc_items(sym, name, get, cache):
    feed = cache.hole("adhoc", lambda: parse_rss(get(ADHOC)))
    rx = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(name), re.I)
    out = []
    for i in feed:
        if (B.ist_isin(sym) and i.get("isin") == sym) or rx.search(i["titel"]):
            out.append(dict(i, quelle="Ad-hoc (finanznachrichten.de)"))
    return out


def sec_cik(sym, tabelle, get, cache):
    cik = tabelle.get(sym, (None, None))[1]
    if cik:
        return cik
    ua = sec_ua()
    if not ua:
        raise B.BoersenFehler("CIK unbekannt: in trader/namen.txt eintragen oder SEC_KONTAKT "
                              "(\"Name email\") setzen, dann sucht news.py sie bei der SEC")
    doc = cache.hole("sec_tickers", lambda: json.loads(get(SEC_TICKERS, ua=ua)))
    for v in doc.values():
        if str(v.get("ticker", "")).upper() == sym.replace(".", "-"):
            return int(v["cik_str"])
    raise B.BoersenFehler("steht nicht in der SEC-Tickerliste")


def sec_titel(form, items):
    text = FORMEN.get(form, form)
    teile = ["%s (%s)" % (ITEMS_8K[n][0], n) for n in items if n in ITEMS_8K and n != "9.01"]
    if teile:
        text += ": " + ", ".join(teile)
    return "SEC %s: %s" % ("Form 4" if form == "4" else form, text)


def sec_items(sym, tabelle, since, get, cache):
    cik = sec_cik(sym, tabelle, get, cache)
    doc = json.loads(get(SEC_SUB % cik, ua=sec_ua()))
    rec = doc.get("filings", {}).get("recent", {})
    forms = rec.get("form", [])

    def feld(name, n):
        werte = rec.get(name) or []
        return werte[n] if n < len(werte) else ""

    out = []
    for n, form in enumerate(forms):
        if form not in FORMEN:
            continue
        ts = _zeit(feld("acceptanceDateTime", n))
        if ts is None or ts < since:
            continue
        items = [x.strip() for x in (feld("items", n) or "").split(",") if x.strip()]
        tags = list(FORM_TAGS.get(form, []))
        if "13" in form:
            tags.append("insider")
        if form.startswith(("S-1", "S-3", "424B")):
            tags.append("kapitalmassnahme")
        for it in items:
            t = ITEMS_8K.get(it, (None, None))[1]
            if t and t not in tags:
                tags.append(t)
        link = SEC_DOC % (cik, feld("accessionNumber", n).replace("-", ""), feld("primaryDocument", n))
        out.append({"titel": sec_titel(form, items), "link": link, "zeit": ts, "quelle": "SEC EDGAR",
                    "tags_fest": tags})
    return out


def datei_items(sym, ordner):
    B.symbol_ok(sym)
    for name in (sym + ".xml", sym + ".json"):
        path = os.path.join(ordner, name)
        if not os.path.exists(path):
            continue
        if name.endswith(".xml"):
            with open(path, encoding="utf-8") as fh:
                items = parse_rss(fh.read())
        else:
            doc = B.read_json(path)
            items = [{"titel": i["titel"], "link": i.get("link"),
                      "zeit": B._ts(i["zeit_utc"]) if i.get("zeit_utc") else None}
                     for i in doc.get("items", [])]
        for i in items:
            i["quelle"] = "Datei"
        return items
    return []


def load_items(sym, offline=None, getter=None):
    """Eine Quelle wie bisher: Datei (offline) oder Yahoo."""
    if offline:
        return datei_items(sym, offline)
    try:
        return yahoo_items(sym, getter or http)
    except Exception as e:  # noqa: BLE001
        raise B.BoersenFehler("RSS fuer %s nicht lesbar: %s" % (sym, e))


def _schluessel(titel):
    return re.sub(r"\W+", "", titel.lower())[:90]


def _zeile(sym, it):
    tags = list(it.get("tags_fest") or [])
    for t in tag(it["titel"]):
        if t not in tags:
            tags.append(t)
    quelle = it.get("quelle") or ""
    if it.get("herausgeber") and quelle != "Ad-hoc (finanznachrichten.de)":
        quelle += " / " + it["herausgeber"]
    return {"symbol": sym, "zeit": B.fmt_berlin(it["zeit"], True) if it["zeit"] else None,
            "titel": it["titel"], "quelle": quelle, "link": it.get("link"), "tags": tags,
            "stark": bool(STARK & set(tags)), "_ts": it["zeit"]}


def _sortiert(rows):
    rows.sort(key=lambda r: (not r["stark"], not r["tags"], -(r["_ts"] or B.DT(1970, 1, 1)).timestamp()))
    return rows


def _ohne_ts(rows):
    for r in rows:
        r.pop("_ts", None)
    return rows


def _im_fenster(it, since, now):
    return not it["zeit"] or since <= it["zeit"] <= now + B.TD(minutes=5)


def collect(symbols, now, hours, offline=None, getter=None, quellen=None, dateien=None,
            sprache="auto", trader_dir="trader", max_je_titel=15):
    """Meldungen je Symbol aus allen gewaehlten Quellen, gleiche Titel einmal, starke zuerst.
    offline: nur Dateien, kein Netz. quellen: Teilmenge aus google, yahoo, sec, adhoc.
    max_je_titel: je Symbol hoechstens so viele Zeilen (markierte vor unmarkierten)."""
    since = now - B.TD(hours=hours)
    get = getter or http
    quellen = [] if offline else [q for q in (quellen if quellen is not None else QUELLEN) if q != "termine"]
    tabelle = namen(trader_dir)
    cache = Laufcache()
    rows, errors = [], []
    for s in symbols:
        try:
            B.symbol_ok(s)
        except B.BoersenFehler as e:
            errors.append(str(e))
            continue
        name = name_von(s, tabelle)
        found = []
        for ordner in (offline, dateien):
            if ordner:
                found += datei_items(s, ordner)
        for q in quellen:
            if q == "sec" and B.referenz(s) != "us":
                continue
            try:
                if q == "google":
                    for lang in sprachen(s, sprache):
                        found += google_items(s, name, hours, lang, get)
                elif q == "yahoo":
                    found += yahoo_items(s, get)
                elif q == "sec":
                    found += sec_items(s, tabelle, since, get, cache)
                elif q == "adhoc":
                    found += adhoc_items(s, name, get, cache)
            except Exception as e:  # noqa: BLE001 - Netz, XML, JSON: eine Quelle stoppt den Lauf nicht
                errors.append("%s %s: %s" % (q, s, e))
            if not getter:
                B.SLEEP(B.PAUSE)
        found.sort(key=lambda i: RANG.get(i.get("quelle"), 9))
        seen, eigene = set(), []
        for it in found:
            key = _schluessel(it["titel"])
            if not _im_fenster(it, since, now) or key in seen:
                continue
            seen.add(key)
            eigene.append(_zeile(s, it))
        rows += _sortiert(eigene)[:max_je_titel] if max_je_titel else _sortiert(eigene)
    return _ohne_ts(_sortiert(rows)), errors


def markt(now, hours, getter=None, max_zeilen=40):
    """Allgemeine Lage: Wirtschaftsnachrichten, Notenbanken, alle Ad-hoc-Meldungen."""
    since = now - B.TD(hours=hours)
    get = getter or http
    rows, errors, seen = [], [], set()
    for name, url in MARKT:
        try:
            items = parse_rss(get(url))
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (name, e))
            continue
        for it in items:
            _ohne_herausgeber(it)
            key = _schluessel(it["titel"])
            if not _im_fenster(it, since, now) or key in seen:
                continue
            seen.add(key)
            it["quelle"] = name
            rows.append(_zeile("MARKT", it))
        if not getter:
            B.SLEEP(B.PAUSE)
    return _ohne_ts(_sortiert(rows)[:max_zeilen]), errors


ZEITPUNKT = {"pre-market": "vor US-Eroeffnung", "post-market": "nach US-Schluss"}


def termine(symbols, now, tage=14, getter=None):
    """Naechste Quartalszahlen der US-Titel innerhalb von `tage` Tagen (Alpha Vantage, CSV)."""
    us = {s for s in symbols if B.referenz(s) == "us"}
    if not us:
        return [], []
    key = os.environ.get("ALPHAVANTAGE_API_KEY", "").strip() or "demo"
    try:
        text = (getter or http)(AV_TERMINE % urllib.parse.quote(key))
    except Exception as e:  # noqa: BLE001
        return [], ["termine: %s" % e]
    if not text.lstrip().lower().startswith("symbol"):
        return [], ["termine: Alpha Vantage liefert keinen Kalender (%s). Eigenen kostenlosen Schluessel "
                    "als ALPHAVANTAGE_API_KEY setzen." % " ".join(text.split())[:120]]
    heute = B.berlin_day(now)
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        sym = (r.get("symbol") or "").upper()
        if sym not in us:
            continue
        try:
            d = B.D.fromisoformat(r.get("reportDate") or "")
        except ValueError:
            continue
        diff = (d - heute).days
        if 0 <= diff <= tage:
            out.append({"symbol": sym, "datum": d.strftime("%d.%m.%Y"), "in_tagen": diff,
                        "zeitpunkt": ZEITPUNKT.get(r.get("timeOfTheDay") or "", "Uhrzeit offen"),
                        "schaetzung_eps": r.get("estimate") or None, "waehrung": r.get("currency") or None})
    out.sort(key=lambda t: (t["in_tagen"], t["symbol"]))
    return out, []


def main(argv=None):
    p = argparse.ArgumentParser(description="News-Monitor")
    p.add_argument("--tickers")
    p.add_argument("--watchlist", action="store_true")
    p.add_argument("--markt", action="store_true", help="allgemeine Lage: Wirtschaft, Notenbanken, Ad-hoc")
    p.add_argument("--quellen", help="Komma-Liste aus %s (Standard: alle)" % ",".join(QUELLEN))
    p.add_argument("--sprache", choices=("auto", "de", "en", "beide"), default="auto",
                   help="Google News: auto = deutsch fuer .DE-Titel, englisch sonst")
    p.add_argument("--stunden", type=float, default=12)
    p.add_argument("--tage", type=int, default=14, help="Termine: so weit voraus")
    p.add_argument("--max", type=int, default=15, help="hoechstens so viele Meldungen je Titel (0 = alle)")
    p.add_argument("--dateien", help="Ordner mit gespeicherten Scalable-Meldungen, zusaetzlich zu online")
    p.add_argument("--offline", help="nur Dateien aus diesem Ordner, kein Netz")
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.tickers:
            syms = [s.strip().upper() for s in a.tickers.split(",") if s.strip()]
        elif a.watchlist:
            wl = B.read_json(os.path.join(a.trader_dir, "watchlist.json"), required=True)
            syms = [r["symbol"] for r in wl.get("treffer", [])]
        elif a.markt:
            syms = []
        else:
            raise B.BoersenFehler("--tickers, --watchlist oder --markt angeben")
        quellen = list(QUELLEN)
        if a.quellen:
            quellen = [q.strip().lower() for q in a.quellen.split(",") if q.strip()]
            falsch = [q for q in quellen if q not in QUELLEN]
            if falsch:
                raise B.BoersenFehler("unbekannte Quelle(n) %s, erlaubt: %s" % (", ".join(falsch), ", ".join(QUELLEN)))
        now = B.parse_now(a.now)
        rows, errors = collect(syms, now, a.stunden, a.offline, quellen=quellen, dateien=a.dateien,
                               sprache=a.sprache, trader_dir=a.trader_dir, max_je_titel=a.max)
        cal = []
        if "termine" in quellen and not a.offline:
            cal, err = termine(syms, now, a.tage)
            errors += err
        if a.markt and not a.offline:
            mrows, err = markt(now, a.stunden)
            rows += mrows
            errors += err
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"stand": B.fmt_berlin(now, True), "meldungen": rows, "termine": cal, "fehler": errors},
                         indent=2, ensure_ascii=False))
    else:
        print("%d Meldungen der letzten %s Stunden (Stand %s Uhr)" % (len(rows), B.zahl(a.stunden, 0), B.fmt_berlin(now, True)))
        for r in rows:
            print("  %s %-8s %s%s  (%s)" % (r["zeit"] or "?", r["symbol"],
                                            "[%s] " % ", ".join(r["tags"]) if r["tags"] else "", r["titel"], r["quelle"]))
        if cal:
            print("Termine (Quartalszahlen):")
            for t in cal:
                wann = {0: "HEUTE", 1: "morgen"}.get(t["in_tagen"], "in %d Tagen" % t["in_tagen"])
                print("  %-8s %s, %s, %s" % (t["symbol"], t["datum"], wann, t["zeitpunkt"]))
        for e in errors:
            print("  Fehler: " + e)
    return 0 if rows or cal else 1


if __name__ == "__main__":
    sys.exit(main())
