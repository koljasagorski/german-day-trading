---
name: scalable-risiko
description: >-
  Risiko-Manager. Prueft jede Order gegen deine Grenzen, bevor sie zu Scalable
  darf: Handelsplatz offen (Xetra, gettex, EIX, Feiertage, US-Titel nie ueber
  Xetra), Einstiegsfenster, Stop vorhanden, Verlust am Stop inkl. Gebuehren unter
  dem Max-Verlust, Chance:Risiko netto, Tagesverlust-Limit, Trades pro Tag,
  Duplikate, Cash-Puffer, Positions- und Ordergroesse, kein Leerverkauf. Meldet
  PASS oder BLOCK mit Grund und speichert die Urteile, damit scalable-order nur
  gepruefte Orders zeigt. Ein Verkauf aus dem Bestand wird nie durch Tageslimits
  blockiert. Verwenden bei "pruef die Order", "ist das sicher", "Risiko-Check",
  "darf ich den Trade", "wie viel habe ich heute riskiert", immer vor scalable-order.
argument-hint: "[Pfad zu orders.json]"
---

# scalable-risiko

Das Tor zwischen Vorschlag und Depot. Ein BLOCK ist endgueltig fuer diese Order:
Sie geht nicht zum Nutzer fuer ein Ja und nicht zu Scalable. Die meisten Daytrader
verlieren Geld; diese Grenzen halten jeden Verlust und jeden Tag klein. Sie machen
keinen Trade zum Gewinner. Keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/check.py"                            # trader/orders.json, schreibt trader/state/risk.json
python3 "${CLAUDE_SKILL_DIR}/check.py" --json
python3 "${CLAUDE_SKILL_DIR}/check.py" --no-write
python3 "${CLAUDE_SKILL_DIR}/check.py" --no-write --now "2026-12-07 09:40"   # nur ausprobieren
```

Ein PASS wird nur mit der echten Uhr gespeichert; `--now` geht allein mit `--no-write`.
Zusaetzlich BLOCK: Market-Kauf (`market_kauf_erlaubt` ist aus), im Modus live kein
frischer Geld/Brief-Kurs von Scalable in `trader/prices.json` (`kurs_pflicht_live`),
Limit mehr als `max_limit_ueber_brief_pct` (2 %) ueber dem Brief, Stop-Verkauf ohne
Stop-Preis. Die Tageslimits zaehlen jede Order einmal, auch spaet gebuchte und mit
`ticket.py fill` nachgetragene Kaeufe. Cash und Bestand kommen aus
`trader/portfolio.json`, nicht aus dem echten Depot: vor einer Live-Order mit
`get_portfolio_overview` abgleichen.

Exit-Code 0, wenn alle PASS sind, sonst 1.

## Was es liest und schreibt

| Datei | Inhalt |
| --- | --- |
| `trader/orders.json` | vorgeschlagene Orders |
| `trader/config.json` | deine Grenzen (Vorlage: scalable-budget/config.example.json) |
| `trader/portfolio.json` | Cash und Bestand; fehlt sie, gilt das Budget als Cash |
| `trader/state/broker.json` | was heute platziert, ausgefuehrt, geschlossen wurde |
| `trader/state/risk.json` | die Urteile mit Fingerabdruck jeder Order |

## Die Pruefungen (Kauf)

BLOCK bei: Sperrliste; Formfehler (ganze Stueck, Ordertyp market/limit/stop/stop_limit,
Handelsplatz); Handelsplatz geschlossen oder Feiertag; US-Titel ueber Xetra; ausserhalb
`nicht_vor`-`nicht_nach`; kein Stop (stop_pflicht); Verlust am Stop inkl. Round-Trip-
Gebuehren ueber `max_verlust_pro_trade_eur` (gemessen vom Limit); Chance:Risiko netto
unter `min_chance_risiko`; heutiger Verlust + offenes Risiko + dieses ueber
`max_tagesverlust_eur`; `max_trades_pro_tag` oder `max_orders_pro_tag` erreicht;
dieselbe Order heute schon platziert; Volumen ueber Cash minus Puffer, `max_order_eur`
oder `max_position_pct`; Spread ueber `max_spread_anteil_pct` (25 %) des Verlusts am Stop.

## Spread

Der Spread kostet bei jedem Round-Trip, und an gettex und EIX ausserhalb der
Xetra-Zeiten oft mehr als die Gebuehr. Hat Claude mit Scalables
`get_security_quote` Geld und Brief nach `trader/prices.json` geschrieben
(`{"kurse": {"SAP.DE": {"kurs": .., "geld": .., "brief": .., "waehrung": "EUR", "zeit_utc": ".."}}}`,
nicht aelter als `kurs_max_alter_min`), rechnet die Pruefung: Spread in Prozent x
Volumen. Ueber `max_spread_anteil_pct` des Verlusts am Stop: BLOCK. Ab der Haelfte:
Hinweis. Fehlt der Kurs im Modus live: Hinweis "Spread ungeprueft".

Seit 1.6 zusaetzlich BLOCK: Gebuehren ueber `max_gebuehren_anteil_pct` (20, hart 20) des
Verlusts am Stop, mit Mindesteinsatz fuer diesen Stop-Abstand in der Meldung; Tagesstopp
nach `max_verlusttrades_pro_tag` (2) Verlusttrades; Kauf nach `einstieg_spaetestens_berlin`
(21:30); 30 Min. vor bis 15 Min. nach einem Termin aus `trader/termine.json`
(`{"termine": [{"zeit": "2026-12-16 20:00", "name": "Fed"}]}`, Berliner Zeit; Fed, EZB,
US-Daten und Zahlen aus `/scalable-news --markt` dort eintragen); im Modus live ein Konto
(Cash + Bestand) unter `min_konto_live_eur` (50).

Ein BLOCK gilt auch, wenn der Nutzer im Chat "volles Risiko" oder mehr Hebel verlangt.
Nicht umgehen, nicht direkt ueber den Connector kaufen: sagen, was blockiert.

Hinweis (kein BLOCK): Volumen
unter `min_order_eur`; US-Preise aus Umrechnung; ausserhalb der Referenz-Session
(breite Spreads an gettex/EIX); Papiermodus.

Orders werden in Dateireihenfolge geprueft, als waeren die vorigen ausgefuehrt:
Ein Paket, das einzeln passt und zusammen eine Grenze reisst, wird erkannt.

## Verkauf

Raus muss immer gehen. Ein Verkauf wird nur blockiert, wenn er mehr Stueck
verkauft als im Bestand (Leerverkauf) oder fehlerhaft ist. Tageslimits,
Einstiegsfenster und Gebuehren werden beim Verkauf hoechstens Hinweise.

## Turbos (Knock-outs)

Tickets aus scalable-turbo (`"instrument": "turbo"`) pruefen Uhr, Fenster und
Waehrung am **Basiswert**. Zusaetzlich BLOCK bei: `derivate_erlaubt` nicht true; Call
fuer short oder Put fuer long; Knock-out nicht hinter dem Stop oder naeher als
`ko_abstand_faktor` (2) x Stop-Abstand; Knock-out naeher als `ko_min_abstand_pct` (1,5, hart
1,5) % am Basiswert; Hebel ueber `max_hebel` (20, hart 50); Produktkurs
aelter als `kurs_max_alter_min`. Jedes Turbo-Ticket bekommt die Hinweise
Knock-out/Totalverlust (Glattstellen ist Pflicht) und Emittentenrisiko. Eine ISIN
ohne Turbo-Angaben wird blockiert.

## Was es nicht kennt

Margin (Wertpapierkredit), Leerverkauf, Optionsscheine, Faktor-Zertifikate und
Krypto sind in diesem Paket nicht vorgesehen. Short geht nur ueber Put-Turbos. Die Pattern-Day-Trader-Regel der USA gilt bei Scalable nicht.
Nach PASS kommt scalable-order: dort braucht jede Order noch dein ausdrueckliches "ja".
