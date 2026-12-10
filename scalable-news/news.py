#!/usr/bin/env python3
"""News-Monitor: Schlagzeilen zu deinen Titeln, markiert nach dem, was Kurse bewegt.

    python3 news.py --tickers SAP.DE,RHM.DE --stunden 12
    python3 news.py --watchlist                       # Symbole aus trader/watchlist.json
    python3 news.py --tickers SAP.DE --offline tests/fixtures/news --now "2026-12-07 09:00"

Quelle: Yahoo-Finance-RSS je Symbol (deutsche Titel mit region=DE, lang=de-DE).
Ist Scalables MCP verbunden, liefert get_security_news dieselbe Rolle direkt aus
dem Depot (deutsch oder englisch); Claude kann dessen Meldungen als
{"items":[{"titel":..,"zeit_utc":..,"link":..}]} speichern und mit --offline einlesen.

Markierungen (deutsch und englisch): adhoc, zahlen, prognose, gewinnwarnung,
uebernahme, kapitalmassnahme, dividende, rating, insider, rechtliches.
Eine Ad-hoc-Meldung (Art. 17 MAR) oder Zahlen am selben Tag heissen: Spread,
Luecken und Tempo sind anders als in der Historie. Die Zeitmaschine kennt das nicht.
"""

import argparse
import email.utils
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%s&region=%s&lang=%s"
TAGS = [
    ("adhoc", r"ad[- ]?hoc|insiderinformation|art\. ?17 mar"),
    ("gewinnwarnung", r"gewinnwarnung|profit warning|senkt (die )?prognose|cuts? (its )?(guidance|outlook)"),
    ("zahlen", r"quartal|q[1-4]\b|halbjahr|jahreszahlen|earnings|results|umsatz|revenue|ergebnis"),
    ("prognose", r"prognose|ausblick|guidance|outlook|forecast"),
    ("uebernahme", r"übernahme|uebernahme|takeover|acquisition|acquire|merger|fusion|übernahmeangebot|bid for"),
    ("kapitalmassnahme", r"kapitalerhöhung|kapitalerhoehung|aktienrückkauf|rueckkauf|buyback|share offering|platzierung"),
    ("dividende", r"dividende|dividend"),
    ("rating", r"kursziel|hochgestuft|abgestuft|upgrade|downgrade|price target|kaufempfehlung|rating"),
    ("insider", r"directors'? dealings|eigengeschäft|managers'? transactions|insider"),
    ("rechtliches", r"klage|ermittlung|bafin|sec probe|lawsuit|investigation|kartell|antitrust"),
]
STARK = {"adhoc", "gewinnwarnung", "uebernahme", "zahlen", "kapitalmassnahme"}


def tag(title):
    low = title.lower()
    return [name for name, rx in TAGS if re.search(rx, low)]


def parse_rss(text):
    out = []
    root = ET.fromstring(text)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        try:
            ts = email.utils.parsedate_to_datetime(pub)
            ts = ts.astimezone(B.datetime.timezone.utc).replace(tzinfo=None) if ts.tzinfo else ts
        except (TypeError, ValueError):
            ts = None
        if title:
            out.append({"titel": title, "link": link, "zeit": ts})
    return out


def load_items(sym, offline=None, getter=None):
    if offline:
        B.symbol_ok(sym)
        for name in (sym + ".xml", sym + ".json"):
            path = os.path.join(offline, name)
            if os.path.exists(path):
                if name.endswith(".xml"):
                    with open(path, encoding="utf-8") as fh:
                        return parse_rss(fh.read())
                doc = B.read_json(path)
                return [{"titel": i["titel"], "link": i.get("link"), "zeit": B._ts(i["zeit_utc"]) if i.get("zeit_utc") else None}
                        for i in doc.get("items", [])]
        return []
    region, lang = ("DE", "de-DE") if B.referenz(sym) == "de" else ("US", "en-US")
    get = getter or B.http_get
    try:
        return parse_rss(get(RSS % (B.symbol_ok(sym), region, lang)))
    except Exception as e:  # noqa: BLE001 - Netz und XML, beides soll den Lauf nicht stoppen
        raise B.BoersenFehler("RSS fuer %s nicht lesbar: %s" % (sym, e))


def collect(symbols, now, hours, offline=None, getter=None):
    since = now - B.TD(hours=hours)
    rows, errors = [], []
    for i, s in enumerate(symbols):
        try:
            items = load_items(s, offline, getter)
        except B.BoersenFehler as e:
            errors.append(str(e))
            continue
        for it in items:
            if it["zeit"] and not (since <= it["zeit"] <= now + B.TD(minutes=5)):
                continue
            tags = tag(it["titel"])
            rows.append({"symbol": s, "zeit": B.fmt_berlin(it["zeit"], True) if it["zeit"] else None,
                         "titel": it["titel"], "link": it["link"], "tags": tags, "stark": bool(STARK & set(tags)),
                         "_ts": it["zeit"]})
        if not offline and i + 1 < len(symbols):
            B.SLEEP(B.PAUSE)
    rows.sort(key=lambda r: (not r["stark"], -(r["_ts"] or B.DT(1970, 1, 1)).timestamp()))
    for r in rows:
        r.pop("_ts")
    return rows, errors


def main(argv=None):
    p = argparse.ArgumentParser(description="News-Monitor")
    p.add_argument("--tickers")
    p.add_argument("--watchlist", action="store_true")
    p.add_argument("--stunden", type=float, default=12)
    p.add_argument("--offline")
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
        else:
            raise B.BoersenFehler("--tickers oder --watchlist angeben")
        now = B.parse_now(a.now)
        rows, errors = collect(syms, now, a.stunden, a.offline)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"stand": B.fmt_berlin(now, True), "meldungen": rows, "fehler": errors}, indent=2, ensure_ascii=False))
    else:
        print("%d Meldungen der letzten %s Stunden (Stand %s Uhr)" % (len(rows), B.zahl(a.stunden, 0), B.fmt_berlin(now, True)))
        for r in rows:
            print("  %s %-8s %s%s" % (r["zeit"] or "?", r["symbol"], "[%s] " % ", ".join(r["tags"]) if r["tags"] else "", r["titel"]))
        for e in errors:
            print("  Fehler: " + e)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
