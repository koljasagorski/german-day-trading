---
name: scalable-exit
description: >-
  Ausstiegsplaner. Legt Stop, Kursziel und Glattstellzeit fest, bevor du
  einsteigst: Stop an der Range-Mitte, am Range-Tief, prozentual oder als Preis,
  Ziel als Vielfaches des Risikos (Standard 2R), glatt bis 17:20 Uhr bei
  Xetra-Titeln bzw. 15:50 New York bei US-Titeln. Plant die Umsetzung fuer
  Scalable Capital, das keine OCO-/Bracket-Orders kennt: Stop-Loss als echte
  Order, Ziel und Glattstellzeit als Alarm. Schreibt trader/plan.json.
  Verwenden bei "wo setze ich den Stop", "Kursziel", "Exit planen", "wann raus",
  "Plan fuer den Trade", nach scalable-entry.
argument-hint: "[--stop or-mitte] [--ziel 2R]"
---

# scalable-exit

Erst der Ausstieg, dann der Einstieg. Wer den Stop vorher kennt, kennt sein Risiko.
Keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --write                         # aus trader/entry.json
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --stop or-tief --ziel 1.5R --write
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --symbol SAP.DE --einstieg 245.10 --stop 242.50 --ziel 2R --write
python3 "${CLAUDE_SKILL_DIR}/exit.py" show
```

## Stop, Ziel, Zeit

| Option | Bedeutung |
| --- | --- |
| `--stop or-mitte` | Mitte der Opening Range (Standard) |
| `--stop or-tief` | Tief der Opening Range (long) |
| `--stop or-hoch` | Hoch der Opening Range (short) |
| `--stop pct:0.8` | 0,8 % unter dem Einstieg |
| `--stop 242.50` | fester Preis |
| `--ziel 2R` | Einstieg + 2 x Risiko je Stueck (Standard) |
| `--ziel 250` | fester Preis |

Warum 2R als Standard: Bei Scalable kostet jede Ausfuehrung an Xetra und gettex
1,99 EUR, an der EIX 0,99 EUR (PRIME+ ab 250 EUR: 0). Dazu kommt der Limit-Puffer
beim Kauf. Ein 1R-Ziel landet netto unter 1:1, und scalable-risiko misst netto.

Short-Plaene (aus `scalable-entry --richtung short` oder `--richtung short`) haben den
Stop ueber und das Ziel unter dem Einstieg. Leerverkauf gibt es bei Scalable nicht;
umgesetzt wird ein Short-Plan nur mit einem Put-Turbo (scalable-turbo).

Glattstellen: `glatt_bis` aus `trader/config.json`. Deutsche Titel 17:20 Uhr
Berlin (vor der Xetra-Schlussauktion um 17:30), US-Titel 15:50 New York (meist
21:50 Uhr Berlin; gettex und EIX handeln bis 23:00, aber nach US-Schluss werden
Spreads weit).

## Umsetzung bei Scalable

Scalable bietet kein OCO und keine Bracket-Order. Zwei offene Verkaufsorders auf
dieselben Stuecke gehen nicht sauber. Darum:

1. **Kauf** als Limit-Order (scalable-budget setzt das Limit leicht ueber den Einstieg).
2. **Stop-Loss** als echte Stop-Order bei Scalable, sofort nach der Ausfuehrung
   (`scalable-order stop`).
3. **Ziel und Glattstellzeit** als Alarm (`scalable-alarme add --from-plan`, dazu
   `create_price_alert` in Scalable). Klingelt es: Stop loeschen (`cancel_order`),
   dann verkaufen (`scalable-order flatten`).

## Waehrung

Kurse im Plan sind in der Waehrung der Kursdaten: deutsche Listings EUR, US-Titel
USD. scalable-budget rechnet mit `eurusd` in Euro um, denn Scalable handelt in Euro.

Ein Stop ist ein Plan, keine Garantie: Bei Kursluecken oder schnellen Maerkten
fuellt er schlechter. Eine Order gibt es nur nach scalable-risiko PASS und deinem
"ja" in scalable-order.
