---
name: scalable-alarme
description: >-
  Kursalarme. Klingelt, wenn ein Kurs eine Marke ueber- oder unterschreitet,
  wenn Stop oder Ziel eines offenen Trades erreicht sind, zur
  Glattstellzeit (17:20 Uhr Xetra, 15:50 New York) und zu festen Uhrzeiten wie
  der Xetra-Eroeffnung. Legt Stop, Ziel und Glattstellen mit einem Befehl aus
  dem Plan an, klingelt jeden Alarm nur einmal, schreibt frische Kurse fuer
  scalable-budget und listet die Alarme als Vorlage fuer Scalables eigene
  Preisalarme (create_price_alert). Verwenden bei "sag mir wenn", "Alarm bei",
  "erinnere mich", "Preisalarm", "pruef die Alarme", nach einem Kauf.
argument-hint: "[add|check|list|scalable]"
---

# scalable-alarme

Weil Scalable kein OCO kennt, sind Ziel und Glattstellzeit Alarme. Ohne Alarm
keine Disziplin. Keine Anlageberatung.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/alarme.py" add --from-plan                         # Stop, Ziel, Glattstellen
python3 "${CLAUDE_SKILL_DIR}/alarme.py" add --symbol RHM.DE --typ ueber --wert 1850
python3 "${CLAUDE_SKILL_DIR}/alarme.py" add --typ zeit --wert 09:00 --notiz "Xetra-Eroeffnung"
python3 "${CLAUDE_SKILL_DIR}/alarme.py" check                                   # Exit 0 = Alarm, 2 = keiner
python3 "${CLAUDE_SKILL_DIR}/alarme.py" list
python3 "${CLAUDE_SKILL_DIR}/alarme.py" remove --id 3
python3 "${CLAUDE_SKILL_DIR}/alarme.py" scalable                                # Vorlage fuer create_price_alert
```

## Typen

| Typ | klingelt, wenn |
| --- | --- |
| ueber / unter | Kurs (Kurswaehrung) >= bzw. <= Wert |
| stop / ziel | EUR-Kurs <= Stop bzw. >= Ziel (US-Titel mit eurusd umgerechnet) |
| zeit | Uhrzeit (Berlin) erreicht, nur an Handelstagen |
| glatt | Glattstellzeit des Titels erreicht (US-Titel in New Yorker Zeit) |

Kursalarme klingeln einmal; Zeitalarme einmal pro Handelstag.

## Was beim Klingeln zu tun ist

- **ZIEL**: offene Stop-Order bei Scalable mit `cancel_order` loeschen, dann
  `scalable-order flatten`, scalable-risiko, "ja", verkaufen.
- **STOP**: in Scalable pruefen, ob die Stop-Order ausgefuehrt wurde
  (`list_portfolio_transactions`), dann `scalable-order fill` buchen.
- **GLATTSTELLEN**: wie ZIEL, egal wo der Kurs steht. Ein Day-Trade geht nicht
  ueber Nacht.

## Doppelt halten: lokal und bei Scalable

`check` laeuft nur, wenn es jemand aufruft (zum Beispiel per `/loop 2m` oder
Zeitplan). Darum zusaetzlich die Kursalarme mit Scalables `create_price_alert`
anlegen (Zugriffsstufe "Eingeschraenkte Aenderungen" genuegt); die Vorlage liefert
`alarme.py scalable`. Zeitalarme kann Scalable nicht.

## Kurse

`check` holt Kurse bei Yahoo (inoffiziell, kann verzoegert sein) und schreibt sie
nach `trader/prices.json`. Mit `--offline DATEI` liest es Kurse im Format
`{"kurse": {"SAP.DE": {"kurs": 101.2, "zeit_utc": "2026-12-07T10:00:00Z"}}}`, zum
Beispiel aus Scalables `get_security_quote`.

Eine Order gibt es nur nach scalable-risiko PASS und deinem "ja" in scalable-order.
