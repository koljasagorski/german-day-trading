---
name: scalable-steuer
description: >-
  Steuer-Rechner fuer Daytrading in Deutschland. Schaetzt aus dem Trade-Journal,
  was nach Abgeltungsteuer (25 %), Solidaritaetszuschlag (5,5 %) und
  ggf. Kirchensteuer bleibt: Aktienverlusttopf (Aktienverluste nur gegen
  Aktiengewinne), allgemeiner Verlusttopf, 30 % Teilfreistellung bei Aktien-ETFs,
  Sparerpauschbetrag per Freistellungsauftrag, Vortraege aus dem Vorjahr. Rechnet
  auch, was von einem einzelnen Trade netto bleibt. Verwenden bei "Steuern",
  "was bleibt netto", "Abgeltungsteuer", "Verlusttopf", "Freistellungsauftrag",
  "Sparerpauschbetrag", "Jahresbilanz", nach geschlossenen Trades.
argument-hint: "[jahr|trade --ergebnis 120]"
---

# scalable-steuer

Ein Gewinn von 100 EUR sind netto 73,63 EUR, sobald der Freibetrag verbraucht ist.
Ein Verlust ist im Aktienverlusttopf gefangen, bis ein Aktiengewinn kommt. Wer das
weiss, plant anders. Schaetzung zur Orientierung, **keine Steuerberatung**.

`${CLAUDE_SKILL_DIR}` ist der Ordner dieser SKILL.md.

```bash
python3 "${CLAUDE_SKILL_DIR}/steuer.py"                          # laufendes Jahr aus trader/journal.json
python3 "${CLAUDE_SKILL_DIR}/steuer.py" --jahr 2026 --json
python3 "${CLAUDE_SKILL_DIR}/steuer.py" trade --ergebnis 120     # was bleibt von +120 EUR?
python3 "${CLAUDE_SKILL_DIR}/steuer.py" trade --ergebnis -80     # und was macht ein Verlust?
```

## Regeln (Privatvermoegen, Stand 2026)

- **Satz**: 25 % Abgeltungsteuer + 5,5 % Soli darauf = **26,375 %**. Mit
  Kirchensteuer (8 % in Bayern und Baden-Wuerttemberg, sonst 9 %) nach
  Paragraf 32d EStG: Einkommensteuer = Ertrag / (4 + k), insgesamt rund 27,8 % bzw. 27,99 %.
- **Haltedauer egal**: Daytrading-Gewinne sind Kapitalertraege wie jeder andere.
  Eine Spekulationsfrist gibt es fuer Aktien nicht, Wash-Sale-Regeln wie in den USA auch nicht.
- **Aktienverlusttopf**: Verluste aus Aktienverkaeufen verrechnen sich nur mit
  Gewinnen aus Aktienverkaeufen. Verluste aus ETFs, Anleihen oder Derivaten
  (allgemeiner Topf) verrechnen sich mit allen Kapitalertraegen.
- **Aktien-ETFs**: 30 % Teilfreistellung.
- **Turbos und andere Derivate** (`art: derivat`): allgemeiner Verlusttopf. Die
  Grenze von 20.000 EUR fuer Verluste aus Termingeschaeften (Paragraf 20 Abs. 6
  EStG alt) hat das Jahressteuergesetz 2024 rueckwirkend fuer alle offenen Faelle
  gestrichen. Derivate-Verluste verrechnen sich darum voll mit allen
  Kapitalertraegen, auch mit Aktiengewinnen. Aktienverluste bleiben im Aktientopf.
- **Sparerpauschbetrag**: 1.000 EUR pro Person (2.000 EUR bei Zusammenveranlagung),
  wirksam per Freistellungsauftrag bei Scalable (`freistellungsauftrag_eur`).
- **Scalable fuehrt die Steuer selbst ab**: Der Broker ist ein deutsches Institut
  (Abgeltung an der Quelle, Verlusttoepfe, Jahressteuerbescheinigung). Die
  Anlage KAP braucht es nur fuer Guenstigerpruefung, Verlustverrechnung ueber
  mehrere Banken (Verlustbescheinigung bis 15. Dezember beantragen) oder
  Kirchensteuer-Sonderfaelle.

## Eingaben

`trader/journal.json` (von scalable-order bei jedem Verkauf geschrieben):
`{"trades": [{"datum": "2026-12-07", "symbol": "SAP.DE", "art": "aktie", "stueck": 36,
"kauf_eur": 100.85, "verkauf_eur": 102.9, "gebuehren_eur": 3.98, "ergebnis_eur": 69.82}]}`.
`art` ist `aktie`, `etf` (Aktien-ETF), `derivat` (Turbos) oder `sonstige`. Gebuehren sind im Ergebnis
schon abgezogen (sie mindern den Veraeusserungsgewinn).

Aus `trader/config.json`: `kirchensteuer`, `sparerpauschbetrag_eur`,
`freistellungsauftrag_eur`, optional `verlusttopf_aktien_vortrag_eur` und
`verlusttopf_allgemein_vortrag_eur` (Vortraege aus dem Vorjahr, positive Zahlen).

## Hinweise fuer Claude

- Immer "Schaetzung, keine Steuerberatung" dazusagen; bei Unklarheit an
  Steuerberater oder Lohnsteuerhilfeverein verweisen.
- Den Verlusttopf aktiv erwaehnen, wenn das Jahr im Minus ist: Weitere Aktienverluste
  sind dann steuerlich zunaechst wirkungslos.
- Die Steuerschaetzung aus der Scalable-App (`get_portfolio_performance`,
  Jahressteuerbescheinigung) hat Vorrang vor dieser Rechnung.
