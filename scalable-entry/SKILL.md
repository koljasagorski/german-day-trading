---
name: scalable-entry
description: >-
  Einstiegs-Timer. Beobachtet einen Opening-Range-Breakout Kerze fuer Kerze und
  sagt "warten", "ausgeloest" oder "abgelaufen": Range der ersten 15 Minuten ab
  Xetra 09:00 Uhr bzw. NYSE 09:30 New York, ausgeloest bei der ersten
  abgeschlossenen 5-Minuten-Kerze, die ueber dem Range-Hoch schliesst, nur im
  Einstiegsfenster aus der Config. Schreibt trader/entry.json fuer
  scalable-exit. Verwenden bei "wann steige ich ein", "beobachte SAP",
  "ist der Ausbruch da", "watch", "triggert es", nach scalable-scanner.
argument-hint: "[Symbol]"
---

# scalable-entry

Wartet auf den Moment, statt zu raten. Kein Kauf, nur ein Signal. Keine
Anlageberatung; die Order kommt erst nach scalable-exit, -budget, -risiko und
deinem "ja" in scalable-order.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/entry.py" check SAP.DE                 # einmal pruefen
python3 "${CLAUDE_SKILL_DIR}/entry.py" watch SAP.DE --every 30      # alle 30 s bis ausgeloest/abgelaufen
python3 "${CLAUDE_SKILL_DIR}/entry.py" check AAPL --or-minuten 15
python3 "${CLAUDE_SKILL_DIR}/entry.py" check SAP.DE --richtung short   # Schluss unter dem Range-Tief
python3 "${CLAUDE_SKILL_DIR}/entry.py" check SAP.DE --now "2026-12-07 09:40" --offline DATEI
```

Exit-Code: 0 ausgeloest, 2 warten, 1 abgelaufen oder Fehler.

## Die Regel

1. **Range**: die ersten `--or-minuten` (15) der Referenz-Session. Deutsche Titel:
   Xetra 09:00-09:15 Uhr. US-Titel: 09:30-09:45 New York (meist 15:30-15:45 Uhr
   Berlin).
2. **Ausloesung**: die erste 5-Minuten-Kerze nach der Range, die ueber dem
   Range-Hoch **schliesst**. Ein Docht darueber reicht nicht. Einstieg = deren
   Schlusskurs; Zeitpunkt = Ende der Kerze.
3. **Fenster**: `einstieg_de.nicht_nach` (16:30 Uhr Berlin) bzw.
   `einstieg_us.nicht_nach` (15:00 Uhr New York) aus `trader/config.json`. Spaeter
   ausgeloest heisst "abgelaufen".
4. Nur abgeschlossene Kerzen zaehlen. Die laufende Kerze ist nie ein Signal.
5. **Short** (`--richtung short`): spiegelbildlich, erste Kerze, die unter dem
   Range-Tief schliesst. Umsetzbar bei Scalable nur ueber einen Put-Turbo
   (scalable-turbo), denn Leerverkauf gibt es dort nicht.

## Was es schreibt

`trader/entry.json` bei "ausgeloest": Symbol, Datum, Range-Hoch und -Tief,
Einstieg, Zeit (Berlin). scalable-exit liest das.

## Hinweise fuer Claude

- Bei "warten" sagen, worauf gewartet wird (Schluss ueber X) und bis wann.
- `watch` blockiert die Sitzung; fuer laengeres Beobachten lieber alle paar Minuten
  `check` aufrufen.
- Ist Scalables Connector verbunden: vor jedem `check` die 5-Minuten-Kerzen mit
  `get_security_chart` nach `trader/kurse/SYMBOL.json` schreiben (Format wie in
  scalable-scanner). Das Skript nimmt die frische Datei vor Yahoo.
- Vor dem Weitergeben den aktuellen Kurs mit Scalables `get_security_quote`
  abgleichen: Yahoo kann verzoegert sein.
- Bei Ad-hoc-Meldung oder Zahlen am selben Tag (scalable-news) ausdruecklich warnen.
