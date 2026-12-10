---
name: scalable-journal
description: >-
  Journal-Auswertung. Liest alle abgeschlossenen Trades aus trader/journal.json
  und zeigt, ob die Regel sich nach Scalable-Gebuehren traegt: Trefferquote,
  Schnitt von Gewinn und Verlust, Profitfaktor, Erwartung je Trade in Euro und
  in R, Summe in R, Gebuehren und ihr Anteil am Ergebnis, groesster Rueckgang
  (Drawdown), laengste Verlustserie, Monat fuer Monat. Getrennt nach Papier
  und live, mit Live-Check nach den Papierwochen. Verwenden bei "wie laeuft
  es", "Bilanz", "Statistik", "Trefferquote", "lohnt sich das", "Journal",
  "bin ich bereit fuer live", "Monatsbilanz", nach jedem Handelstag.
argument-hint: "[--modus papier|live] [--jahr 2026 --monat 12]"
---

# scalable-journal

Ein einzelner Trade sagt nichts. Erst viele Trades zeigen, ob die Regel nach
Gebuehren etwas taugt. Die meisten Daytrader verlieren Geld; diese Auswertung
zeigt ehrlich, ob du dazugehoerst. Keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/journal.py"                          # alle Trades
python3 "${CLAUDE_SKILL_DIR}/journal.py" --modus papier           # Papierwochen + Live-Check
python3 "${CLAUDE_SKILL_DIR}/journal.py" --modus live --jahr 2026 --monat 12
python3 "${CLAUDE_SKILL_DIR}/journal.py" --letzte 20 --json
```

## Was es rechnet

| Kennzahl | Bedeutung |
| --- | --- |
| Trefferquote | Anteil der Trades mit Ergebnis ueber 0 nach Gebuehren |
| Erwartung | Ergebnis je Trade im Schnitt, in Euro und in R |
| R | Ergebnis / geplanter Max-Verlust des Kaufs (aus scalable-budget) |
| Profitfaktor | Summe der Gewinne / Summe der Verluste |
| Gebuehren | Summe und Anteil am Ergebnis vor Gebuehren |
| Drawdown | groesster Rueckgang vom bisherigen Hoch der Ergebniskurve |
| Verlustserie | meiste Verlierer hintereinander |

Alles nach Gebuehren und vor Steuern. Was nach Abgeltungsteuer bleibt, rechnet
scalable-steuer.

## Live-Check

Mit `--modus papier` kommt eine Checkliste dazu. Die Grenzen stehen in
`trader/config.json`:

| Schluessel | Standard | Pruefung |
| --- | --- | --- |
| live_min_trades | 30 | genug Papiertrades fuer eine Aussage |
| (fest) | | Erwartung nach Gebuehren ueber 0 |
| live_min_profitfaktor | 1.2 | Gewinne deutlich groesser als Verluste |
| live_max_drawdown_tage | 3 | Drawdown hoechstens 3 x max_tagesverlust_eur |

Der Check ist eine Statistik, keine Erlaubnis. 30 Trades sind wenig; Papier
fuellt immer zum gewuenschten Kurs, live kostet Spread und Schlupf.

## Eingaben

`trader/journal.json`, geschrieben von scalable-order bei jedem Verkauf. Seit
dieser Version traegt jeder Eintrag `risiko_eur` (geplanter Max-Verlust) und
`modus` (`papier` oder `live`). Aeltere Eintraege ohne `modus` zaehlen als
Papier, ohne `risiko_eur` zaehlen sie nur in Euro.

## Hinweise fuer Claude

- Ergebnis immer mit Anzahl der Trades nennen. Unter 30 Trades ausdruecklich
  sagen, dass die Zahlen wenig aussagen.
- Frisst die Gebuehr mehr als ein Drittel des Ergebnisses vor Gebuehren, auf EIX
  und PRIME+ hinweisen (scalable-budget).
- Nie aus dem Live-Check eine Empfehlung machen. Den Wechsel auf `"modus": "live"`
  entscheidet der Nutzer selbst. Eine Order gibt es weiterhin nur nach
  scalable-risiko PASS und seinem ausdruecklichen "ja" in scalable-order.
