"""Il giro dice «0 scene nuove» ovunque: e' vero? Confronto col catalogo grezzo del Planetary Computer, scritto
a parte (niente cerca/scegli di osserva.py). Un passaggio del catalogo dopo (ultima nostra - 10 giorni) deve essere
nostro, o scartato per un motivo dichiarato dalla pipeline; altrimenti e' «da spiegare»."""
import datetime as dt, json, pathlib, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from shapely.geometry import box, shape
sys.path.insert(0, str(pathlib.Path.home() / ".claude/lib"))
from misura import autoprova, conta, scrivi_risultato

R = pathlib.Path("/Volumes/Samsung/Progetti/osservatorio-cantieri")
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
COLL = {"S2": "sentinel-2-l2a", "LS": "landsat-c2-l2", "S1": "sentinel-1-rtc"}
SERVONO = {"S2": {"B02", "B03", "B04", "B08", "B11", "SCL"},
           "LS": {"blue", "green", "red", "nir08", "swir16", "qa_pixel"}, "S1": {"vv", "vh"}}


def post(corpo):
    for attesa in (0, 5, 20, 60):
        time.sleep(attesa)
        try:
            q = urllib.request.Request(STAC, json.dumps(corpo).encode(), method="POST", headers={
                "Content-Type": "application/json", "User-Agent": "osservatorio-cantieri/1.0"})
            return json.load(urllib.request.urlopen(q, timeout=60))
        except Exception as e:
            ultimo = e
    raise ultimo


def catalogo(sigla, bbox, da):
    corpo, voci = {"collections": [COLL[sigla]], "bbox": bbox, "limit": 500, "datetime": f"{da}T00:00:00Z/.."}, []
    while corpo:
        d = post(corpo)
        voci += d.get("features", [])
        nxt = next((l for l in d.get("links", []) if l.get("rel") == "next"), None)
        corpo = {**corpo, **(nxt.get("body") or {})} if nxt and nxt.get("method", "GET").upper() == "POST" else None
    return voci


def chiave(ident, giorno):
    return ident.split("_")[0], giorno


def spiegato(nostre, voce, bbox, sigla):
    p = voce["properties"]
    if chiave(voce["id"], p["datetime"][:10]) in nostre:
        return True, "nostro"
    if sigla in ("S2", "LS") and not p.get("eo:cloud_cover", 100) < 80:
        return True, "nuvole >= 80"
    if sigla == "LS" and p.get("platform") not in ("landsat-8", "landsat-9"):
        return True, f"satellite {p.get('platform')}"
    if not SERVONO[sigla] <= set(voce.get("assets", {})):
        return True, "bande mancanti"
    aoi = box(*bbox)
    if shape(voce["geometry"]).intersection(aoi).area / aoi.area < 0.5:
        return True, "copre meno di meta'"
    return False, "DA SPIEGARE"


def _prova():
    bb = [0, 0, 1, 1]
    tutto = {"type": "Polygon", "coordinates": [[[-1, -1], [2, -1], [2, 2], [-1, 2], [-1, -1]]]}
    angolo = {"type": "Polygon", "coordinates": [[[0.9, 0.9], [2, 0.9], [2, 2], [0.9, 2], [0.9, 0.9]]]}
    s2 = {k: {} for k in SERVONO["S2"]}
    v = lambda i, cc=10, g=tutto, a=s2, pl="sentinel-2c": {"id": i, "geometry": g, "assets": a, "properties": {
        "datetime": "2026-11-28T10:00:00Z", "eo:cloud_cover": cc, "platform": pl}}
    nostre = {("S2C", "2026-11-28")}
    casi = [("gia' nostro", (nostre, v("S2C_MSIL2A_x"), bb, "S2"), True),
            ("nuvoloso al 90%", (set(), v("S2C_MSIL2A_x", cc=90), bb, "S2"), True),
            ("copre un angolo", (set(), v("S2C_MSIL2A_x", g=angolo), bb, "S2"), True),
            ("senza SCL", (set(), v("S2C_MSIL2A_x", a={"B02": {}}), bb, "S2"), True),
            ("Landsat 7", (set(), v("LE07_x", a={k: {} for k in SERVONO["LS"]}, pl="landsat-7"), bb, "LS"), True),
            ("sereno, intero, non letto", (set(), v("S2C_MSIL2A_x"), bb, "S2"), False),
            ("altro satellite lo stesso giorno", (nostre, v("S2B_MSIL2A_x"), bb, "S2"), False)]
    assert autoprova(casi, lambda x: spiegato(*x)[0], "controllo scene nuove")


def un_sensore(sito, sigla, togli=0):
    righe = sorted((r for r in sito["oss"] if r[1] == sigla), key=lambda r: r[0])
    if togli:
        righe = righe[:-togli]
    if not righe:
        return {"sito": sito["id"], "sigla": sigla, "vuoto": True}
    ultimo = dt.date.fromisoformat(righe[-1][0])
    nostre = {chiave(r[2], r[0]) for r in righe}
    voci = catalogo(sigla, sito["riquadro"], (ultimo - dt.timedelta(days=10)).isoformat())
    esiti = [(v["id"], v["properties"]["datetime"][:10], *spiegato(nostre, v, sito["riquadro"], sigla)) for v in voci]
    dopo = sorted({v["properties"]["datetime"][:10] for v in voci if v["properties"]["datetime"][:10] > ultimo.isoformat()})
    return {"sito": sito["id"], "sigla": sigla, "ultima_nostra": ultimo.isoformat(), "nel_catalogo": len(voci),
            "giorni_del_catalogo_dopo_la_nostra": dopo,
            "motivi": {m: sum(1 for e in esiti if e[3] == m) for m in {e[3] for e in esiti}},
            "da_spiegare": [e[:2] for e in esiti if not e[2]]}


if __name__ == "__main__":
    _prova()
    siti = [json.load(open(f)) for f in sorted((R / "sito/dati/siti").glob("*.json"))]
    # controllo negativo sui dati veri: tolte le ultime 2 scene S2 lette, lo strumento le deve trovare
    neg = un_sensore(next(s for s in siti if s["id"] == "stargate-abilene-tx"), "S2", togli=2)
    assert neg["da_spiegare"], f"controllo negativo fallito: {neg}"
    print("controllo negativo sui dati veri: trovate", len(neg["da_spiegare"]), "scene tolte apposta")
    with ThreadPoolExecutor(6) as pool:
        esiti = list(pool.map(lambda x: un_sensore(*x), [(s, g) for s in siti for g in ("S2", "LS", "S1")]))
    pieni = [e for e in esiti if not e.get("vuoto")]
    rotti = [e for e in pieni if e["da_spiegare"]]
    voci = sum(e["nel_catalogo"] for e in pieni)
    spiegare = sum(len(e["da_spiegare"]) for e in pieni)
    motivi = {}
    for e in pieni:
        for m, n in e["motivi"].items():
            motivi[m] = motivi.get(m, 0) + n
    print(conta(len(rotti), len(pieni), "coppie sito-satellite con scene del catalogo non lette e non spiegate"))
    print(conta(spiegare, voci, "voci del catalogo da spiegare"))
    print("motivi:", motivi)
    for e in rotti:
        print("  ", e["sito"], e["sigla"], "ultima nostra", e["ultima_nostra"], e["da_spiegare"][:4])
    for e in sorted(pieni, key=lambda e: e["ultima_nostra"])[:5]:
        print("   piu' vecchia:", e["sito"], e["sigla"], e["ultima_nostra"], "dopo nel catalogo:", e["giorni_del_catalogo_dopo_la_nostra"])
    f = scrivi_risultato(R / "pipeline/verifiche", {"quando": dt.datetime.now().isoformat(timespec="seconds"),
                         "domanda": "il giro delle 23:41 dice 0 scene nuove ovunque: il catalogo e' d'accordo?",
                         "controllo_negativo": neg, "esiti": esiti, "motivi": motivi}, "scene-nuove-contro-catalogo")
    print("scritto", f)
    sys.exit(1 if rotti else 0)
