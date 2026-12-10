---
name: scalable-order
description: >-
  Order-Ausfuehrung fuer Scalable Capital. Zeigt jede Order als Klartext-Ticket
  (Stueck, Limit, Handelsplatz Xetra/gettex/EIX, Stop-Loss danach, Ziel als
  Alarm, Max-Verlust inkl. Gebuehren), holt dein ausdrueckliches "ja" fuer genau
  diese Order, protokolliert es woertlich und fuehrt sie dann ueber Scalables
  offiziellen MCP-Connector aus: preview_buy_order, Kosten und
  Basisinformationsblatt zeigen, submit_buy_order. Papiermodus ist Standard
  (simulierte Ausfuehrung, denn Scalable hat kein Demokonto). Baut nach dem
  Kauf das Stop-Loss-Ticket, das Glattstell-Ticket, bucht Ausfuehrungen ins
  Depot und ins Steuer-Journal. Erklaert die Einrichtung des Scalable-MCP in
  Claude. Verwenden bei "kauf das", "order abschicken", "ausfuehren", "Stop
  setzen", "glattstellen", "raus aus der Position", "Scalable verbinden",
  "Papiermodus", oder nachdem scalable-risiko PASS meldet.
argument-hint: "[Ticketnummer]"
---

# scalable-order

Der einzige Skill in diesem Paket, der zu einer echten Order fuehren kann. Darum
der strengste. Eine Order erreicht Scalable nur nach **drei Toren**, jedes Mal:

1. **scalable-risiko hat genau diese Order heute mit PASS bewertet** (Fingerabdruck).
2. **Der Nutzer hat im Chat ein ausdrueckliches "ja" fuer genau diese Order getippt.**
3. **Scalable selbst** zeigt in `preview_buy_order` Kosten, Basisinformationsblatt
   und Warnungen und verlangt die Bestaetigung; zusaetzlich fragt Claudes eigene
   "Einmal erlauben / Ablehnen"-Karte, weil `submit_*`-Tools auf "Genehmigung
   erforderlich" stehen.

Kein Ja, keine Order. Keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/ticket.py" show                                # Tickets, BEREIT oder nicht
python3 "${CLAUDE_SKILL_DIR}/ticket.py" approve --index 1 --reply "ja"       # Antwort woertlich pruefen + protokollieren
python3 "${CLAUDE_SKILL_DIR}/ticket.py" papier --index 1 --kurs 100.85       # Papiermodus: simuliert ausfuehren
python3 "${CLAUDE_SKILL_DIR}/ticket.py" result --index 1 --status ausgefuehrt --order-id ID --stueck 36 --kurs 100.85
python3 "${CLAUDE_SKILL_DIR}/ticket.py" stop --symbol SAP.DE                 # Folge-Ticket: Stop-Loss-Verkauf
python3 "${CLAUDE_SKILL_DIR}/ticket.py" flatten --symbol SAP.DE              # Verkaufsticket fuer den Bestand
python3 "${CLAUDE_SKILL_DIR}/ticket.py" nachziehen --symbol SAP.DE           # Stop auf Einstand (nach +1R)
python3 "${CLAUDE_SKILL_DIR}/ticket.py" fill --symbol SAP.DE --side sell --stueck 36 --kurs 102.90
python3 "${CLAUDE_SKILL_DIR}/ticket.py" log
```

`ticket.py` spricht nie mit Scalable. Es rendert Tickets, prueft, ob eine Antwort
ein echtes Ja ist, und fuehrt das Protokoll. Die Order selbst schickt Claude ueber
den Scalable-Connector, und nur im Modus `"live"`.

## Dateien

| Datei | Inhalt |
| --- | --- |
| `trader/orders.json` | vorgeschlagene Orders (scalable-budget; `stop`/`flatten` ersetzen sie) |
| `trader/state/risk.json` | Urteile von scalable-risiko; nur ein PASS von heute ist BEREIT |
| `trader/state/broker.json` | jedes Ja, Nein, platziert, ausgefuehrt, mit Max-Verlust |
| `trader/portfolio.json` | Cash und Bestand, aktualisiert bei jeder Ausfuehrung |
| `trader/journal.json` | abgeschlossene Trades mit Gebuehren fuer scalable-steuer |

## Was als Ja zaehlt

- Die Antwort beginnt mit **"ja"** ("ja", "ja, kaufen", "ja 36 SAP.DE").
  "ok", "passt", "mach", "go" zaehlen nicht.
- Keine Frage, keine Bedingung, kein Zweifel ("ja, aber...", "ja, wenn...",
  "ja, warte"), keine Sammelfreigabe ("ja, alle").
- Nennt die Antwort eine Zahl, muss sie zur Order passen (Stueck, Limit, Stop).
  "ja, 31 Stueck" fuer eine Order ueber 36 Stueck ist kein Ja.
- Ein Ja gilt fuer **eine** Order und nur heute. Aendert sich die Order, braucht
  sie eine neue Risikopruefung und ein neues Ja.

Immer `approve` mit der woertlichen Antwort aufrufen, nie selbst entscheiden.

## Ablauf bei Scalable (Modus "live")

Scalable bietet **keine OCO- und keine Bracket-Orders**. Ein Day-Trade sind darum
bis zu drei Orders, jede mit eigenem Ja:

1. **Kauf**: `search_securities` (ISIN bestaetigen) -> `list_order_venues`
   (ist der Handelsplatz aus dem Ticket fuer dieses Wertpapier freigeschaltet?
   Sonst stoppen und neu planen) -> `get_security_quote` (EUR-Kurs, Geld und
   Brief am Handelsplatz mit dem Ticket abgleichen und nach `trader/prices.json`
   schreiben, dann scalable-risiko erneut: es prueft den Spread; bei US-Titeln
   Stop und Limit im gleichen prozentualen Abstand setzen) -> `preview_buy_order` (ISIN,
   Stueck, Ordertyp Limit, Limitpreis, Handelsplatz) -> Kosten, Basisinformationsblatt
   und Warnungen dem Nutzer zeigen -> Ja -> `submit_buy_order`.
   Ergebnis mit `ticket.py result` buchen.
2. **Stop-Loss** gleich nach der Ausfuehrung: `ticket.py stop --symbol X` ->
   scalable-risiko -> Ja -> `preview_sell_order` / `submit_sell_order` als
   Stop-Order (Stop-Market).
3. **Ziel und Glattstellzeit** als Alarm (scalable-alarme, zusaetzlich
   `create_price_alert` fuer das Ziel). Klingelt einer: offene Stop-Order mit
   `cancel_order` loeschen, `ticket.py flatten`, scalable-risiko, Ja, verkaufen.
4. **Stop nachziehen** bei +1R (Alarm `einstand`): alte Stop-Order mit
   `cancel_order` loeschen, `ticket.py nachziehen --symbol X` (Standard: Einstand
   inkl. beider Gebuehren; `--stop PREIS` fuer einen eigenen Wert, nur nach oben),
   scalable-risiko, Ja, neue Stop-Order. Ein Trailing-Stop fehlt bei Scalable.

**Turbos** (aus scalable-turbo): Das Ticket nennt Typ, Basiswert, Knock-out und
Emittent; Kurse unter 1 EUR mit drei Nachkommastellen. Vor `preview_buy_order` das
Basisinformationsblatt gegen das Ticket pruefen (Typ, Schwelle, Bezugsverhaeltnis,
Emittent). Scalable prueft die Derivate-Freischaltung selbst; lehnt die Vorschau ab,
stoppen. Stop-Loss und Glattstellen laufen auf die ISIN des Turbos, die Alarme auf
den Basiswert.

**Gueltigkeit**: Limit- und Stop-Limit-Orders gelten bei Scalable bis zu 360 Tage.
Bietet die Vorschau eine Tagesgueltigkeit an, diese waehlen. Sonst eine nicht
ausgefuehrte Kauf-Order spaetestens zum Ende des Einstiegsfensters (Alarm
`verfall`) mit `cancel_order` loeschen, alle offenen Orders zur Glattstellzeit.

Ordertypen bei Scalable: Market (Kauf mit automatischem Schutzlimit 4 % ueber
Brief, nur Tagesgueltigkeit), Limit, Stop (Stop-Market), Stop-Limit, dazu
Take-Profit und Stop-Loss als Verkaufsvarianten. Kein Trailing-Stop, kein OCO.
Nur ganze Stuecke im Orderhandel (Bruchstuecke gibt es nur im Sparplan).

## Einrichtung: Scalable-MCP in Claude

Stand Dezember 2026 (Scalable "Agentic Investing", seit 25. August 2026):

1. Im Scalable-**Web** unter Profil > Sicherheit > Agentic Investing aktivieren
   und in der App bestaetigen. Zugriffsstufe zunaechst **"Nur lesen"**: reicht fuer
   Kurse, Charts, News, Depot und Watchlists. **"Vollzugriff"** erst, wenn du live
   handeln willst. Die Stufe gilt fuer alle verbundenen Assistenten und Depots.
2. In Claude: Anpassen > Konnektoren > eigenen Konnektor hinzufuegen, Server-Adresse
   laut Scalable-Anleitung (derzeit `https://mcp.scalable.capital/mcp`). Anmeldung
   und 2FA passieren auf Scalables Seite. **Passwort und Codes nie in den Chat.**
3. **Tool-Berechtigungen** im Konnektor setzen:
   - `submit_buy_order`, `submit_sell_order`, `cancel_order`: **Genehmigung erforderlich**.
     Nie "Immer erlauben".
   - `upsert_savings_plan`, `remove_savings_plan`: **Blockiert** (gehoert nicht zum Daytrading).
   - Lesende Tools (`get_*`, `list_*`, `search_*`) und `preview_*`: "Immer erlauben" ist ok.
     Eine Vorschau platziert keine Order.
4. Pruefen: Depotuebersicht lesen lassen (`get_portfolio_overview`) und in der App
   vergleichen.

In Claude Code die Order-Tools auf ask halten (`.claude/settings.json`):
`"permissions": {"ask": ["mcp__scalable__submit_buy_order", "mcp__scalable__submit_sell_order", "mcp__scalable__cancel_order"]}`
(der Praefix haengt vom Namen ab, den du dem Konnektor gibst). Nie in `allow`.

## Papiermodus

Scalable hat kein Demokonto. Standard ist darum `"modus": "papier"` in
`trader/config.json`: Tickets, Ja-Pruefung und Risiko laufen echt, die Ausfuehrung
wird mit `ticket.py papier --kurs` simuliert (Kurs aus `get_security_quote` oder
scalable-alarme). Erst nach Wochen im Papiermodus und nur auf ausdruecklichen
Wunsch des Nutzers `"modus": "live"` setzen.

## Regeln fuer Claude

- Nie eine Order ohne PASS, ohne protokolliertes Ja und ausserhalb von `"live"` abschicken.
- Nie mehrere Orders mit einem Ja. Nie ein Ja aus frueheren Nachrichten uebernehmen.
- Kosten und Basisinformationsblatt aus `preview_*` immer zeigen, bevor um das Ja gebeten wird.
- Faellt die Vorschau anders aus als das Ticket (Preis, Handelsplatz, Kosten), stoppen und neu pruefen.
- Getting out geht immer vor: Ein Verkauf aus dem Bestand wird nie durch Tageslimits blockiert.
- Ein Stop ist ein Plan, keine Garantie: in schnellen Maerkten oder ueber Kursluecken fuellt er schlechter.
