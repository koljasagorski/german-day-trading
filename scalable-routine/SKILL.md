---
name: scalable-routine
description: >-
  Papier-Routine ohne dich: spielt jeden Xetra-Handelstag nach Handelsschluss
  im Papiermodus durch, Kerze fuer Kerze und nur mit dem, was zum jeweiligen
  Zeitpunkt bekannt war. Scan (Opening-Range-Breakout, deutsche Titel),
  Plan mit Stop und 2R-Ziel, Stueckzahl inklusive Gebuehren, scalable-risiko
  check_order, simulierter Kauf, Stop/Ziel/Glattstellen um 17:20 Uhr, Journal
  und Tagesbericht mit Trefferquote, R, Gebuehren und Live-Check. Fuer eine
  geplante Aufgabe gedacht, die werktags abends laeuft. Platziert nie eine
  Order und spricht nie mit Scalable. Verwenden bei "Papier-Routine",
  "automatisch papier traden", "taeglicher Lauf", "Routine einrichten",
  "Tag nachspielen", "Tagesbericht", "wie lief die Routine".
argument-hint: "tag [--datum YYYY-MM-DD] | bericht"
---

# scalable-routine

Mehrere Wochen Papiertrades sind die einzige ehrliche Antwort auf die Frage,
ob die Regel nach Gebuehren etwas taugt. Diese Routine sammelt sie, ohne dass
du jeden Tag dabeisitzt. Keine Anlageberatung. Die meisten Daytrader verlieren Geld.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/routine.py" tag                      # heute (ab 17:25 Uhr) + verpasste Tage
python3 "${CLAUDE_SKILL_DIR}/routine.py" tag --datum 2026-12-09   # einen Tag nachspielen
python3 "${CLAUDE_SKILL_DIR}/routine.py" bericht                  # letzter Tagesbericht
bash "${CLAUDE_SKILL_DIR}/geplant.sh"                             # Cloud-Lauf mit Zustand auf einem Branch
```

## Warum nach Handelsschluss statt live

Im Papiermodus gibt es keine echte Ausfuehrung, also auch keinen Grund, den
ganzen Tag eine Sitzung offen zu halten. Die Routine laeuft einmal am Abend und
spielt den Tag in 5-Minuten-Schritten nach. Jede Entscheidung sieht nur Kerzen,
die zu dem Zeitpunkt abgeschlossen waren: Einstieg nach dem Schluss der
Ausloesekerze, Kauf in der naechsten Kerze, danach Kerze fuer Kerze Stop, Ziel
oder 17:20 Uhr. Das Ergebnis ist dasselbe wie live im Papiermodus, kostet aber
eine kurze Sitzung statt einer ganztaegigen.

## Die Regeln

| Schritt | Regel | aus |
| --- | --- | --- |
| Universum | trader/universum.txt, sonst Standard-Universum, nur deutsche Titel | scalable-scanner |
| Einstieg | erster Schluss ueber dem Hoch von 09:00-09:15 Uhr, zwischen nicht_vor und nicht_nach | scalable-entry |
| Stop / Ziel | Range-Mitte, 2R, glatt bis glatt_bis (17:20 Uhr) | scalable-exit |
| Stueckzahl | Max-Verlust inklusive Gebuehren, Limit mit limit_puffer_pct | scalable-budget |
| Pruefung | check_order mit Tageslimit, Trades pro Tag, Cash, Bestand | scalable-risiko |
| Kauf | Limit fuellt in der naechsten Kerze oder verfaellt | Simulation |
| Ausstieg | Stop (bei Luecke zum Eroeffnungskurs), Ziel, sonst glattstellen; Stop und Ziel in einer Kerze: Stop | Simulation |
| Kosten | Scalable-Gebuehr je Ausfuehrung, papier_schlupf_pct (0,05 %) auf Stop und Glattstellen | Simulation |

Kurz-Trades (short) und Turbos spielt die Routine nicht. US-Titel auch nicht:
ihre Session endet erst um 22:00 Uhr.

## Was es schreibt

| Datei | Inhalt |
| --- | --- |
| trader/journal.json | jeder Trade mit `"modus": "papier"`, `"quelle": "scalable-routine"`, Ausstieg, R |
| trader/routine/DATUM.md | Tagesbericht: Trades, nicht gehandelte Signale mit Grund, Bilanz aller Papiertrades, Live-Check |
| trader/routine/DATUM.json | derselbe Bericht maschinenlesbar |
| trader/routine/status.json | gespielte Tage; kein Tag wird doppelt gebucht |
| trader/routine/portfolio.json | Papier-Cash nach dem letzten Tag |

## Geplanter Lauf in der Cloud

`geplant.sh` ist fuer eine geplante Aufgabe, die jedes Mal in einer frischen
Sitzung startet. Weil dort nichts liegen bleibt, holt das Skript den Zustand von
einem eigenen Branch ohne Code (`claude/papier-journal`), spielt die offenen Tage
und committet das Ergebnis dorthin zurueck. Kursdaten: Ist Scalables Connector in
der Sitzung, legt Claude vorher die Kerzen mit `get_security_chart` in
`trader/kurse/` ab; sonst Yahoo, was eine Umgebung mit Netzzugang braucht.

Fehlen an einem Tag Kerzen einzelner Titel, bucht die Routine fuer diesen Tag
nichts und versucht ihn beim naechsten Lauf erneut; `--trotz-luecken` bucht ihn
ohne diese Titel. 5-Minuten-Kerzen gibt es online nur fuer rund einen Monat,
aeltere Tage nur mit `--offline`.

Exit-Codes: 0 gut (auch ohne Trade), 1 Fehler (z. B. keine Kursdaten),
2 `"modus": "live"` in der Config, 3 Push fehlgeschlagen.

## Hinweise fuer Claude

- Im geplanten Lauf nur `bash scalable-routine/geplant.sh` ausfuehren und danach
  den Tagesbericht zusammenfassen: Trades, Tagesergebnis, Bilanz und Live-Check,
  mit Anzahl der Trades. Unter 30 Trades sagen, dass die Zahlen wenig aussagen.
- Nie Scalables Order-Tools aufrufen, nie `"modus"` aendern, nie die Config
  lockern, nie main oder den Code aendern. Die Routine ist Papier, sonst nichts.
- Bei Exit-Code 1 den Fehler nennen (meist: keine Kursdaten) und nicht mit
  erfundenen Kursen weitermachen.
- Den Wechsel auf live entscheidet der Nutzer selbst. Eine echte Order gibt es
  weiterhin nur nach scalable-risiko PASS und seinem ausdruecklichen "ja" in
  scalable-order.
