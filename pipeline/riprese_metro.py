#!/usr/bin/env python3
"""E.9 – Riprese sotto il metro di ogni sito, con la loro data VERA di acquisizione.

Esri World Imagery Wayback pubblica una versione al mese, ma la versione del 2026 puo' mostrare una foto del 2018: la data
che conta e' quella della ripresa (SRC_DATE nei metadati della versione), non quella di pubblicazione. Per ogni versione si
chiede ai metadati quale ripresa si vede al centro del sito; le riprese distinte sotto il metro, con la prima versione che
le mostra, piu' le riprese NAIP del Planetary Computer (Stati Uniti), vanno in sito/dati/metro/<id>.json.
Si leggono solo le versioni in cui la tessera del centro cambia (servizio tilemap), piu' le ortofoto regionali aperte (ORTOFOTO).
Le versioni gia' interrogate restano in pipeline/stato/metro/<id>.json: il giro quotidiano chiede solo le nuove.
Uso: .venv/bin/python pipeline/riprese_metro.py [--siti a,b]
"""
import argparse
import datetime as dt
import json
import math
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


def riprese(per_versione, naip, orto=()):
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
                                  for d, g, i in naip if g is not None and g <= MAX_RIS] + [o for o in orto if o["ris"] <= MAX_RIS]
    return sorted(out, key=lambda x: x["data"])


def naip(lat, lon):
    voci = get(STAC, json.dumps({"collections": ["naip"], "intersects": {"type": "Point", "coordinates": [lon, lat]},
                                 "limit": 100}).encode())["features"]
    per_data = {}
    for v in sorted(voci, key=lambda v: v["id"]):
        per_data.setdefault(v["properties"]["datetime"][:10], (v["properties"]["datetime"][:10], v["properties"].get("gsd"), v["id"]))
    return list(per_data.values())


def catena(lat, lon, vers, lette):
    """Versioni Wayback in cui cambia la tessera z17 del centro, dalla piu' recente: il servizio tilemap dice in quale
    versione la tessera e' cambiata l'ultima volta (lo stesso metodo dell'app Wayback). Provato il 29/11 contro le 199
    versioni lette una per una: 7 cambi di ripresa su 7 a Starbase, 3 su 3 al LC-39A, con 25 e 16 chiamate.
    Si ferma alla prima versione gia' letta: la storia precedente non cambia."""
    z = 17
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    pos = {v["num"]: i for i, v in enumerate(vers)}
    out, i = [], len(vers) - 1
    while i >= 0:
        r = get(f"https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tilemap/{vers[i]['num']}/{z}/{y}/{x}")
        if not r.get("data") or r["data"][0] == 0:
            break
        sel = (r.get("select") or [vers[i]["num"]])[0]
        if sel not in pos or str(sel) in lette:
            break
        out.append(sel)
        i = min(pos[sel], i) - 1
    return out


# ortofoto pubbliche regionali, solo dove sono piu' fini o piu' recenti di cio' che Esri mostra (29/11/2026: Unterluess
# volata il 01/05/2026 contro la foto Esri del 18/04/2022). Il WMS mostra solo l'ultimo volo: la ripresa si rilegge
# a ogni giro, cosi' quando cambia il volo cambia anche la data scritta.
ORTOFOTO = [
    {"fonte": "GeoBasis-DE/LGLN Niedersachsen, CC BY 4.0", "bbox": (6.6, 51.29, 11.6, 53.9),
     "wms": "https://opendata.lgln.niedersachsen.de/doorman/noauth/dop_wms", "layer": "ni_dop20", "info": "ni_dop20_info",
     "formato": "text/html", "data": r"Datum der Befliegung:\s*(?P<a>\d{4})(?P<m>\d{2})(?P<g>\d{2})",
     "ris": r"Pixels \[cm\]\s*(\d+)", "cm": True},
    {"fonte": "GeoBasis-DE/Geobasis NRW, dl-de/zero-2.0", "bbox": (5.86, 50.32, 9.46, 52.53),
     "wms": "https://www.wms.nrw.de/geobasis/wms_nw_dop", "layer": "nw_dop_rgb", "info": "nw_dop_utm_info",
     "formato": "text/plain", "data": r"Bildflugdatum = '(?P<g>\d{2})\.(?P<m>\d{2})\.(?P<a>\d{4})'",
     "ris": r"Bodenaufl\S* = '([\d.]+)'", "cm": False},
    # Queensland: le date non stanno nel WMS ma nelle impronte dell'ImageServer (query ArcGIS); il mosaico «latest»
    # mostra il volo piu' recente. Bowen: Abbot Point 10 cm del 11-14/07/2022 (Esri e' piu' recente ma a 0,31 m).
    {"fonte": "State of Queensland (QSIP)", "bbox": (137.9, -29.2, 153.6, -9.0),
     "wms": "https://spatial-img.information.qld.gov.au/arcgis/services/Basemaps/LatestStateProgram_AllUsers/ImageServer/WMSServer",
     "layer": "LatestStateProgram_AllUsers",
     "rest": "https://spatial-img.information.qld.gov.au/arcgis/rest/services/Basemaps/LatestStateProgram_AllUsers/ImageServer/query"},
]


def leggi_impronte(o, impronte):
    """Il volo piu' recente fra le impronte al punto; None se e' piu' grossolano di MAX_RIS (res_unit 2 = cm)."""
    voli = [a for a in (f["attributes"] for f in impronte) if a.get("capturestart") and a.get("res_unit") == 2]
    if not voli:
        return None
    a = max(voli, key=lambda a: a["capturestart"])
    ris = a["res_value"] / 100
    if ris > MAX_RIS:
        return None
    return {"data": dt.datetime.fromtimestamp(a["capturestart"] / 1000, dt.timezone.utc).date().isoformat(), "ris": ris,
            "fonte": o["fonte"], "tipo": "wms", "rif": {"url": o["wms"], "layer": o["layer"]}}


def leggi_info(o, testo):
    d, r = re.search(o["data"], testo), re.search(o["ris"], testo)
    if not (d and r):
        return None
    return {"data": f"{d['a']}-{d['m']}-{d['g']}", "ris": float(r[1]) / (100 if o["cm"] else 1), "fonte": o["fonte"],
            "tipo": "wms", "rif": {"url": o["wms"], "layer": o["layer"]}}


def ortofoto(lat, lon):
    out = []
    for o in ORTOFOTO:
        W, S, E, N = o["bbox"]
        if not (W <= lon <= E and S <= lat <= N):
            continue
        if "rest" in o:
            q = urllib.parse.urlencode({"geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326,
                                        "spatialRel": "esriSpatialRelIntersects", "outFields": "*", "returnGeometry": "false", "f": "json"})
            try:
                r = leggi_impronte(o, get(f"{o['rest']}?{q}").get("features") or [])
            except Exception:
                continue    # shortcut: come sotto, il servizio giu' toglie la ripresa fino al giro dopo
            if r:
                out.append(r)
            continue
        q = urllib.parse.urlencode({
            "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetFeatureInfo", "LAYERS": o["info"], "QUERY_LAYERS": o["info"],
            "CRS": "EPSG:4326", "BBOX": f"{lat - 0.001},{lon - 0.001},{lat + 0.001},{lon + 0.001}", "WIDTH": 101,
            "HEIGHT": 101, "I": 50, "J": 50, "FORMAT": "image/png", "INFO_FORMAT": o["formato"], "STYLES": ""})
        try:
            testo = urllib.request.urlopen(urllib.request.Request(f"{o['wms']}?{q}", headers=UA), timeout=60).read().decode("utf-8", "replace")
        except Exception:
            continue    # shortcut: un servizio regionale giu' toglie la sua ripresa fino al giro dopo
        r = leggi_info(o, re.sub(r"<[^>]+>", " ", testo))
        if r and r["ris"] <= MAX_RIS:
            out.append(r)
    return out


def misura_sito(s, vers):
    f = CACHE / f"{s['id']}.json"
    cache = json.loads(f.read_text()) if f.exists() else {}
    per_num = {v["num"]: v for v in vers}
    errori = 0
    try:
        nuove = catena(s["lat"], s["lon"], vers, cache)
        for num in nuove:
            r = identifica(per_num[num]["meta"], s["lat"], s["lon"])
            if r == "errore":
                errori += 1                 # non si salva: la versione si richiede al giro dopo
                continue
            cache[str(num)] = {**(r or {}), "data_versione": per_num[num]["data"]}
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(cache))
        rr = riprese(cache, naip(s["lat"], s["lon"]), ortofoto(s["lat"], s["lon"]))
    except Exception as e:
        print(f"{s['id']}: fallito ({e}); resta l'elenco di ieri", flush=True)
        return 1
    USCITA.mkdir(parents=True, exist_ok=True)
    (USCITA / f"{s['id']}.json").write_text(json.dumps({
        "aggiornato": dt.date.today().isoformat(), "versioni_lette": len(cache), "versioni_totali": len(vers),
        "punto": [s["lon"], s["lat"]], "riprese": rr}, ensure_ascii=False))
    ultima = rr[-1] if rr else None
    print(f"{s['id']}: {len(nuove)} versioni con cambiamenti nuove ({errori} senza risposta), {len(rr)} riprese sotto "
          f"il metro, l'ultima {ultima['data'] + ' ' + ultima['fonte'] if ultima else '—'}", flush=True)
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
    lgln, nrw, qld = ORTOFOTO
    imp = lambda anno, cm: {"attributes": {"capturestart": dt.datetime(anno, 7, 11, tzinfo=dt.timezone.utc).timestamp() * 1000,
                                           "res_value": cm, "res_unit": 2}}
    assert leggi_impronte(qld, [imp(2019, 20), imp(2022, 10)])["data"] == "2022-07-11", "vale il volo piu' recente"
    assert leggi_impronte(qld, [imp(2022, 10), imp(2024, 240)]) is None, "il piu' recente a 2,4 m non passa il metro"
    assert leggi_impronte(qld, []) is None
    assert leggi_info(lgln, "Datum der Befliegung: \n 20260501 \n Bodenaufl&ouml;sung eines Pixels [cm] \n 20")["data"] == "2026-05-01"
    assert leggi_info(nrw, "Bildflugdatum = '07.06.2024'\n Bodenauflösung = '0.10'")["ris"] == 0.10
    assert leggi_info(nrw, "Layer 'nw_dop_utm_info'\n Feature 6449:") is None, "fuori dal Land: nessuna ripresa"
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
    with ThreadPoolExecutor(8) as pool:      # un sito per filo: la catena di un sito e' sequenziale per costruzione
        errori = sum(pool.map(lambda s: misura_sito(s, vers), siti))
    sys.exit(1 if errori else 0)
