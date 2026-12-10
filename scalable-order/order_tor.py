#!/usr/bin/env python3
"""Order-Tor als PreToolUse-Hook fuer Claude Code.

Laeuft vor jedem submit_buy_order / submit_sell_order eines MCP-Connectors und
blockiert den Aufruf (Exit-Code 2), solange nicht alles zutrifft:

  - trader/config.json steht auf "modus": "live", und der Wechsel wurde mit
    ticket.py live protokolliert
  - ein Ticket dieser Seite (Kauf/Verkauf) ist FREIGEGEBEN: PASS von
    scalable-risiko und dein Ja, beide hoechstens 10 Minuten alt, beide fuer
    genau diese Order und im Modus live
  - nennt der Aufruf eine ISIN oder eine Stueckzahl, passen sie zum Ticket

Der Hook liest JSON von stdin ({"tool_name": .., "tool_input": .., "cwd": ..}).
Der Ordner ist <cwd>/trader oder die Umgebungsvariable SCALABLE_TRADER_DIR.
Es gilt immer die echte Uhr. Bei jedem Fehler wird blockiert.

Grenzen: Der Hook wirkt nur in Claude Code mit installiertem Plugin (oder
eigenem Eintrag in .claude/settings.json), nicht in claude.ai oder der
Desktop-App. Er liest dieselben lokalen Dateien wie ticket.py. Er ersetzt
weder Scalables Zugriffsstufe noch die Genehmigungskarte fuer submit_*.

    python3 order_tor.py --pruefen buy      # von Hand: duerfte jetzt ein Kauf raus?
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ticket as T  # noqa: E402

B = T.B
TOOL = re.compile(r"(?:^|__)submit_(buy|sell)_order$")
MENGE = re.compile(r"quantity|shares|stueck|stück|units|pieces|menge", re.I)


def werte(x, key=""):
    """Alle (schluessel, wert)-Paare eines verschachtelten Tool-Inputs."""
    if isinstance(x, dict):
        for k, v in x.items():
            yield from werte(v, str(k))
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from werte(v, key)
    else:
        yield key, x


def passt(o, tool_input):
    """Widerspricht der Aufruf dem Ticket? -> grund oder None"""
    isin = str(o.get("isin") or (o["symbol"] if B.ist_isin(o["symbol"]) else "")).upper()
    for k, v in werte(tool_input):
        if isinstance(v, str) and B.ist_isin(v.strip()) and v.strip().upper() != isin:
            return "ISIN %s im Aufruf, das Ticket lautet auf %s" % (v.strip().upper(), isin or "keine ISIN")
        if MENGE.search(k) and not isinstance(v, bool):
            try:
                n = float(v)
            except (TypeError, ValueError):
                continue
            if abs(n - float(o["stueck"])) > 1e-9:
                return "%s Stueck im Aufruf, das Ticket lautet auf %d" % (B.zahl(n, 0), o["stueck"])
    return None


def pruefe(side, tool_input, d, now=None):
    """-> (erlaubt, text)"""
    state = B.read_json(os.path.join(d, "state", "broker.json"), {}) or {}
    cfg = B.load_config(os.path.join(d, "config.json"))
    if B.modus(cfg) == "live" and not T.live_bestaetigt(state):
        return False, "Modus live ist nicht protokolliert: der Nutzer muss ihn mit \"ja, live handeln\" freigeben (ticket.py live)"
    tickets, why = T.freigegeben_live(d, side, now)
    if not tickets:
        return False, why
    gruende = []
    for o in tickets:
        g = passt(o, tool_input or {})
        if g is None:
            return True, "Ticket FREIGEGEBEN: %s" % T.plain(o)
        gruende.append(g)
    return False, "; ".join(gruende)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    d = os.environ.get("SCALABLE_TRADER_DIR")
    try:
        if argv and argv[0] in ("-h", "--help"):
            print(__doc__)
            return 0
        if argv and argv[0] == "--pruefen":
            side, tool_input = (argv[1] if len(argv) > 1 else "buy"), {}
            d = d or "trader"
        else:
            data = json.load(sys.stdin)
            m = TOOL.search(str(data.get("tool_name", "")))
            if not m:
                return 0
            side, tool_input = m.group(1), data.get("tool_input")
            d = d or os.path.join(data.get("cwd") or os.getcwd(), "trader")
        ok, text = pruefe(side, tool_input, d)
    except Exception as e:  # noqa: BLE001 - im Zweifel blockieren
        ok, text = False, "Order-Tor konnte nicht pruefen (%s: %s)" % (type(e).__name__, e)
    if ok:
        print("Order-Tor: " + text)
        return 0
    print("Order-Tor BLOCKIERT: %s. Keine Order abschicken; erst scalable-risiko, ticket.py show und das Ja des "
          "Nutzers (ticket.py approve). Diese Sperre nicht umgehen und keine Dateien in trader/state von Hand aendern."
          % text, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
