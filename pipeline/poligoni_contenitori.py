#!/usr/bin/env python3
"""E.8 bis: per i siti ancora senza poligono, l'area OpenStreetMap piu' piccola che CONTIENE il centro (Overpass is_in),
fra quelle di cantiere, industria, commercio, militari, aeroporti e spazioporti. Stessa regola di poligoni.py: fra 1 ha
e l'area del riquadro. Aggiunge a pipeline/poligoni.json senza toccare i poligoni gia' scelti."""
import json
import math
import pathlib
import sys
import time
import urllib.parse
import urllib.request

from shapely.geometry import Point, Polygon, mapping

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from osserva import RADICE, carica_siti  # noqa: E402

TIPI = {"landuse": {"construction", "industrial", "commercial", "military", "retail", "brownfield", "railway"},
        "aeroway": {"aerodrome", "launch_complex", "spaceport"}, "man_made": {"works"}, "military": None, "industrial": None}


def overpass(q):
    for i in range(4):
        try:
            r = urllib.request.Request("https://overpass-api.de/api/interpreter", data=urllib.parse.urlencode({"data": q}).encode(),
                                       headers={"User-Agent": "osservatorio-cantieri/1.0"})
            return json.load(urllib.request.urlopen(r, timeout=180))["elements"]
        except Exception as e:
            print("   overpass ritento:", str(e)[:60], flush=True)
            time.sleep(15)
    return []


def adatto(tags):
    return any(k in tags and (v is None or tags[k] in v) for k, v in TIPI.items())


if __name__ == "__main__":
    f = RADICE / "pipeline" / "poligoni.json"
    pol = json.loads(f.read_text())
    for s in carica_siti():
        if s["id"] in pol or s["settore"] == "controllo":
            continue
        q = f'[out:json][timeout:120];is_in({s["lat"]},{s["lon"]})->.a;way(pivot.a);out tags geom;'
        el = overpass(q)
        time.sleep(2)
        max_ha = (2 * s["mezzo_lato_km"] * 1000) ** 2 / 10_000
        scelti = []
        for e in el:
            t, g = e.get("tags", {}), e.get("geometry") or []
            if not adatto(t) or len(g) < 4:
                continue
            p = Polygon([(x["lon"], x["lat"]) for x in g])
            a = p.area * 111_320 ** 2 * math.cos(math.radians(s["lat"])) / 10_000
            if p.is_valid and p.contains(Point(s["lon"], s["lat"])) and 1 <= a <= max_ha:
                scelti.append((a, e["id"], t, p))
        if scelti:
            a, i, t, p = min(scelti, key=lambda x: x[0])
            tipo = next(f"{k}={t[k]}" for k in TIPI if k in t)
            pol[s["id"]] = {"osm": f"way/{i}", "nome": t.get("name", tipo), "ettari": round(a, 1), "geojson": mapping(p)}
            print(f"{s['id']:34s} way/{i} {tipo} «{t.get('name', '—')[:40]}» {a:.1f} ha", flush=True)
        else:
            print(f"{s['id']:34s} nessuna area adatta che contenga il centro ({len(el)} aree attorno)", flush=True)
    f.write_text(json.dumps(pol, ensure_ascii=False))
    print("poligoni in tutto:", len(pol))
