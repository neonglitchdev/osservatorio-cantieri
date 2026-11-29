#!/usr/bin/env python3
"""Z.3 → E.8: poligoni OpenStreetMap dei cantieri, da Nominatim (1 richiesta al secondo, client generico).

Un poligono si accetta solo se contiene il centro del sito ed e' fra 1 ha e l'area del riquadro: cosi' le cifre si
contano sul cantiere e non sui vicini che il quadrato prende dentro. Scrive pipeline/poligoni.json (fuori da ricerca/, che carica_siti legge come elenchi di siti).
"""
import json
import math
import pathlib
import sys
import time
import urllib.parse
import urllib.request

from shapely.geometry import Point, shape

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from osserva import RADICE, carica_siti  # noqa: E402

RICERCHE = {
    "xai-colossus-1-memphis": ["xAI Colossus, Paul R Lowery Road, Memphis"],
    "xai-colossus-2-ms": ["Colossus 2, Memphis"],
    "nasa-lc39a-starship": ["Launch Complex 39A, Brevard County"],
    "milano-villaggio-olimpico": ["Villaggio Olimpico 2026 - Parco Porta Romana, Milano"],
    "rheinmetall-unterluss": ["Rheinmetall Waffe Munition GmbH, Niederlassung Unterlüß"],
    "electric-boat-groton": ["General Dynamics Electric Boat, Groton"],
    "microsoft-fairwater-wi": ["Microsoft Fairwater, Mount Pleasant", "Microsoft datacenter, Mount Pleasant, Wisconsin"],
    "stargate-abilene-tx": ["Stargate, Abilene, Texas", "Lancium Clean Campus, Abilene", "Crusoe, Abilene"],
    "milano-mind-ex-expo": ["MIND Milano Innovation District", "Human Technopole, Milano"],
    "amazon-rainier-in": ["Amazon data center, New Carlisle, Indiana", "Project Rainier, New Carlisle"],
    "meta-hyperion-la": ["Meta Hyperion data center, Richland Parish", "Meta data center, Holly Ridge, Louisiana"],
    "wenchang-hainan-cina": ["Hainan Commercial Spacecraft Launch Site", "海南商业航天发射场"],
    "google-west-memphis-ar": ["Google data center, West Memphis"],
}


def area_ha(g, lat):
    k = 111_320 * 111_320 * math.cos(math.radians(lat))
    return g.area * k / 10_000


if __name__ == "__main__":
    siti = {s["id"]: s for s in carica_siti()}
    uscita, rifiuti = {}, []
    for sid, ricerche in RICERCHE.items():
        s = siti[sid]
        centro = Point(s["lon"], s["lat"])
        max_ha = (2 * s["mezzo_lato_km"] * 1000) ** 2 / 10_000
        for q in ricerche:
            u = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
                {"q": q, "format": "jsonv2", "polygon_geojson": 1, "limit": 5})
            r = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "osservatorio-cantieri/1.0"}), timeout=60))
            time.sleep(1.1)
            for x in r:
                gj = x.get("geojson", {})
                if gj.get("type") not in ("Polygon", "MultiPolygon"):
                    continue
                g = shape(gj)
                a = area_ha(g, s["lat"])
                if g.contains(centro) and 1 <= a <= max_ha:
                    uscita[sid] = {"osm": f"{x['osm_type']}/{x['osm_id']}", "nome": x["display_name"][:140], "ettari": round(a, 1),
                                   "geojson": gj}
                    break
                rifiuti.append(f"{sid} «{q}»: {x['osm_type']}/{x['osm_id']} {a:.0f} ha, contiene il centro: {g.contains(centro)}")
            if sid in uscita:
                break
        print(f"{sid:28s} {'%s, %s ha' % (uscita[sid]['osm'], uscita[sid]['ettari']) if sid in uscita else 'nessun poligono accettato'}")
    (RADICE / "pipeline" / "poligoni.json").write_text(json.dumps(uscita, ensure_ascii=False))
    print(f"poligoni accettati: {len(uscita)} su {len(RICERCHE)}; scartati:\n  " + "\n  ".join(rifiuti[:20]))
