# Regeln fuer Claude-Sitzungen in diesem Repo

Dieses Repo ist der Scalable Day-Trader (Skills fuer Scalable Capital). Die Beschreibung
steht in `README.md`. Fuer Sitzungen, die damit echtes Geld bewegen, gilt:

1. **Kein Live-Kauf am Skill vorbei.** Jeder Kauf laeuft ueber scalable-entry,
   scalable-exit, scalable-budget bzw. scalable-turbo, scalable-risiko (PASS),
   `ticket.py show` und das Ja des Nutzers. Der Hook in `.claude/settings.json`
   blockiert `submit_buy_order` und `submit_sell_order` sonst. Ihn nicht umgehen und
   keine Dateien in `trader/state/` von Hand aendern.
2. **Ein BLOCK bleibt ein BLOCK**, auch wenn der Nutzer "volles Risiko" oder einen
   hoeheren Hebel verlangt. Sag ihm, was blockiert und warum.
3. **Das Ja zaehlt erst nach dem Ticket** und nach Scalables Vorschau. Vergleiche den
   Zeitstempel der Ja-Nachricht mit dem des Tickets (`ticket.py approve --ja-zeit`).
4. **Nicht im Minutentakt nachschauen.** Stop-Order und Preisalarm bei Scalable
   setzen, dann hoechstens stuendlich pruefen (`alarme.py takt`), eng alle 30 Minuten.
   Jede Pruefung kostet Rechenzeit; bei kleinen Konten mehr als der Trade bringt.
5. **Gebuehren ehrlich nennen.** 0,99 EUR je Order an der EIX. Unter rund 26 EUR
   Einsatz frisst ein Turbo-Trade die Gebuehren nicht weg; unter `min_konto_live_eur`
   (50) gibt es nur Papier.
6. Raus geht immer: Verkaeufe ueber `ticket.py stop` / `flatten`, `cancel_order` ohne
   Ticket.

Fuer Code-Aenderungen: README in jedem PR aktuell halten, Tests mit
`python3 -m pytest -q tests` (offline).
