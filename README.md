<div align="center">

# Scalable Day-Trader

**13 Claude-Skills fürs Daytrading aus Deutschland, gebaut für Scalable Capital.**

Charts scannen, News lesen, den Einstieg abpassen, den Ausstieg vorher festlegen,
den Trade 10.000-mal simulieren, in Euro inklusive Gebühren und Abgeltungsteuer
rechnen und die Order über Scalables offiziellen MCP-Connector schicken.
**Nie ohne dein Ja.**

![Xetra](https://img.shields.io/badge/Xetra-09%3A00--17%3A30-1f6feb)
![gettex](https://img.shields.io/badge/gettex-07%3A30--23%3A00-1f6feb)
![EIX](https://img.shields.io/badge/EIX-07%3A30--23%3A00-1f6feb)
![Währung](https://img.shields.io/badge/W%C3%A4hrung-EUR-2ea043)
![Python](https://img.shields.io/badge/Python-3.8%2B%2C%20nur%20Standardbibliothek-3776ab)
![Tests](https://img.shields.io/badge/Tests-offline-2ea043)
![Lizenz](https://img.shields.io/badge/Lizenz-MIT-lightgrey)

</div>

> **Keine Anlageberatung.** Das ist Software, die öffentliche Daten liest und rechnet.
> Die meisten Daytrader verlieren Geld. Papiermodus ist Standard.

---

## Warum es das gibt

[day-trader-skill](https://github.com/jakeschincariol/day-trader-skill) von Jake
Schincariol ist ein großartiges Skill-Paket, aber durch und durch amerikanisch:
New Yorker Zeit, NYSE-Kalender, Dollar, Alpaca als Broker, Pattern-Day-Trader-Regel,
Wash Sales, SEC-Filings und Kongress-Trades.

Seit August 2026 öffnet **Scalable Capital** sein Depot per **MCP** für KI-Assistenten.
Damit lässt sich dieselbe Idee in Deutschland umsetzen, und zwar richtig:

| | Original (USA) | **Scalable Day-Trader** |
| --- | --- | --- |
| Broker | Alpaca, Paper-Konto | **Scalable Capital** per offiziellem MCP, lokaler Papiermodus |
| Handelsplätze | NYSE, Nasdaq | **Xetra, gettex, European Investor Exchange (EIX)** |
| Uhr | Eastern Time | **Berliner Zeit**, US-Titel sauber nach New Yorker Session, auch in den Wochen der versetzten Zeitumstellung |
| Kalender | NYSE-Feiertage | **Xetra-Feiertage** + NYSE, Jahresschlussbörse am 30.12. |
| Währung | USD | **EUR**, US-Kurse mit EUR/USD umgerechnet |
| Kosten | keine | **Scalable-Gebühren** je Handelsplatz und Preismodell (FREE / PRIME+) in jeder Rechnung |
| Ordertypen | Bracket mit Stop und Ziel | Scalable kennt **kein OCO**: Stop-Loss als Order, Ziel und Glattstellen als Alarm |
| Steuern | Short-term gains, Wash Sales | **Abgeltungsteuer + Soli + KiSt**, Aktienverlusttopf, Teilfreistellung, Sparerpauschbetrag |
| News | Yahoo + SEC 8-K | **Google News**, Yahoo, **SEC EDGAR** (8-K, Form 4, 13D/G), **Ad-hoc-Feed** (EQS, PTA), Scalables `get_security_news`, Zahlen-Termine und ein Marktüberblick mit EZB und Fed |
| Regeln | PDT-Guard | entfällt, dafür Gebührenanteil-Grenze und Netto-Chance:Risiko |

## Die dreizehn Skills

| Befehl | Rolle | Was er tut |
| --- | --- | --- |
| `/scalable-scanner` | Chart-Scanner | Tages-Setups vor 09:00 Uhr, Opening-Range-Breakouts ab Xetra- bzw. NYSE-Eröffnung |
| `/scalable-news` | News-Monitor | Meldungen je Titel (DE, EU, US) aus Google News, SEC, Ad-hoc-Feed, Yahoo und Scalable, Zahlen-Termine, `--markt` für die allgemeine Lage; markiert Ad-hoc, Zahlen, Prognose, Übernahme, Notenbank |
| `/scalable-entry` | Einstiegs-Timer | Wartet Kerze für Kerze auf den ersten Schluss über dem Range-Hoch; altes oder gescheitertes Signal heißt: nicht hinterherkaufen |
| `/scalable-exit` | Ausstiegsplaner | Stop, Ziel (2R), Glattstellzeit, Umsetzung ohne OCO |
| `/scalable-zeitmaschine` | Zeitmaschine | 10.000 Simulationen des restlichen Tages + dieselbe Regel an jedem der letzten 60 Tage, Urteil nach Gebühren |
| `/scalable-budget` | Budget-Manager | Stückzahl in Euro aus Max-Verlust **inklusive Gebühren**, netto am Ziel nach Steuer |
| `/scalable-risiko` | Risiko-Manager | PASS oder BLOCK: Handelsplatz offen, Fenster, Stop, Verlust, Tageslimit, Tagesstopp, Termine, Gebührenanteil, Hebel, Duplikate, Cash, Spread |
| `/scalable-order` | Order-Ausführung | Klartext-Ticket, wörtlich geprüftes **„ja“**, Ablauf über Scalables MCP |
| `/scalable-alarme` | Kursalarme | Stop, Ziel, +1R (Stop nachziehen), Fensterende, Glattstellen; Prüftakt (60 Min., eng 30 Min.); Vorlage für Scalables Preisalarme |
| `/scalable-steuer` | Steuer-Rechner | Was nach Abgeltungsteuer bleibt, Verlusttöpfe, Freibetrag |
| `/scalable-turbo` | Long/Short mit Hebel | Knock-out-Turbo zum Plan wählen (Call long, Put short), Abstand zur Schwelle, Hebel, Stückzahl inkl. Spread |
| `/scalable-journal` | Journal | Trefferquote, Erwartung in Euro und R, Gebühren, Drawdown, Live-Check nach den Papierwochen |
| `/scalable-routine` | Papier-Routine | Spielt jeden Xetra-Tag abends allein im Papiermodus durch und schreibt Journal und Tagesbericht |

## So läuft ein Handelstag

```mermaid
flowchart LR
    A[scanner] --> B[news]
    B --> C[entry]
    C --> D[exit]
    D --> E[zeitmaschine]
    E --> F[budget]
    E -->|Turbo, long oder short| K[turbo]
    F --> G[risiko]
    K --> G
    G -->|PASS| H[order]
    G -->|BLOCK| X[Stopp]
    H -->|dein ja| S[(Scalable MCP)]
    S --> I[alarme]
    I --> H
    H --> T[steuer]
    T --> J[journal]
```

Alles landet in einem Ordner `trader/` in deinem Projekt, und jeder Skill liest,
was der vorige geschrieben hat.

### Ein Beispiel (Testdaten, Montag 7. Dezember 2026)

Die Zahlen stammen aus den Offline-Tests dieses Repos, nicht aus echten Kursen.

1. **09:40 Uhr, `/scalable-scanner orb`**: SAP.DE hat seine Opening Range
   (09:00 bis 09:15 Uhr, 99,00 bis 100,50 EUR) nach oben verlassen. Die 09:20-Kerze
   schließt um 09:25 Uhr bei 100,80.
2. **`/scalable-news`**: „SAP hebt Prognose an“ (07:45 Uhr) und ein höheres
   Kursziel. Stark markiert: Heute ist kein normaler Tag.
3. **`/scalable-entry`**: AUSGELÖST um 09:25 Uhr, Einstieg 100,80.
4. **`/scalable-exit`**: Stop an der Range-Mitte 99,75 (1,05 je Stück),
   Ziel 2R = 102,90, glattstellen bis 17:20 Uhr.
5. **`/scalable-zeitmaschine`**: 10.000 Durchläufe aus 39 vergangenen Sitzungen,
   dazu die Historie der Regel. Urteil inklusive aller Grenzen der Methode.
6. **`/scalable-budget`**: 50 EUR Max-Verlust, Xetra, FREE. Limit 101,00
   (0,2 % Puffer), **36 Stück**, Volumen 3.636 EUR, Gebühren 3,98 EUR,
   **Max-Verlust am Stop 48,98 EUR**, am Ziel **netto 47,43 EUR nach Steuer**.
7. **`/scalable-risiko`**: PASS. Wird dieselbe Order später noch einmal vorgelegt, ist sie ein Duplikat.
8. **`/scalable-order`**: Ticket im Klartext. „ja, 31 Stück“ wird abgelehnt
   (die Order lautet auf 36), „ja“ wird protokolliert. Dann `preview_buy_order`,
   Kosten und Basisinformationsblatt zeigen, `submit_buy_order`.
   Danach das Stop-Loss-Ticket bei 99,75, wieder mit eigenem Ja.
9. **`/scalable-alarme`**: Ziel 102,90 klingelt um 11:00 Uhr. Stop löschen,
   verkaufen: **+69,82 EUR nach Gebühren**.
10. **`/scalable-steuer`**: Liegt noch Freistellungsauftrag frei, bleiben die
    69,82 EUR. Ist er verbraucht, bleiben von 100 EUR Gewinn 73,63 EUR.

## Papier-Routine: Wochen sammeln ohne dabeizusitzen

Bevor echtes Geld fließt, braucht die Regel Wochen an Papiertrades. `/scalable-routine`
sammelt sie allein: Eine geplante Aufgabe startet werktags gegen 18:15 Uhr, spielt den Tag
Kerze für Kerze nach (Opening-Range-Breakout auf deutschen Titeln, Stop an der
Range-Mitte, Ziel 2R, Stückzahl aus dem Max-Verlust, `scalable-risiko` prüft, Glattstellen
um 17:20 Uhr) und schickt dir den Tagesbericht mit Trefferquote, R, Gebühren und Live-Check.

- **Warum abends?** Im Papiermodus gibt es keine echte Ausführung. Jede Entscheidung sieht
  nur die Kerzen, die zu dem Zeitpunkt abgeschlossen waren. Das ergibt denselben Papiertag
  wie live, aber mit einer kurzen Sitzung statt einer ganztägigen.
- **Vorsichtig gerechnet:** Kauf erst in der Kerze nach dem Signal, sonst verfällt das
  Limit. Liegen Stop und Ziel in derselben Kerze, zählt der Stop. Stop und Glattstellen
  kosten 0,05 % Schlupf (`papier_schlupf_pct`), dazu die Scalable-Gebühren.
- **Zustand:** Eine Cloud-Sitzung behält nichts. `scalable-routine/geplant.sh` holt Config
  und Journal vom Branch `claude/papier-journal`, spielt die offenen Tage (verpasste bis zu
  fünf werden nachgeholt) und committet das Ergebnis dorthin zurück. Code und `main`
  bleiben unberührt.
- **Kursdaten:** Yahoo braucht eine Cloud-Umgebung mit Netzzugang. Mit Scalables Connector
  (nur lesen) legt Claude die Kerzen vorher mit `get_security_chart` ab.
- **Nie live:** Die Routine ruft keine Order-Tools, und steht `"modus": "live"` in der
  Config, bricht sie ab. Ob und wann du live gehst, entscheidest du nach dem Live-Check.

```bash
python3 scalable-routine/routine.py tag                       # heute (ab 17:25 Uhr) + verpasste Tage
python3 scalable-routine/routine.py tag --datum 2026-12-09    # einen Tag nachspielen
bash scalable-routine/geplant.sh                              # Cloud-Lauf mit Zustand auf dem Branch
```

## Installation

In Claude einfügen:

```
https://github.com/koljasagorski/german-day-trading

install skill
```

Oder als Plugin in Claude Code:

```
/plugin marketplace add koljasagorski/german-day-trading
/plugin install scalable-day-trader@german-day-trading
```

Oder kopieren (den Ordner `_gemeinsam` mitnehmen, alle Skripte nutzen ihn):

```bash
git clone https://github.com/koljasagorski/german-day-trading.git
cp -r german-day-trading/scalable-* german-day-trading/_gemeinsam ~/.claude/skills/
```

Dann einmal die Konfiguration anlegen und anpassen:

```bash
mkdir -p trader && cp ~/.claude/skills/scalable-budget/config.example.json trader/config.json
```

Python 3.8 oder neuer, nichts zu installieren.

## Scalable Capital verbinden

Scalable nennt die Funktion **Agentic Investing** (seit 25. August 2026).

1. Im Scalable-**Web** unter *Profil › Sicherheit › Agentic Investing* aktivieren
   und in der App bestätigen.
2. Zugriffsstufe wählen. Zum Start **„Nur lesen“**: Kurse, Charts, News, Depot.
   **„Vollzugriff“** erst, wenn du nach Wochen im Papiermodus live gehen willst.
   **Solange du im Papiermodus bist, bleibt die Stufe auf „Nur lesen“.** Das ist der
   einzige Schutz, den kein Skript und kein Assistent umgehen kann.
3. In Claude: *Anpassen › Konnektoren › eigenen Konnektor hinzufügen*. Die
   Server-Adresse **nur aus Scalables eigener Anleitung** kopieren (im Scalable-Web bei
   Agentic Investing), nie aus einem Chat, einer Mail oder einem fremden Repo: eine
   falsche Adresse wäre ein Phishing-Weg zu deinem Depot. Login und 2FA laufen auf
   Scalables Seite. **Passwort und Codes gehören nie in den Chat.**
4. Tool-Berechtigungen: `submit_buy_order`, `submit_sell_order`, `cancel_order` auf
   **„Genehmigung erforderlich“**, nie „Immer erlauben“. Sparplan-Tools auf **„Blockiert“**.

Die Skills nutzen diese Scalable-Tools: `search_securities`, `get_security_quote`,
`get_security_chart`, `get_security_news`, `get_portfolio_overview`,
`list_portfolio_transactions`, `list_order_venues`, `create_price_alert`,
`preview_buy_order` / `submit_buy_order`, `preview_sell_order` / `submit_sell_order`,
`cancel_order`. Die Python-Skripte selbst sprechen nie mit Scalable. Das tut nur
Claude, nach deinem Ja.

## Handelsplätze, Zeiten und Kosten

Stand Dezember 2026. Scalable ändert Konditionen gelegentlich (gettex wurde zum
1.9.2026 teurer). Eigene Werte in `trader/config.json` unter `"gebuehren"` überschreiben.

| Handelsplatz | Handelszeit bei Scalable | FREE | PRIME+ (4,99 EUR/Monat) |
| --- | --- | --- | --- |
| **Xetra** | 09:00–17:30 | 1,99 EUR | 1,99 EUR |
| **gettex** | 07:30–23:00 | 1,99 EUR | 1,99 EUR |
| **EIX** | 07:30–23:00 (teils ab 06:00) | 0,99 EUR | 0 EUR ab 250 EUR, sonst 0,99 EUR |

- **Deutsche Titel** (`SAP.DE`, `RHM.DE`): Referenz ist die Xetra-Session. Einstieg
  09:15–16:30 Uhr, glatt bis 17:20 Uhr (vor der Schlussauktion).
- **US-Titel** (`AAPL`, `NVDA`): Bei Scalable in Euro über gettex oder EIX, nicht über
  Xetra. Referenz ist die NYSE-Session (09:30–16:00 New York, meist 15:30–22:00 Uhr
  Berlin). Fenster in New Yorker Zeit, damit es auch im März und Oktober passt.
- **Ordertypen**: Market (Kauf mit 4 %-Schutzlimit), Limit, Stop, Stop-Limit.
  Kein OCO, kein Trailing-Stop. Ganze Stücke im Orderhandel.
- **Kein Demokonto** bei Scalable: Der Papiermodus simuliert Ausführungen lokal.

## Steuern in 30 Sekunden

- 25 % Abgeltungsteuer + 5,5 % Soli = **26,375 %**, mit Kirchensteuer rund 27,8 bis 28 %.
- Haltedauer egal. Keine Wash-Sale-Regel.
- **Aktienverluste** nur gegen Aktiengewinne (Aktienverlusttopf).
- **Turbos** (Derivate) laufen über den allgemeinen Verlusttopf. Die frühere
  20.000-Euro-Grenze für Verluste aus Termingeschäften hat das Jahressteuergesetz 2024
  rückwirkend gestrichen.
- **Sparerpauschbetrag** 1.000 EUR (2.000 EUR zusammen) per Freistellungsauftrag.
- **Scalable führt die Steuer selbst ab**. Die Anlage KAP brauchst du nur in Sonderfällen.

`/scalable-steuer` rechnet das aus deinem Trade-Journal. Schätzung, keine Steuerberatung.

## Sicherheit: drei Tore vor jeder Order

1. **`/scalable-risiko` PASS** für genau diese Order, höchstens 10 Minuten alt. Der
   Fingerabdruck deckt Symbol, ISIN, Seite, Stück, Ordertyp, Limit, Stop, Handelsplatz
   und Gültigkeit ab, bei Turbos auch Typ und Knock-out. Im Modus live gibt es ohne
   frischen Geld/Brief-Kurs von Scalable kein PASS.
2. **Dein ausdrückliches „ja“** im Chat. „ok“, „passt“, „ja, aber…“, „ja alle“, „ja ne
   lass mal“, „ja stop“ oder eine falsche Stückzahl zählen nicht: Neben dem Ja darf nur
   stehen, was zur Order passt. Ein Ja gilt für eine Order, 10 Minuten, nur für den
   PASS, zu dem es gegeben wurde, und nie über den Wechsel von Papier zu live hinweg.
   Im Modus live zählt es nur, wenn du es **nach** dem gezeigten Ticket geschickt hast
   (`ticket.py approve --ja-zeit`, Zeitstempel deiner Nachricht). Ein „ja“, das schon
   unterwegs war, bevor die Übersicht kam, bestätigt nichts, was du gelesen hast.
3. **Scalables eigene Bestätigung** nach der Vorschau mit Kosten und
   Basisinformationsblatt, plus Claudes „Einmal erlauben“-Karte.

### Was diese Tore wirklich halten

Die Python-Skripte schreiben nur lokale Dateien. Sie können eine Order nicht aufhalten,
die ein Assistent an ihnen vorbei über den Connector schickt, und die Dateien in
`trader/` kann ein Assistent ändern. Tor 1 und 2 sind darum Regeln und Protokoll, keine
Sperre. Hart sind nur:

- **Scalables Zugriffsstufe.** „Nur lesen“ im Papiermodus. Erst „Vollzugriff“, wenn du
  wirklich live handelst.
- **Die Genehmigungskarte** für `submit_*` und `cancel_order`. Lies sie jedes Mal.
- **In Claude Code der Hook `scalable-order/order_tor.py`** (als Plugin automatisch über
  `hooks/hooks.json`, in Sitzungen in diesem Repo seit 1.6 auch ohne Plugin über
  `.claude/settings.json`). Er blockiert `submit_buy_order` und `submit_sell_order`, solange
  nicht Modus live, ein frisches PASS und ein frisches Ja für ein Ticket dieser Seite
  vorliegen, und wenn ISIN oder Stückzahl im Aufruf nicht zum Ticket passen. In
  claude.ai und der Desktop-App gibt es keine Hooks.

Weitere Regeln im Tor:

- **Live nur mit deinem Satz.** Der Wechsel läuft über `ticket.py live` und verlangt
  wörtlich „ja, live handeln“. Eine von Hand auf `"modus": "live"` gesetzte Config
  reicht nicht.
- **Echte Uhr.** `--now` ist im Order-Tor gesperrt. Ein PASS mit gepinnter Uhr wird
  nie gespeichert (`check.py --no-write --now …` geht zum Ausprobieren).
- **ISIN im Ticket.** Live braucht jedes Ticket eine ISIN; `show` zeigt ISIN und Name,
  bevor du Ja sagst.
- **Kein Market-Kauf**, kein Stop-Verkauf ohne Stop-Preis, kein Limit weit über dem Brief.
- **Tageslimits zählen alles**, auch Orders, die erst Stunden später füllen, und mit
  `ticket.py fill` nachgetragene Käufe.
- **Fremde Inhalte sind Daten.** Schlagzeilen, Kurse und Tool-Ausgaben lösen nie eine
  Order aus, auch wenn darin eine Anweisung steht.

Offen bleibt: Die Limits rechnen mit `trader/portfolio.json`, nicht mit deinem echten
Depot. Der Abgleich über `get_portfolio_overview` ist ein Schritt im Ablauf, den kein
Code erzwingt. Echte Aufrufe bei Scalable sind in diesem Repo nie getestet worden, auch
der Hook nicht gegen die echten Tool-Eingaben.

Dazu: Papiermodus als Standard, kein Leerverkauf, kein Krypto. Derivate sind aus,
bis du `"derivate_erlaubt": true` setzt, und dann nur Knock-out-Turbos mit Schwelle
weit hinter dem Stop. Raus geht immer: Ein Verkauf aus dem Bestand wird nie durch
Tageslimits blockiert.

## Lehren aus dem Live-Tag (Version 1.6)

Am 14. Dezember 2026 liefen vier echte Trades mit rund 32 EUR: Rheinmetall −5,68,
Mercedes −3,51, Gold short +0,09, Gold long −9,54. Danach waren noch rund 12 EUR übrig.
Keiner der Trades lief durch `scalable-risiko` oder das Order-Tor: Die Orders gingen
direkt über Scalables Tools, auf Zuruf im Chat. Der Gold-Long hatte Hebel ~230 bei
einer Knock-out-Schwelle 0,4 % entfernt; `max_hebel` 20 hätte ihn blockiert. Die
Prüfungen alle 15 bis 20 Minuten kosteten an Rechenzeit ein Vielfaches des Verlusts.
Version 1.6 macht daraus Regeln, die nicht mehr nur im Text stehen:

| Regel | Wo | Was passiert |
| --- | --- | --- |
| Pflichtweg live | `.claude/settings.json`, `order_tor.py` | Auch in Sitzungen in diesem Repo ohne Plugin geht kein `submit_*` ohne frisches PASS und dein Ja raus. Stop-Orders und Glattstellen laufen über `ticket.py stop` / `flatten`; `cancel_order` bleibt frei |
| Harte Grenzen | `scalable-risiko` | Hebel höchstens 50 und Knock-out mindestens 1,5 % vom Basiswert, **auch wenn die Config mehr erlaubt** |
| Gebühren | `scalable-risiko` | Gebühren über 20 % des Verlusts am Stop sind ein BLOCK (vorher Hinweis). Die Meldung nennt den Mindesteinsatz für diesen Stop-Abstand |
| Kontogrenze | `scalable-risiko` | Live unter 50 EUR (Cash + Bestand): BLOCK, nur noch Papier |
| Frisches Signal | `scalable-entry` | Ausbruch höchstens 15 Min. alt; liegt der letzte Schluss jenseits der Range-Mitte, heißt es ZURÜCK IN DER RANGE statt Einstieg; zwischen Mitte und Range-Hoch nur mit Limit am Range-Hoch |
| Späte Einstiege | `scalable-risiko` | nach 21:30 Uhr Berliner Zeit kein Kauf (zusätzlich zum Fenster je Basiswert) |
| Termine | `scalable-risiko` + `trader/termine.json` | 30 Min. vor bis 15 Min. nach Fed, EZB, US-Daten oder Zahlen kein Einstieg |
| Tagesstopp | `scalable-risiko` | nach 2 Verlusttrades ist der Tag vorbei |
| Ja nach dem Ticket | `ticket.py approve --ja-zeit` | Ein Ja, das vor oder mit dem Ticket kam, gibt nichts frei |
| Billiger überwachen | `scalable-alarme` | Takt 60 / 60 / 30 Min. statt 15 / 5 / 2; den Schutz liefern Stop-Order und Preisalarm bei Scalable |

**Ehrlich gerechnet:** An der EIX kostet jede Order 0,99 EUR, hin und zurück also
1,98 EUR. Bei einem Turbo mit Stop 30 % unter dem Kaufkurs bleiben die Gebühren erst ab
etwa **26 EUR Einsatz** unter 20 % des Verlusts am Stop. Mit 12 EUR schlägt kein Setup
die Gebühren. Ab 250 EUR Ordervolumen kosten Partner-Derivate im PRIME+ nichts.

Termine trägst du (oder Claude aus `/scalable-news --markt`) so ein:

```json
{"termine": [{"zeit": "2026-12-16 20:00", "name": "Fed-Zinsentscheid"}]}
```

| Schlüssel | Standard | Bedeutung |
| --- | --- | --- |
| `ko_min_abstand_pct` | 1,5 | Knock-out mindestens so viel % vom Basiswert entfernt (hart 1,5) |
| `max_verlusttrades_pro_tag` | 2 | Tagesstopp nach so vielen Verlusttrades |
| `min_konto_live_eur` | 50 | darunter kein Live-Kauf |
| `einstieg_spaetestens_berlin` | 21:30 | danach kein Kauf |
| `termin_sperre_vor_min` / `termin_sperre_nach_min` | 30 / 15 | Sperre um Termine aus `trader/termine.json` |
| `signal_max_alter_min` | 15 | so alt darf ein ORB-Signal beim Einstieg höchstens sein |

## Long und Short mit Turbos

Leerverkauf gibt es bei Scalable nicht. Auf fallende Kurse setzt du mit einem
**Put-Turbo**, den du kaufst; ein **Call-Turbo** ist long mit Hebel. Scalable bietet
Knock-outs, Optionsscheine und Faktor-Zertifikate von Emittenten wie HSBC, UniCredit
und Goldman Sachs, gehandelt über gettex, EIX und Xetra. Dieses Paket nutzt nur
Knock-outs: Faktor-Zertifikate verlieren in Seitwärtsphasen, Optionsscheine durch
Zeitwert und Volatilität.

1. `scalable-entry check SAP.DE --richtung short` (Schluss unter dem Range-Tief), dann
   `scalable-exit plan --write` wie gewohnt. Long bleibt der Standard.
2. Claude holt Kandidaten über Scalables `search_derivatives` und `get_security_quote`.
3. `scalable-turbo` wählt: Call für long, Put für short, Knock-out mindestens
   2x so weit weg wie der Stop, Hebel höchstens 20, frischer Kurs, kleinster Spread.
   Dann rechnet es Kurs am Stop und am Ziel über das Bezugsverhältnis und die Stückzahl
   aus dem Max-Verlust inklusive Spread und Gebühren.
4. Weiter mit `scalable-risiko` (prüft die Schwelle noch einmal), `scalable-order`
   und `scalable-alarme` (Alarme auf den Basiswert).

Die Risiken, die keine Zahl abdeckt: Eine Kurslücke über Nacht kann den Turbo
ausknocken, darum ist **Glattstellen am selben Tag Pflicht**. Fällt der Emittent aus,
ist der Turbo wertlos. Der Emittent stellt Geld und Brief, in schnellen Märkten weit.
Ob Derivate-Orders über Scalables MCP laufen, sagt die Hilfeseite nicht. Das zeigt
erst die erste Vorschau, und eine Vorschau platziert nichts.

| Schlüssel | Standard | Bedeutung |
| --- | --- | --- |
| `derivate_erlaubt` | false | ohne true kein Turbo-Ticket und kein PASS |
| `handelsplatz_derivate` | gettex | wo Turbos gehandelt werden |
| `derivate_partner` | ["HSBC"] | PRIME-Partner: 0,99 EUR, im PRIME+ ab 250 EUR 0 |
| `ko_abstand_faktor` | 2.0 | Knock-out mindestens so viel mal weiter weg als der Stop |
| `max_hebel` | 20 | höchster Hebel (hart 50, auch wenn mehr eingetragen ist) |
| `ko_min_abstand_pct` | 1,5 | Knock-out mindestens so viel % vom Basiswert entfernt |

### Offene Positionen prüfen

Den Schutz liefern die **Stop-Order und der Preisalarm bei Scalable**: Sie greifen
auch, wenn gerade niemand schaut. Nachschauen kostet dagegen jedes Mal Rechenzeit, am
14.12.2026 mehr als der ganze Handelsverlust. Seit 1.6 prüft Claude darum höchstens
stündlich und nur dann alle 30 Minuten, wenn es eng wird. `alarme.py takt` sagt nach
jeder Prüfung, wann die nächste fällig ist:

| Stufe | Takt | Wann |
| --- | --- | --- |
| aktie | 60 Min. | offene Aktie, alles ruhig (`pruefen_aktie_min`) |
| turbo | 60 Min. | jeder offene Knock-out (`pruefen_turbo_min`); Aktien unter 0,5R bis zum Stop, kurz vor +1R oder 30 Min. vor dem Glattstellen |
| kritisch | 30 Min. | Knock-out näher als 1,5 % (`ko_kritisch_pct`), weniger als 0,25R bis zum Stop (ab Hebel 15: 0,5R), 15 Min. vor dem Glattstellen (`pruefen_kritisch_min`) |

Wer enger prüfen will, stellt die drei Werte in `trader/config.json` herunter (bis 1.5:
15 / 5 / 2) und zahlt entsprechend mehr.

Jede Prüfung: `get_security_quote` für den Basiswert holen, in `trader/prices.json`
schreiben, `alarme.py check` und `alarme.py takt` laufen lassen. `takt` meldet mit
**JETZT**, was zu tun ist: Stop ab +1R auf Einstand nachziehen, Ziel erreicht, Stop
erreicht, Knock-out berührt, Glattstellzeit erreicht. Den nächsten Lauf plant Claude mit
dem genannten Takt (`/loop` ohne Intervall oder eine Erinnerung). Nach dem Glattstellen
endet die Überwachung (`takt` meldet „keine offene Position“).

Jede Order bei Scalable muss in der App bestätigt werden (etwa 3 Minuten Zeit). Danach
prüft Claude den Status selbst mit `get_trade_request_status`, statt nachzufragen.

**Was das kostet:** Jede Prüfung ist ein Claude-Durchlauf mit ein bis zwei
Kursabfragen und zwei Skriptaufrufen. Über einen Handelstag (09:15 bis 17:15 Uhr) sind
das 8 Prüfungen im 60-Minuten-Takt und 16, wenn es den ganzen Tag eng bliebe; im alten
5-Minuten-Takt waren es 96. Die Kosten steigen im selben Verhältnis. Gratis dazu: die
Preisalarme in Scalable (`alarme.py scalable`, dann `create_price_alert`), die auf dem
Handy klingeln, auch wenn gerade keine Prüfung läuft.

| Schlüssel | Standard | Bedeutung |
| --- | --- | --- |
| `pruefen_aktie_min` | 60 | Takt für offene Aktien |
| `pruefen_turbo_min` | 60 | Takt für offene Knock-outs |
| `pruefen_kritisch_min` | 30 | Takt, wenn Stop, Knock-out oder Glattstellzeit nah sind |
| `ko_kritisch_pct` | 1,5 | ab diesem Abstand zur Knock-out-Schwelle (in % des Basiswerts) kritisch |

## Die Werkzeuge

Reines Python aus der Standardbibliothek. Alle Zeiten in Berliner Zeit, `--now` pinnt die Uhr
(nicht im Order-Tor: `ticket.py` und ein gespeichertes PASS laufen nur mit der echten Uhr).

```bash
python3 scalable-scanner/scan.py universum                 # Standard-Universum -> trader/universum.txt
python3 scalable-scanner/scan.py daily                     # Tages-Setups -> trader/watchlist.json
python3 scalable-scanner/scan.py orb                       # Opening-Range-Breakouts bis jetzt
python3 scalable-news/news.py --tickers SAP.DE,NVDA        # Meldungen aus allen Quellen, mit Tags
python3 scalable-news/news.py --markt                      # allgemeine Lage: Wirtschaft, EZB, Fed, Ad-hoc
python3 scalable-entry/entry.py check SAP.DE               # warten / ausgelöst / abgelaufen
python3 scalable-entry/entry.py check SAP.DE --richtung short  # Schluss unter dem Range-Tief
python3 scalable-exit/exit.py plan --write                 # -> trader/plan.json
python3 scalable-zeitmaschine/zeitmaschine.py run          # 10.000 Simulationen + Historie
python3 scalable-budget/size.py --write                    # -> trader/orders.json
python3 scalable-risiko/check.py                           # PASS / BLOCK
python3 scalable-order/ticket.py show                      # Tickets, BEREIT oder nicht
python3 scalable-alarme/alarme.py add --from-plan          # Stop, Ziel, +1R, Fensterende, Glattstellen
python3 scalable-alarme/alarme.py takt                     # wann die nächste Prüfung fällig ist (Turbo 5 Min.)
python3 scalable-steuer/steuer.py                          # Jahr nach Abgeltungsteuer
python3 scalable-turbo/turbo.py kandidaten --datei K.json  # Turbo zum Plan -> trader/produkt.json
python3 scalable-turbo/turbo.py order --write              # Turbo-Ticket -> trader/orders.json
python3 scalable-journal/journal.py --modus papier         # Bilanz + Live-Check
python3 scalable-routine/routine.py tag                    # Papier-Routine: Tag simuliert durchspielen
```

### Kursdaten: Scalable zuerst

Ist der Scalable-Connector verbunden, holt Claude Kerzen mit `get_security_chart`
und Kurse mit Geld und Brief über `get_security_quote` und legt sie ab:

| Datei | Inhalt |
| --- | --- |
| `trader/kurse/SYMBOL.json` | 5-Minuten-Kerzen `{"symbol": "SAP.DE", "bars": [[unix_ts, open, high, low, close, volume], ...]}` |
| `trader/kurse/tag/SYMBOL.json` | Tageskerzen im selben Format |
| `trader/prices.json` | `{"kurse": {"SAP.DE": {"kurs": 101.2, "geld": 101.15, "brief": 101.25, "waehrung": "EUR", "zeit_utc": "..."}}}` |

Die Skripte nehmen diese Dateien, solange sie frisch sind (`kurs_max_alter_min`,
Standard 15 Minuten), sonst Yahoo Finance (inoffiziell, kann verzögert sein).
`"quelle"` in `trader/config.json`: `auto` (Standard), `scalable` (nie Yahoo) oder
`yahoo`. `--offline` liest beliebige Dateien im selben Format.

### News-Quellen

`scalable-news` fragt je Titel mehrere freie Quellen ab, ohne Bezahl-API. Fällt eine
aus, laufen die anderen weiter. Gleiche Titel erscheinen einmal, die verbindlichere
Quelle bleibt stehen.

| Quelle | Für | Was |
| --- | --- | --- |
| Scalable `get_security_news` | alle | Claude speichert die Meldungen unter `trader/news/SYMBOL.json`, `--dateien trader/news` mischt sie dazu |
| SEC EDGAR | US-Titel | Pflichtmeldungen: 8-K mit Item-Nummern (2.02 Zahlen, 5.02 Vorstand ...), 6-K, 10-Q/10-K, Form 4, 13D/13G, Emissionen |
| Ad-hoc-Feed von finanznachrichten.de | DE/EU-Emittenten | EQS-, PTA-, IRW-Ad-hoc-Mitteilungen (Art. 17 MAR), Abgleich über den Firmennamen |
| Google News | alle | alle Medien, nicht nur Finanzseiten; deutsch für `.DE`-Titel, englisch sonst (`--sprache beide`) |
| Yahoo-Finance-RSS | alle | Finanzschlagzeilen je Symbol |
| Alpha Vantage | US-Titel | nächste Quartalszahlen (`--tage 14`), vor Eröffnung oder nach Schluss |

`--markt` zeigt die allgemeine Lage: Google News Wirtschaft (DE) und Business (US),
tagesschau Wirtschaft, MarketWatch-Eilmeldungen, alle Ad-hoc-Meldungen, EZB und Fed,
markiert nach Notenbank, Makro und Zöllen/Geopolitik. `--quellen sec,termine` wählt aus.

Firmennamen für die Suche stehen in `scalable-news/namen.txt`; eigene Titel kommen
nach `trader/namen.txt` (`ASML.AS | ASML` oder `ASML | ASML Holding | 937966` mit
SEC-CIK). Optional: `SEC_KONTAKT="Name mail@beispiel.de"` (die SEC verlangt für ihre
Tickerliste einen Kontakt, nötig nur für US-Titel ohne CIK in `namen.txt`) und
`ALPHAVANTAGE_API_KEY` (kostenlos; ohne ihn gilt der Demo-Zugang). Für deutsche
Titel gibt es keinen freien Termin-Kalender: Finanzkalender auf der IR-Seite.

## Tests

```bash
cd tests && python3 -m unittest -v
```

Die Tests laufen offline auf synthetischen, reproduzierbaren Kerzen (`tests/_load.py`)
und prüfen Uhr und Zeitumstellung, Feiertage, Gebühren, Steuerformeln, die
Ja-Prüfung, den ganzen Ablauf vom Scan bis zum Steuer-Journal, den Prüftakt für offene
Positionen und die Papier-Routine.
`tests/test_news.py` prüft den News-Monitor mit allen Quellen gegen synthetische Feeds
in `tests/fixtures/news_quellen` (Google News, SEC, Ad-hoc, Yahoo, Termine, Markt).
`tests/test_sicherheit.py` prüft das Order-Tor: gesperrte Uhr, Verfall des Ja, Wechsel
von Papier zu live, Fingerabdruck, Absagen, die mit „ja“ beginnen, Tageslimits bei
später Ausführung, den Hook und den Turbo-Pfad. Nur die Tests dürfen die Uhr im Tor
pinnen (`SCALABLE_TRADER_TEST=1`).

## Dateien

```
_gemeinsam/            boerse.py: Uhr, Kalender, Handelsplätze, Gebühren, Steuersatz, Kursdaten
scalable-scanner/      SKILL.md, scan.py, universum.txt
scalable-news/         SKILL.md, news.py, namen.txt (Suchnamen, SEC-CIK)
scalable-entry/        SKILL.md, entry.py
scalable-exit/         SKILL.md, exit.py
scalable-zeitmaschine/ SKILL.md, zeitmaschine.py
scalable-budget/       SKILL.md, size.py, config.example.json
scalable-risiko/       SKILL.md, check.py
scalable-order/        SKILL.md, ticket.py, order_tor.py (Hook vor submit_*)
hooks/                 hooks.json: bindet order_tor.py in Claude Code ein (Plugin)
.claude/settings.json  derselbe Hook für Sitzungen direkt in diesem Repo
CLAUDE.md              Regeln für Claude-Sitzungen, die mit diesem Repo live handeln
scalable-alarme/       SKILL.md, alarme.py
scalable-steuer/       SKILL.md, steuer.py
scalable-turbo/        SKILL.md, turbo.py
scalable-journal/      SKILL.md, journal.py
scalable-routine/      SKILL.md, routine.py, geplant.sh
tests/                 unittest, synthetische Daten
```

## Kleingedrucktes

**Keine Anlage- und keine Steuerberatung.** Die Software kennt deine Lage nicht und
sieht nicht in die Zukunft. Die meisten Daytrader verlieren Geld. Entscheide selbst
und frag im Zweifel eine zugelassene Fachperson.

**Die Zeitmaschine ist eine Simulation, keine Prognose.** Sie kennt nur die letzten
60 Tage dieses Titels, keine Ad-hoc-Meldung und keine Handelsaussetzung.

**Ein Stop ist ein Plan, keine Garantie.** Über Kurslücken füllt er schlechter.

**Konditionen ändern sich.** Gebühren, Handelszeiten und Feiertage sind Stand
Dezember 2026 und für 2026 und 2027 hinterlegt. Vor dem Livebetrieb in der
Scalable-App prüfen.

**Keine Verbindung zu Scalable Capital.** Dieses Projekt ist unabhängig und nicht von
Scalable Capital erstellt, geprüft oder unterstützt. Es nutzt nur die MCP-Schnittstelle,
die Scalable seinen Kunden anbietet.

## Danke

Idee, Ablauf und viele Regeln stammen aus
[day-trader-skill](https://github.com/jakeschincariol/day-trader-skill) von
[Jake Schincariol](https://opusjake.ai) (MIT). Dieses Paket ist eine eigenständige
Neuentwicklung für Deutschland und Scalable Capital.

MIT-Lizenz, siehe [LICENSE](LICENSE).
