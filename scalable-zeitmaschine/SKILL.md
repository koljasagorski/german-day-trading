---
name: scalable-zeitmaschine
description: >-
  Zeitmaschine. Spielt den Rest der Handelssitzung 10.000-mal durch, bevor du
  einen Euro riskierst: jede kuenftige 5-Minuten-Kerze wird aus den Kerzen
  derselben Tageszeit der letzten 60 Tage dieses Titels gezogen. Zeigt, wie oft
  zuerst das Ziel, zuerst der Stop oder keins bis zur Glattstellung kam, die
  Verteilung in R, und wie die gleiche Regel an jedem vergangenen Tag
  ausgegangen waere. Reproduzierbar per Seed. Verwenden bei "wie stehen die
  Chancen", "simuliere den Trade", "Monte Carlo", "Backtest", "lohnt sich das",
  "Zeitmaschine", nach scalable-exit und vor scalable-budget.
argument-hint: "[--replays 10000] [--seed 19]"
---

# scalable-zeitmaschine

Ein ehrlicher Realitaetscheck. Die Zeitmaschine sagt nicht, was passiert, sondern
wie dieser Plan in der jungen Vergangenheit dieses Titels typischerweise
ausgegangen waere. Keine Prognose, keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/zeitmaschine.py" run                        # trader/plan.json
python3 "${CLAUDE_SKILL_DIR}/zeitmaschine.py" run --replays 20000 --seed 7 --write
python3 "${CLAUDE_SKILL_DIR}/zeitmaschine.py" run --json
```

## Wie es rechnet

1. **Simulation**: Startkurs ist der letzte abgeschlossene 5-Minuten-Schluss.
   Jede weitere Kerze bis zur Glattstellzeit wird zufaellig aus den Kerzen
   derselben Tageszeit (+/- 2 Slots) der vergangenen Sitzungen gezogen, als
   Verhaeltnis von Open/Hoch/Tief/Schluss zum vorigen Schluss. Beruehrt eine Kerze
   Stop und Ziel, zaehlt vorsichtig der Stop. Oeffnet sie jenseits davon, fuellt
   der Stop zum Open (Kursluecke).
2. **Historie**: Dieselbe Regel (ORB, gleicher Stop-Typ, gleiches R-Vielfaches)
   an jedem vergangenen Tag: ausgeloest, Ziel, Stop, keins, Summe in R.
3. **Urteil**: "eher guenstig", "nahe am Muenzwurf" oder "eher unguenstig".

Session-Zeiten: Xetra 09:00-17:30 Uhr fuer deutsche Titel, NYSE 09:30-16:00
New York fuer US-Titel. Seed 19 ist Standard, damit jeder dasselbe Ergebnis
nachrechnen kann.

## Was es nicht weiss

- **Gebuehren und Steuern**: Ergebnisse in R sind brutto. Bei Scalable kostet ein
  Round-Trip 1,98-3,98 EUR; Gewinne tragen 26,375 % Abgeltungsteuer + Soli.
  scalable-budget und scalable-steuer rechnen das ein.
- **Nachrichten**: Ad-hoc-Meldungen, Zahlen, Hauptversammlungen, Dividendenabschlaege
  und Handelsaussetzungen kommen in 60 Tagen oft gar nicht vor.
- **Spread und Liquiditaet**: Die Kerzen sind Xetra- bzw. NYSE-Kurse; an gettex/EIX
  kann der Spread breiter sein, besonders ausserhalb der Referenz-Session.

Sag das Ergebnis immer mit diesen Grenzen. Ein "nahe am Muenzwurf" ist ein gutes
Ergebnis fuer die Ehrlichkeit, nicht fuer den Trade.

Eine Order gibt es nur nach scalable-risiko PASS und deinem "ja" in scalable-order.
