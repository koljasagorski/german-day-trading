---
name: scalable-budget
description: >-
  Budget-Manager in Euro. Berechnet die Stueckzahl aus Budget, Max-Verlust pro
  Trade und den Scalable-Gebuehren (Xetra 1,99 EUR, gettex 1,99 EUR, EIX 0,99 EUR,
  im PRIME+ an der EIX ab 250 EUR gratis), mit Cash-Puffer, Positionsgrenze und
  Max-Order. Rechnet US-Kurse mit EUR/USD um, zeigt den Max-Verlust am Stop inkl.
  Gebuehren und was am Ziel nach Abgeltungsteuer bleibt. Schreibt das
  Kauf-Ticket nach trader/orders.json. Verwenden bei "wie viele Stueck", "wie
  viel kaufen", "Positionsgroesse", "Budget", "was riskiere ich", "lohnt sich das
  nach Gebuehren", nach scalable-exit und vor scalable-risiko.
argument-hint: "[--eurusd 1.08]"
---

# scalable-budget

Die Stueckzahl folgt aus dem Risiko, nicht aus dem Bauchgefuehl. Keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
cp "${CLAUDE_SKILL_DIR}/config.example.json" trader/config.json   # einmal, dann anpassen
python3 "${CLAUDE_SKILL_DIR}/size.py"                             # Vorschau
python3 "${CLAUDE_SKILL_DIR}/size.py" --write                     # -> trader/orders.json
python3 "${CLAUDE_SKILL_DIR}/size.py" --eurusd 1.08 --write       # US-Titel
```

## Die Rechnung

```
Limit            = Einstieg x (1 + limit_puffer_pct/100)        (Standard 0,2 %)
Risiko je Stueck = Limit - Stop                                 (in EUR)
Gebuehren        = Kauf + Verkauf am Handelsplatz
Stueck           = abrunden((max_verlust_pro_trade_eur - Gebuehren) / Risiko je Stueck)
                   gedeckelt durch (Cash - Puffer), max_position_pct, max_order_eur
Max-Verlust      = Stueck x Risiko + Gebuehren
Netto am Ziel    = Stueck x (Ziel - Limit) - Gebuehren - Steuer
```

Beispiel (Testdaten): SAP.DE, Einstieg 100,80, Stop 99,75, Ziel 102,90, Xetra,
max. 50 EUR Verlust: Limit 101,00, 36 Stueck, Volumen 3.636 EUR, Gebuehren
3,98 EUR, Max-Verlust 48,98 EUR, am Ziel netto 47,43 EUR nach 26,375 % Steuer.

## Gebuehren bei Scalable (Stand 12/2026)

| Handelsplatz | FREE | PRIME+ (4,99 EUR/Monat) |
| --- | --- | --- |
| Xetra (09:00-17:30) | 1,99 EUR | 1,99 EUR |
| gettex (07:30-23:00) | 1,99 EUR | 1,99 EUR |
| EIX (07:30-23:00, teils ab 06:00) | 0,99 EUR | 0 EUR ab 250 EUR, sonst 0,99 EUR |

Konditionen aendern sich (gettex wurde zum 1.9.2026 teurer). Eigene Werte in
`trader/config.json` unter `"gebuehren": {"gettex": 0.99}` ueberschreiben.

Im Daytrading zaehlen Gebuehren doppelt: Bei 50 EUR Max-Verlust sind 3,98 EUR
Round-Trip schon 8 %. Ueber `max_gebuehren_anteil_pct` (20 %) warnt der Manager.
Fuer viele Trades lohnt sich der Blick auf EIX und PRIME+.

## Die Config (trader/config.json)

| Schluessel | Standard | Bedeutung |
| --- | --- | --- |
| budget_eur | 5000 | Spielgeld fuer Daytrading |
| preismodell | free | free oder prime |
| handelsplatz_de / handelsplatz_us | xetra / gettex | wo gehandelt wird (US nie Xetra) |
| eurusd | 1.08 | USD je EUR fuer US-Titel; vor jedem Trade aktualisieren |
| max_verlust_pro_trade_eur | 50 | Verlust am Stop inkl. Gebuehren |
| max_tagesverlust_eur | 150 | danach keine neuen Einstiege |
| max_trades_pro_tag | 3 | Einstiege pro Tag |
| min_chance_risiko | 1.0 | netto nach Gebuehren |
| einstieg_de | 09:15-16:30, glatt 17:20 | Berliner Zeit |
| einstieg_us | 09:45-15:00, glatt 15:50 | New Yorker Zeit |
| modus | papier | papier oder live |
| kirchensteuer | 0 | 0, 8 oder 9 |
| quelle | auto | Kursquelle: auto (Scalable-Dateien, sonst Yahoo), scalable, yahoo |
| kurs_max_alter_min | 15 | so alt duerfen Scalable-Kurse und -Kerzen sein |
| max_spread_anteil_pct | 25 | Spread hoechstens dieser Anteil am Verlust am Stop |
| einstand_bei_r | 1.0 | Alarm "Stop nachziehen" bei diesem Vielfachen von R (0 = aus) |
| derivate_erlaubt | false | Turbos (scalable-turbo) nur mit true |
| ko_abstand_faktor / max_hebel | 2.0 / 20 | Grenzen fuer Turbos |

## US-Titel

Yahoo liefert US-Kurse in USD, Scalable handelt in EUR. Die Umrechnung mit
`eurusd` ist eine Naeherung: Vor der Order den EUR-Kurs mit `get_security_quote`
holen und Stop und Limit im gleichen prozentualen Abstand setzen. Der Manager warnt
bei jedem US-Ticket.

## Short und Hebel

Fuer einen Short-Plan rechnet scalable-budget nicht: Leerverkauf gibt es bei
Scalable nicht. Short und Hebel laufen ueber scalable-turbo, das die Stueckzahl fuer
den Turbo selbst rechnet.

Danach immer scalable-risiko. Eine Order gibt es nur nach PASS und deinem "ja" in
scalable-order.
