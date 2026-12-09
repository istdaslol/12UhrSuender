#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""12-Uhr-Sünder – minimaler Monitor für das Kraftstoffpreisanpassungsgesetz (KPAnG).

Seit 1. April 2026 dürfen Tankstellen ihre Preise nur einmal pro Kalendertag um
12:00 Uhr erhöhen; Senkungen sind jederzeit erlaubt. Dieses Skript pollt die
Tankerkönig-API für eine Region, vergleicht jeden Preis mit dem zuletzt
gesehenen und protokolliert Erhöhungen außerhalb des 12-Uhr-Fensters.

Nur Python-Standardbibliothek. Befehle:
    python3 zwoelf.py discover   # Stationen der Region einmalig ermitteln
    python3 zwoelf.py poll       # Preise abrufen, prüfen, HTML erzeugen (per Cron alle 5 Min.)
    python3 zwoelf.py render     # nur HTML neu erzeugen
    python3 zwoelf.py demo       # simulierte Daten ohne API-Key
"""
import argparse
import configparser
import csv
import html
import json
import os
import random
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
API = "https://creativecommons.tankerkoenig.de/json/"
FUELS = ("e5", "e10", "diesel")
FUEL_LABEL = {"e5": "Super E5", "e10": "Super E10", "diesel": "Diesel"}

STATION_FIELDS = ["id", "name", "brand", "street", "place"]
STATE_FIELDS = ["id", "fuel", "price", "status", "seen_at"]
VIOL_FIELDS = ["detected_at", "day", "id", "fuel", "old_price", "new_price",
               "delta_ct", "last_seen_at", "note"]


# --------------------------------------------------------------------------- Regel

def window_start(now):
    """Beginn des aktuellen 'Preistags': die letzte 12:00 Uhr vor/gleich now."""
    noon = datetime.combine(now.date(), time(12, 0), tzinfo=TZ)
    return noon if now >= noon else noon - timedelta(days=1)


def check(state, prices, now, grace_minutes=10):
    """Vergleicht neue Preise mit dem letzten Stand und aktualisiert state in-place.

    state:  {(id, fuel): {"price": "1.799", "status": "open", "seen_at": iso}}
    prices: {id: {"status": "open", "e5": 1.799, "e10": 1.739, "diesel": 1.689}}

    Ein Verstoß liegt vor, wenn der Preis höher ist als der zuletzt gesehene UND
    dieser letzte Wert erst nach Ende des 12-Uhr-Fensters (12:00 + Toleranz)
    beobachtet wurde. Dadurch werden legale 12-Uhr-Erhöhungen auch nach einer
    Polling-Lücke (z. B. Rechner war aus) nicht fälschlich markiert.
    """
    start = window_start(now)
    baseline_from = start + timedelta(minutes=grace_minutes)
    stamp = now.isoformat(timespec="seconds")
    violations = []

    for sid, p in prices.items():
        status = p.get("status") or "unknown"
        for fuel in FUELS:
            key = (sid, fuel)
            old = state.get(key)
            price = p.get(fuel)
            if status != "open" or not isinstance(price, (int, float)) or price <= 0:
                if old:
                    old["status"] = status  # Schließung merken, letzten Preis behalten
                continue
            price = round(float(price), 3)
            if old and now >= baseline_from:
                old_price = float(old["price"])
                old_seen = datetime.fromisoformat(old["seen_at"])
                if price > old_price + 1e-9 and old_seen >= baseline_from:
                    violations.append({
                        "detected_at": stamp,
                        "day": start.date().isoformat(),
                        "id": sid,
                        "fuel": fuel,
                        "old_price": f"{old_price:.3f}",
                        "new_price": f"{price:.3f}",
                        "delta_ct": f"{(price - old_price) * 100:.1f}",
                        "last_seen_at": old["seen_at"],
                        "note": "nach_schliessung" if old["status"] != "open" else "",
                    })
            state[key] = {"id": sid, "fuel": fuel, "price": f"{price:.3f}",
                          "status": "open", "seen_at": stamp}
    return violations


# --------------------------------------------------------------------------- CSV

def read_csv(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)  # atomar, falls Cron mittendrin abbricht


def append_csv(path, fields, rows):
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def load_state(path):
    return {(r["id"], r["fuel"]): r for r in read_csv(path)}


# --------------------------------------------------------------------------- API

def api_get(endpoint, **params):
    url = API + endpoint + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "12-uhr-suender/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if not data.get("ok"):
        raise RuntimeError(f"Tankerkönig: {data.get('message', 'unbekannter Fehler')}")
    return data


def station_row(s):
    street = " ".join(x for x in (s.get("street"), s.get("houseNumber")) if x)
    return {"id": s["id"], "name": s.get("name", "").strip(),
            "brand": (s.get("brand") or "").strip() or "–",
            "street": street.strip(), "place": (s.get("place") or "").strip()}


def fetch_prices(apikey, ids):
    """prices.php erlaubt max. 10 IDs pro Anfrage."""
    out = {}
    for i in range(0, len(ids), 10):
        data = api_get("prices.php", ids=",".join(ids[i:i + 10]), apikey=apikey)
        out.update(data["prices"])
    return out


# --------------------------------------------------------------------------- HTML

def euro(p):
    return f"{float(p):.3f}".replace(".", ",") + " €"


def num(x):
    return f"{float(x):.1f}".replace(".", ",")


def de_dt(iso):
    return datetime.fromisoformat(iso).strftime("%d.%m.%Y %H:%M")


def render(paths, now=None):
    now = now or datetime.now(TZ)
    stations = {s["id"]: s for s in read_csv(paths["stations"])}
    viols = read_csv(paths["violations"])
    today = window_start(now).date().isoformat()

    def st(sid):
        return stations.get(sid, {"name": sid, "brand": "–", "street": "", "place": ""})

    def esc(x):
        return html.escape(str(x))

    # Aktuelle Sünder: alle Verstöße seit der letzten 12:00 Uhr
    cur = sorted((v for v in viols if v["day"] == today),
                 key=lambda v: v["detected_at"], reverse=True)
    cur_rows = "".join(
        f"<tr><td>{esc(v['detected_at'][11:16])}</td>"
        f"<td>{esc(st(v['id'])['name'])}<small>{esc(st(v['id'])['street'])}, {esc(st(v['id'])['place'])}</small></td>"
        f"<td>{esc(st(v['id'])['brand'])}</td><td>{FUEL_LABEL[v['fuel']]}</td>"
        f"<td class=n>{euro(v['old_price'])}</td><td class=n>{euro(v['new_price'])}</td>"
        f"<td class=n>+{num(v['delta_ct'])} ct</td>"
        f"<td>{'nach Öffnung' if v['note'] == 'nach_schliessung' else ''}</td></tr>"
        for v in cur) or "<tr><td colspan=8 class=empty>Seit 12:00 Uhr keine Auffälligkeiten.</td></tr>"

    # Leaderboard pro Station
    by_station = defaultdict(lambda: {"n": 0, "ct": 0.0, "days": set(), "last": ""})
    by_brand = defaultdict(lambda: {"n": 0, "stations": set()})
    for v in viols:
        b = by_station[v["id"]]
        b["n"] += 1
        b["ct"] += float(v["delta_ct"])
        b["days"].add(v["day"])
        b["last"] = max(b["last"], v["detected_at"])
        br = by_brand[st(v["id"])["brand"]]
        br["n"] += 1
        br["stations"].add(v["id"])
    lb = sorted(by_station.items(), key=lambda kv: (-kv[1]["n"], -kv[1]["ct"]))
    lb_rows = "".join(
        f"<tr><td class=n>{i}</td><td>{esc(st(sid)['name'])}<small>{esc(st(sid)['street'])}, {esc(st(sid)['place'])}</small></td>"
        f"<td>{esc(st(sid)['brand'])}</td><td class=n>{d['n']}</td><td class=n>{len(d['days'])}</td>"
        f"<td class=n>{num(d['ct'])} ct</td><td>{de_dt(d['last'])}</td></tr>"
        for i, (sid, d) in enumerate(lb, 1)) or "<tr><td colspan=7 class=empty>Noch keine Daten.</td></tr>"
    brand_rows = "".join(
        f"<tr><td>{esc(b)}</td><td class=n>{d['n']}</td><td class=n>{len(d['stations'])}</td></tr>"
        for b, d in sorted(by_brand.items(), key=lambda kv: -kv[1]["n"])) \
        or "<tr><td colspan=3 class=empty>Noch keine Daten.</td></tr>"

    first = min((v["detected_at"] for v in viols), default=None)
    since = f" seit {de_dt(first)[:10]}" if first else ""
    page = f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="300">
<title>12-Uhr-Sünder</title>
<style>
body{{font:15px/1.45 system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#111}}
h1{{margin:0 0 .2rem}} h2{{margin:2rem 0 .5rem;font-size:1.1rem}}
p.meta{{color:#666;margin:0}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;padding:.4rem .5rem;border-bottom:1px solid #ddd;vertical-align:top}}
th{{font-size:.8rem;text-transform:uppercase;letter-spacing:.03em;color:#555}}
td.n,th.n{{text-align:right;white-space:nowrap}} td small{{display:block;color:#777}}
td.empty{{color:#777;text-align:center;padding:1rem}}
footer{{margin-top:2.5rem;font-size:.8rem;color:#777}}
@media (prefers-color-scheme:dark){{body{{background:#111;color:#eee}}th,td{{border-color:#333}}}}
</style></head><body>
<h1>12-Uhr-Sünder</h1>
<p class="meta">Preiserhöhungen außerhalb des 12-Uhr-Fensters · Stand {now:%d.%m.%Y %H:%M} · {len(stations)} Stationen überwacht</p>

<h2>Aktuell (seit 12:00 Uhr)</h2>
<table><tr><th>Erkannt</th><th>Tankstelle</th><th>Marke</th><th>Sorte</th>
<th class=n>vorher</th><th class=n>nachher</th><th class=n>Δ</th><th></th></tr>{cur_rows}</table>

<h2>Leaderboard{since}</h2>
<table><tr><th class=n>#</th><th>Tankstelle</th><th>Marke</th><th class=n>Erhöhungen</th>
<th class=n>Tage</th><th class=n>Σ Δ</th><th>Zuletzt</th></tr>{lb_rows}</table>

<h2>Nach Marke</h2>
<table><tr><th>Marke</th><th class=n>Erhöhungen</th><th class=n>Stationen</th></tr>{brand_rows}</table>

<footer>Automatische Auswertung ohne rechtliche Bewertung: Ein Eintrag bedeutet, dass ein höherer Preis
beobachtet wurde als beim vorherigen Abruf, außerhalb von 12:00 Uhr + Toleranz. Messfehler und
Datenfehler der Quelle sind möglich. Daten: MTS-K via
<a href="https://www.tankerkoenig.de">Tankerkönig</a>, CC BY 4.0. Erzeugt mit 12-uhr-suender.</footer>
</body></html>"""
    paths["out"].mkdir(parents=True, exist_ok=True)
    tmp = paths["out"] / "index.tmp"
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, paths["out"] / "index.html")


# --------------------------------------------------------------------------- Befehle

def make_paths(data_dir, out_dir):
    d = Path(data_dir)
    d.mkdir(parents=True, exist_ok=True)
    return {"stations": d / "stations.csv", "state": d / "state.csv",
            "violations": d / "violations.csv", "out": Path(out_dir)}


def run_poll(cfg, paths, now=None):
    now = now or datetime.now(TZ)
    stations = read_csv(paths["stations"])
    if not stations:
        sys.exit("Keine Stationen. Zuerst 'python3 zwoelf.py discover' ausführen.")
    prices = fetch_prices(cfg["apikey"], [s["id"] for s in stations])
    state = load_state(paths["state"])
    viols = check(state, prices, now, cfg["grace"])
    write_csv(paths["state"], STATE_FIELDS, state.values())
    if viols:
        append_csv(paths["violations"], VIOL_FIELDS, viols)
    render(paths, now)
    print(f"{now:%H:%M} {len(prices)} Stationen geprüft, {len(viols)} neue Auffälligkeiten")


def run_discover(cfg, paths):
    if cfg["ids"]:
        rows = [station_row(api_get("detail.php", id=i, apikey=cfg["apikey"])["station"])
                for i in cfg["ids"]]
    else:
        data = api_get("list.php", lat=cfg["lat"], lng=cfg["lng"], rad=cfg["radius"],
                       sort="dist", type="all", apikey=cfg["apikey"])
        rows = [station_row(s) for s in data["stations"]]
    write_csv(paths["stations"], STATION_FIELDS, rows)
    print(f"{len(rows)} Stationen in {paths['stations']} gespeichert "
          f"({(len(rows) + 9) // 10} API-Anfragen pro Poll).")


def run_demo(paths, days=3, seed=12):
    """Simuliert Preisverläufe: 12-Uhr-Sprung, danach Abschmelzen, einige Sünder."""
    rnd = random.Random(seed)
    brands = ["Blitztank", "Nordöl", "Tankfix", "Spritwerk", "Freie Tankstelle"]  # fiktiv
    stations = [{"id": f"demo-{i:02d}", "name": f"{rnd.choice(brands)} Station {i}",
                 "brand": "", "street": f"Musterstraße {i}", "place": "Demostadt"}
                for i in range(1, 21)]
    for s in stations:
        s["brand"] = s["name"].rsplit(" Station", 1)[0]
    sinners = {s["id"]: rnd.uniform(0.002, 0.02) for s in rnd.sample(stations, 6)}
    night_closed = {s["id"] for s in rnd.sample(stations, 4)}
    base = {s["id"]: {f: b + rnd.uniform(-0.03, 0.03) for f, b in
                      (("e5", 1.80), ("e10", 1.74), ("diesel", 1.69))} for s in stations}
    cur = {k: dict(v) for k, v in base.items()}

    for p in ("state", "violations"):
        paths[p].unlink(missing_ok=True)
    write_csv(paths["stations"], STATION_FIELDS, stations)
    state = {}
    now = datetime.now(TZ).replace(second=0, microsecond=0)
    t = now - timedelta(days=days)
    t -= timedelta(minutes=t.minute % 5)
    total = 0
    while t <= now:
        prices = {}
        for s in stations:
            sid = s["id"]
            c = cur[sid]
            if t.hour == 12 and t.minute == 0:          # legale Erhöhung
                for f in FUELS:
                    c[f] = base[sid][f] + rnd.uniform(0.04, 0.08)
            elif rnd.random() < 0.06:                    # Abschmelzen
                for f in FUELS:
                    c[f] -= rnd.choice((0.01, 0.02))
            last_tick = t + timedelta(minutes=5) > now
            if sid in sinners and (rnd.random() < sinners[sid]
                                   or (last_tick and sid == min(sinners))):  # illegale Erhöhung
                f = rnd.choice(FUELS)
                c[f] += rnd.choice((0.02, 0.03, 0.05))
            closed = sid in night_closed and (t.hour >= 22 or t.hour < 6)
            if sid in night_closed and t.hour == 6 and t.minute == 0 and rnd.random() < 0.3:
                c["e10"] += 0.02                         # Öffnung mit höherem Preis
            prices[sid] = {"status": "closed" if closed else "open",
                           **{f: round(c[f], 3) for f in FUELS}}
        viols = check(state, prices, t)
        if viols:
            append_csv(paths["violations"], VIOL_FIELDS, viols)
            total += len(viols)
        t += timedelta(minutes=5)
    write_csv(paths["state"], STATE_FIELDS, state.values())
    render(paths, now)
    print(f"Demo: {days} Tage simuliert, {total} Auffälligkeiten → {paths['out'] / 'index.html'}")


def load_config(path):
    cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
    if not cp.read(path, encoding="utf-8"):
        sys.exit(f"Konfiguration {path} nicht gefunden (Vorlage: config.example.ini).")
    ids = [i.strip() for i in cp.get("region", "ids", fallback="").split(",") if i.strip()]
    return {
        "apikey": os.environ.get("TANKERKOENIG_API_KEY") or cp.get("tankerkoenig", "apikey"),
        "lat": cp.getfloat("region", "lat", fallback=0.0),
        "lng": cp.getfloat("region", "lng", fallback=0.0),
        "radius": min(cp.getfloat("region", "radius", fallback=5.0), 25.0),
        "ids": ids,
        "grace": cp.getint("regel", "toleranz_minuten", fallback=10),
        "data": cp.get("pfade", "daten", fallback="data"),
        "out": cp.get("pfade", "ausgabe", fallback="out"),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["discover", "poll", "render", "demo"])
    ap.add_argument("-c", "--config", default="config.ini")
    args = ap.parse_args()

    if args.command == "demo":
        run_demo(make_paths("demo/data", "demo/out"))
        return
    cfg = load_config(args.config)
    paths = make_paths(cfg["data"], cfg["out"])
    if args.command == "discover":
        run_discover(cfg, paths)
    elif args.command == "poll":
        run_poll(cfg, paths)
    else:
        render(paths)


if __name__ == "__main__":
    main()
