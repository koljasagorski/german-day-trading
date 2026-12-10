#!/usr/bin/env python3
"""Zeitmaschine: spielt den Rest der Sitzung 10.000-mal durch, bevor du Geld riskierst.

    python3 zeitmaschine.py run                          # trader/plan.json, 60 Tage 5-Minuten-Kerzen
    python3 zeitmaschine.py run --replays 20000 --seed 7 --write
    python3 zeitmaschine.py run --offline tests/fixtures/charts --now "2026-12-07 09:40"

1. Simulation: Jede kuenftige 5-Minuten-Kerze bis zur Glattstellzeit wird aus
   den Kerzen derselben Tageszeit (+/- --fenster Slots) der vorherigen
   Sitzungen dieses Titels gezogen (Verhaeltnisse Open/Hoch/Tief/Schluss zum
   vorigen Schluss). Beruehrt eine Kerze Stop und Ziel zugleich, zaehlt
   vorsichtig der Stop. Ergebnis: Ziel zuerst, Stop zuerst, offen bei
   Glattstellung (mit Verteilung des Ergebnisses in R).
2. Historie: Dieselbe Regel (ORB, gleicher Stop-Typ, gleiches R-Ziel) auf
   jeder vergangenen Sitzung: wie oft ausgeloest, Ziel, Stop, keins.

Netto: Die Gebuehren des Round-Trips (bei Scalable 2 x 0-1,99 EUR) werden in R
umgerechnet und abgezogen. Die Stueckzahl dafuer wird wie in scalable-budget aus
max_verlust_pro_trade_eur geschaetzt. Das Urteil richtet sich nach dem Netto-Wert.
Abgeltungsteuer rechnet erst scalable-steuer.
Eine Simulation ist keine Prognose: Nachrichten, Ad-hoc-Meldungen und
Handelsaussetzungen kommen in 60 Tagen Historie oft nicht vor.
"""

import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_gemeinsam"))
import boerse as B  # noqa: E402

STEP = B.TD(minutes=5)


def slot_of(ts, open_utc):
    return int((ts - open_utc).total_seconds() // 300)


def build_pool(sessions):
    """{slot: [(o, h, l, c) relativ zum vorigen Schluss]}"""
    pool = {}
    for day, bars in sessions:
        s = bars[0][0]
        prev = None
        for b in bars:
            if prev:
                k = slot_of(b[0], s)
                pool.setdefault(k, []).append((b[1] / prev, b[2] / prev, b[3] / prev, b[4] / prev))
            prev = b[4]
    return pool


def walk(path_bars, stop, target):
    """path_bars: [(o,h,l,c)] in Preisen. -> ("stop"|"ziel"|"offen", exit_price).
    Short (Stop ueber dem Ziel): spiegelbildlich, Stop zaehlt bei Beruehrung beider zuerst."""
    if stop > target:
        for o, h, l, c in path_bars:
            if o >= stop:
                return "stop", o
            if o <= target:
                return "ziel", o
            if h >= stop:
                return "stop", stop
            if l <= target:
                return "ziel", target
        return "offen", path_bars[-1][3] if path_bars else None
    for o, h, l, c in path_bars:
        if o <= stop:
            return "stop", o
        if o >= target:
            return "ziel", o
        if l <= stop:
            return "stop", stop
        if h >= target:
            return "ziel", target
    return "offen", path_bars[-1][3] if path_bars else None


def simulate(pool, start_price, first_slot, last_slot, stop, target, entry, replays=10000, seed=19, window=2):
    rng = random.Random(seed)
    counts = {"ziel": 0, "stop": 0, "offen": 0}
    rs = []
    risk = entry - stop  # short: negativ, damit (px - entry) / risk das Vorzeichen richtig dreht
    cache = {}
    for _ in range(replays):
        price = start_price
        path = []
        for k in range(first_slot, last_slot + 1):
            choices = cache.get(k)
            if choices is None:
                choices = cache[k] = [x for kk in range(k - window, k + window + 1) for x in pool.get(kk, [])]
            if not choices:
                continue
            o, h, l, c = rng.choice(choices)
            path.append((price * o, price * h, price * l, price * c))
            price = price * c
        res, px = walk(path, stop, target)
        counts[res] += 1
        if px is not None:
            rs.append((px - entry) / risk)
    rs.sort()
    n = float(replays)

    def q(p):
        return round(rs[min(len(rs) - 1, int(p * len(rs)))], 2) if rs else None
    return {"replays": replays, "seed": seed,
            "ziel_zuerst": round(counts["ziel"] / n, 4), "stop_zuerst": round(counts["stop"] / n, 4),
            "offen_bei_glatt": round(counts["offen"] / n, 4),
            "r_mittel": round(sum(rs) / len(rs), 3) if rs else None,
            "r_p10": q(0.10), "r_median": q(0.5), "r_p90": q(0.90)}


def rule_stop(plan, oh, ol, entry):
    sr = str(plan.get("stop_regel", "")).lower()
    short = plan.get("richtung") == "short"
    if sr in ("or-mitte", "or-mid"):
        return (oh + ol) / 2.0
    if sr in ("or-tief", "or-low"):
        return ol
    if sr in ("or-hoch", "or-high"):
        return oh
    return entry * (1 + (1 if short else -1) * plan["risiko_je_stueck"] / plan["einstieg"])


def history(sessions, plan, flat_hhmm, or_minutes=15):
    sym = plan["symbol"]
    out = {"sitzungen": len(sessions), "ausgeloest": 0, "ziel": 0, "stop": 0, "keins": 0, "r_summe": 0.0}
    mult = float(plan["chance_risiko"])
    short = plan.get("richtung") == "short"
    for day, bars in sessions:
        s = bars[0][0]
        flat = B.zeit_utc(sym, day, flat_hhmm)
        status, info = B.orb_trigger(bars, s, bars[-1][0] + STEP, or_minutes, side="sell" if short else "buy")
        if status != "ausgeloest":
            continue
        entry = info["price"]
        stop = rule_stop(plan, info["high"], info["low"], entry)
        if (stop <= entry) if short else (stop >= entry):
            continue
        target = entry + mult * (entry - stop)
        rest = [(b[1], b[2], b[3], b[4]) for b in bars if info["close_utc"] <= b[0] and b[0] + STEP <= flat]
        out["ausgeloest"] += 1
        res, px = walk(rest, stop, target)
        out[{"ziel": "ziel", "stop": "stop", "offen": "keins"}[res]] += 1
        if px is not None:
            out["r_summe"] += (px - entry) / (entry - stop)
    out["r_summe"] = round(out["r_summe"], 2)
    return out


def gebuehren_in_r(plan, cfg):
    """Round-Trip-Gebuehren als Anteil von 1R, mit der Stueckzahl, die scalable-budget
    aus max_verlust_pro_trade_eur waehlen wuerde. None, wenn nicht rechenbar."""
    import math
    sym = plan["symbol"]
    try:
        entry = B.to_eur(float(plan["einstieg"]), sym, cfg)
        risk = abs(entry - B.to_eur(float(plan["stop"]), sym, cfg))
        venue = B.venue_for(sym, cfg)
        max_loss = float(cfg["max_verlust_pro_trade_eur"])
        budget = float(cfg["budget_eur"])
        cap = min(budget * (1 - cfg["cash_puffer_pct"] / 100.0), budget * cfg["max_position_pct"] / 100.0,
                  float(cfg["max_order_eur"]))
        qty = 1
        for _ in range(3):
            fees = B.roundtrip_gebuehr(venue, qty * entry, cfg)
            qty = int(math.floor(min((max_loss - fees) / risk, cap / entry) + 1e-9))
            if qty <= 0:
                return None
        fees = B.roundtrip_gebuehr(venue, qty * entry, cfg)
    except (B.BoersenFehler, KeyError, ValueError, ZeroDivisionError):
        return None
    if risk <= 0:
        return None
    return round(fees / (qty * risk), 3)


def verdict(mc):
    r = mc.get("r_mittel_netto")
    netto = r is not None
    if r is None:
        r = mc["r_mittel"]
    edge = mc["ziel_zuerst"] - mc["stop_zuerst"]
    if r is not None and r > 0.15 and edge > 0.1:
        return "eher guenstig (%s, vor Steuern)" % ("nach Gebuehren" if netto else "vor Gebuehren")
    if r is not None and r < -0.15:
        return "eher unguenstig"
    return "nahe am Muenzwurf"


def run(plan, bars, now, cfg, replays=10000, seed=19, window=2, or_minutes=15):
    sym = plan["symbol"]
    ref = B.referenz(sym)
    by = B.by_session(bars, ref)
    day = B.session_day(now, ref)
    past = sorted((d, b) for d, b in by.items() if d < day and len(b) >= 30)
    if len(past) < 10:
        raise B.BoersenFehler("Zu wenig vergangene Sitzungen (%d, mindestens 10)" % len(past))
    s = B.session(day, ref)
    if not s:
        raise B.BoersenFehler("Heute keine Sitzung fuer %s" % sym)
    flat = B.zeit_utc(sym, day, plan["glatt_bis"])
    flat = min(flat, s[1])
    today = B.complete_bars(by.get(day, []), now)
    entry, stop, target = plan["einstieg"], plan["stop"], plan["ziel"]
    start_price = today[-1][4] if today else entry
    first_slot = slot_of(today[-1][0], s[0]) + 1 if today else slot_of(max(now, s[0]), s[0])
    last_slot = slot_of(flat - STEP, s[0])
    pool = build_pool(past)
    mc = simulate(pool, start_price, first_slot, last_slot, stop, target, entry, replays, seed, window)
    hist = history(past, plan, plan["glatt_bis"], or_minutes)
    fee_r = gebuehren_in_r(plan, cfg)
    mc["gebuehren_r"] = fee_r
    mc["r_mittel_netto"] = round(mc["r_mittel"] - fee_r, 3) if (fee_r is not None and mc["r_mittel"] is not None) else None
    hist["r_summe_netto"] = round(hist["r_summe"] - hist["ausgeloest"] * fee_r, 2) if fee_r is not None else None
    return {"erstellt_von": "scalable-zeitmaschine", "symbol": sym, "stand": B.fmt_berlin(now, True),
            "startkurs": round(start_price, 4), "glatt_bis": B.fmt_berlin(flat), "simulation": mc,
            "historie": hist, "urteil": verdict(mc), "vergangene_sitzungen": len(past),
            "hinweis": "Simulation, keine Prognose. " + B.HINWEIS}


def say(doc):
    mc, h = doc["simulation"], doc["historie"]
    lines = ["%s ab %s (Stand %s), %d Durchlaeufe aus %d Sitzungen, Seed %d:" % (
        doc["symbol"], B.zahl(doc["startkurs"]), doc["stand"], mc["replays"], doc["vergangene_sitzungen"], mc["seed"]),
        "  Ziel zuerst %s, Stop zuerst %s, offen bei Glattstellung %s Uhr %s" % (
            B.pct(mc["ziel_zuerst"]), B.pct(mc["stop_zuerst"]), doc["glatt_bis"], B.pct(mc["offen_bei_glatt"])),
        "  Ergebnis in R: Mittel %s, 10 %% %s, Median %s, 90 %% %s" % (
            B.zahl(mc["r_mittel"]), B.zahl(mc["r_p10"]), B.zahl(mc["r_median"]), B.zahl(mc["r_p90"])),
        "  Historie: Regel %d-mal ausgeloest in %d Sitzungen, Ziel %d, Stop %d, keins %d (Summe %s R)" % (
            h["ausgeloest"], h["sitzungen"], h["ziel"], h["stop"], h["keins"], B.zahl(h["r_summe"])),
        "  Netto nach Gebuehren: %s" % (
            "Gebuehren %s R je Trade, Mittel %s R, Historie %s R" % (
                B.zahl(mc["gebuehren_r"]), B.zahl(mc["r_mittel_netto"]), B.zahl(h.get("r_summe_netto")))
            if mc.get("gebuehren_r") is not None else "nicht rechenbar (eurusd fehlt oder kein ganzes Stueck)"),
        "  Urteil: %s." % doc["urteil"],
        "  Vor Steuern. Simulation, keine Prognose."]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Zeitmaschine")
    p.add_argument("cmd", choices=["run"])
    p.add_argument("--replays", type=int, default=10000)
    p.add_argument("--seed", type=int, default=19)
    p.add_argument("--fenster", type=int, default=2)
    p.add_argument("--or-minuten", type=int, default=15)
    p.add_argument("--offline")
    p.add_argument("--now")
    p.add_argument("--trader-dir", default="trader")
    p.add_argument("--write", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        cfg = B.load_config(os.path.join(a.trader_dir, "config.json"))
        plan = B.read_json(os.path.join(a.trader_dir, "plan.json"), required=True)
        now = B.parse_now(a.now)
        bars = B.kerzen(plan["symbol"], cfg, a.offline, a.trader_dir, "60d", "5m")
        doc = run(plan, bars, now, cfg, a.replays, a.seed, a.fenster, a.or_minuten)
    except B.BoersenFehler as e:
        print("Fehler: %s" % e, file=sys.stderr)
        return 1
    if a.write:
        B.write_json(os.path.join(a.trader_dir, "zeitmaschine.json"), doc)
    print(json.dumps(doc, indent=2, ensure_ascii=False) if a.json else say(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
