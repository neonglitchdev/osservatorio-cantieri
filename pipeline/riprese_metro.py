#!/usr/bin/env python3
"""E.9 – Riprese sotto il metro di ogni sito, con la loro data VERA di acquisizione.

Esri World Imagery Wayback pubblica una versione al mese, ma la versione del 2026 puo' mostrare una foto del 2018: la data
che conta e' quella della ripresa (SRC_DATE nei metadati della versione), non quella di pubblicazione. Per ogni versione si
chiede ai metadati quale ripresa si vede al centro del sito; le riprese distinte sotto il metro, con la prima versione che
le mostra, piu' le riprese NAIP del Planetary Computer (Stati Uniti), vanno in sito/dati/metro/<id>.json.
Le versioni gia' interrogate restano in pipeline/stato/metro/<id>.json: il giro quotidiano chiede solo le nuove.
Uso: .venv/bin/python pipeline/riprese_metro.py [--siti a,b]
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path.home() / ".claude" / "lib"))
from misura import autoprova  # noqa: E402
from osserva import RADICE, STAC, carica_siti  # noqa: E402

UA = {"User-Agent": "osservatorio-cantieri/1.0", "Content-Type": "application/json"}
WAYBACK = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json"
MAX_RIS = 1.0          # metri: «a non piu' di un metro dal suolo» (Francesco, 29/11/2026)
CACHE = RADICE / "pipeline" / "stato" / "metro"
USCITA = RADICE / "sito" / "dati" / "metro"


def get(url, dati=None):
    for attesa in (0, 5, 20, 60, 120):
        time.sleep(attesa)
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(url, dati, UA), timeout=60))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError):
            pass
    raise RuntimeError(f"nessuna risposta da {url[:90]}")


def versioni():
    out = []
    for num, v in get(WAYBACK).items():
        d = re.search(r"\d{4}-\d{2}-\d{2}", v.get("itemTitle", ""))
        if d and v.get("metadataLayerUrl"):
            out.append({"num": int(num), "data": d.group(0), "meta": v["metadataLayerUrl"]})
    return sorted(out, key=lambda x: x["data"])


def data_ripresa(a):
    s = str(a.get("SRC_DATE"))
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(a.get("SRC_DATE2")))   # mese/giorno/anno
    return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}" if m else None


def identifica(meta, lat, lon):
    """La ripresa piu' fine che la versione mostra nel punto; None se nessuna; 'errore' se il servizio non risponde."""
    q = urllib.parse.urlencode({
        # solo i livelli 0-6 (da 1,9 cm a 1,2 m): quelli piu' grossi non passano MAX_RIS, e chiederli raddoppia l'attesa
        "geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "sr": 4326, "layers": "all:0,1,2,3,4,5,6", "tolerance": 0,
        "mapExtent": f"{lon - 0.01},{lat - 0.01},{lon + 0.01},{lat + 0.01}", "imageDisplay": "400,400,96",
        "returnGeometry": "false", "f": "json"})
    try:
        ris = [r for r in get(f"{meta}/identify?{q}").get("results") or [] if r.get("layerId") is not None]
    except Exception:
        return "errore"
    if not ris:
        return None
    a = min(ris, key=lambda r: r["layerId"])["attributes"]      # livello piu' basso = risoluzione piu' fine
    return {"data": data_ripresa(a), "ris": a.get("SRC_RES"), "fonte": a.get("NICE_DESC") or a.get("SRC_DESC")}


def riprese(per_versione, naip):
    """Una ripresa per (data, risoluzione), con la prima versione che la mostra; solo quelle a MAX_RIS o meglio.
    Non per fonte: la stessa ripresa cambia nome nelle versioni (DigitalGlobe, poi Maxar, poi Vantor)."""
    viste = {}
    for num, r in sorted(per_versione.items(), key=lambda kv: kv[1]["data_versione"]):
        if not r.get("data"):
            continue
        try:
            ris = float(r["ris"])
        except (TypeError, ValueError, KeyError):
            continue
        if ris <= MAX_RIS:
            viste.setdefault((r["data"], ris), {"data": r["data"], "ris": ris, "fonte": r["fonte"],
                                                       "tipo": "wayback", "rif": int(num)})
    out = list(viste.values()) + [{"data": d, "ris": g, "fonte": "NAIP (USDA)", "tipo": "naip", "rif": i}
                                  for d, g, i in naip if g is not None and g <= MAX_RIS]
    return sorted(out, key=lambda x: x["data"])


def naip(lat, lon):
    voci = get(STAC, json.dumps({"collections": ["naip"], "intersects": {"type": "Point", "coordinates": [lon, lat]},
                                 "limit": 100}).encode())["features"]
    per_data = {}
    for v in sorted(voci, key=lambda v: v["id"]):
        per_data.setdefault(v["properties"]["datetime"][:10], (v["properties"]["datetime"][:10], v["properties"].get("gsd"), v["id"]))
    return list(per_data.values())


def misura_sito(s, vers, pool):
    f = CACHE / f"{s['id']}.json"
    cache = json.loads(f.read_text()) if f.exists() else {}
    mancano = [v for v in vers if str(v["num"]) not in cache]
    errori = 0
    for v, r in zip(mancano, pool.map(lambda v: identifica(v["meta"], s["lat"], s["lon"]), mancano)):
        if r == "errore":
            errori += 1                 # non si salva: la versione si richiede al giro dopo
            continue
        cache[str(v["num"])] = {**(r or {}), "data_versione": v["data"]}
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(cache))
    rr = riprese(cache, naip(s["lat"], s["lon"]))
    USCITA.mkdir(parents=True, exist_ok=True)
    (USCITA / f"{s['id']}.json").write_text(json.dumps({
        "aggiornato": dt.date.today().isoformat(), "versioni_lette": len(cache), "versioni_totali": len(vers),
        "punto": [s["lon"], s["lat"]], "riprese": rr}, ensure_ascii=False))
    ultima = rr[-1] if rr else None
    print(f"{s['id']}: {len(mancano) - errori} versioni nuove lette su {len(mancano)} ({errori} senza risposta), "
          f"{len(rr)} riprese sotto il metro, l'ultima {ultima['data'] + ' ' + ultima['fonte'] if ultima else '—'}", flush=True)
    return errori


def _autoprova():
    v = lambda d, ris, fonte="Vantor", dv="2025-01-01": {"data": d, "ris": ris, "fonte": fonte, "data_versione": dv}
    stessa = {"1": v("2025-11-10", "0.34", dv="2025-12-01"), "2": v("2025-11-10", "0.34", dv="2026-01-01")}
    assert len(riprese(stessa, [])) == 1 and riprese(stessa, [])[0]["rif"] == 1, "una ripresa in due versioni conta una volta, con la prima"
    rinomina = {"1": v("2018-12-16", "0.5", "DigitalGlobe", "2019-01-01"), "2": v("2018-12-16", "0.5", "Maxar", "2020-01-01")}
    assert len(riprese(rinomina, [])) == 1, "la stessa ripresa con il fornitore rinominato conta una volta"
    diverse = {"1": v("2018-12-16", "0.5"), "2": v("2018-12-16", "0.3", dv="2020-01-01")}
    assert len(riprese(diverse, [])) == 2, "stessa data, risoluzione diversa: due riprese"
    autoprova([
        ("Vantor 0,34 m", ({"1": v("2025-11-10", "0.34")}, []), True),
        ("solo lo sfondo TerraColor da 15 m", ({"1": v("2020-01-01", "15")}, []), False),
        ("ripresa senza data", ({"1": v(None, "0.3")}, []), False),
        ("NAIP 0,6 m", ({}, [("2024-10-01", 0.6, "x")]), True),
        ("NAIP 1,0 m al limite", ({}, [("2015-09-22", 1.0, "y")]), True),
        ("NAIP senza risoluzione", ({}, [("2015-09-22", None, "z")]), False),
    ], lambda x: bool(riprese(*x)), "riprese sotto il metro")
    assert data_ripresa({"SRC_DATE": "Null", "SRC_DATE2": "11/10/2025"}) == "2025-11-10"
    assert data_ripresa({"SRC_DATE": "Null", "SRC_DATE2": "Null"}) is None


if __name__ == "__main__":
    _autoprova()
    ap = argparse.ArgumentParser()
    ap.add_argument("--siti")
    a = ap.parse_args()
    siti = [s for s in carica_siti() if not a.siti or s["id"] in a.siti.split(",")]
    vers = versioni()
    print(f"{len(siti)} siti, {len(vers)} versioni Wayback (l'ultima del {vers[-1]['data']})", flush=True)
    with ThreadPoolExecutor(16) as pool:
        errori = sum(misura_sito(s, vers, pool) for s in siti)
    sys.exit(1 if errori else 0)
