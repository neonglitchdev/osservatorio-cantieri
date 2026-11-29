#!/usr/bin/env python3
"""Osservatorio dei cantieri: misura del cambiamento a ogni passaggio di satellite. Metodo v1.

Fonti, tutte dal Planetary Computer (gratuito, token anonimo):
  S2  Sentinel-2 L2A          10 m, ottico, un passaggio ogni 2-5 giorni
  LS  Landsat 8/9 C2 L2       30 m, ottico, ogni 8 giorni (i due insieme)
  S1  Sentinel-1 RTC          10 m, radar: vede di notte e attraverso le nuvole

Metodo (sul solco di CCDC, Zhu e Woodcock 2014, semplificato):
  1. per ogni pixel e ogni banda, modello armonico annuale y = a + b cos(2πt) + c sin(2πt) stimato sul
     riferimento 2017-2018 (le stagioni non sono un cambiamento);
  2. ogni osservazione successiva: residui standardizzati sull'RMSE del riferimento, somma dei quadrati sulle
     bande, contro il chi quadro al 99% (5 bande ottiche: 15,09; 2 bande radar: 9,21);
  3. il pixel CAMBIA quando supera la soglia in K osservazioni valide consecutive: una nuvola sfuggita alla
     maschera non basta. La data del cambiamento e' quella del primo superamento della serie.
  4. fusione: un pixel cambiato sia in un ottico (S2 o LS) sia nel radar e' «confermato da due fisiche».

Uso:  .venv/bin/python pipeline/osserva.py [--siti id1,id2] [--da-capo]
Lo stato di ogni modello resta in pipeline/stato/: il giro settimanale legge solo i passaggi nuovi.
"""
import argparse
import datetime as dt
import json
import math
import os
import pathlib
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

os.environ.update({
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF,.tiff",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MULTIPLEX": "YES",
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "VSI_CACHE": "TRUE",
})
import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import Affine
from rasterio.vrt import WarpedVRT
from shapely.geometry import box, shape

RADICE = pathlib.Path(__file__).resolve().parent.parent
STATO = RADICE / "pipeline" / "stato"
USCITA = RADICE / "sito" / "dati"
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{}"
METODO = "v2"
INIZIO = dt.date(2017, 1, 1)
FINE_BASE = dt.date(2019, 1, 1)          # il riferimento e' [2017-01-01, 2019-01-01)
RES = 10.0                               # metri del pixel della griglia comune
HA_PX = RES * RES / 10_000
MIN_BASE = 12                            # osservazioni valide minime per stimare il modello di un pixel
GIORNO0 = dt.date(1970, 1, 1)

# soglie tarate il 29/11/2026 su 3 controlli negativi e 2 positivi: pipeline/taratura/taratura_2026-11-29_112626_24750.json
SENSORI = {
    "S2": {"coll": "sentinel-2-l2a", "bande": ["B02", "B03", "B04", "B08", "B11"], "maschera": "SCL",
           # le scene escluse (nuvole >= 80% sulla tessera) hanno il sito sereno al 25% in 90 su 2.405, nessun sito
           # sopra 5 scene e 10%: pipeline/taratura/filtro-nuvole-tutti_2026-11-29_175551_18234.json
           "filtro": {"op": "<", "args": [{"property": "eo:cloud_cover"}, 80]},
           "chi2": 15.09, "rmse_min": 0.05, "finestra": 120, "quota": 0.9, "n_min": 6, "min_valido": 0.25},
    "LS": {"coll": "landsat-c2-l2", "bande": ["blue", "green", "red", "nir08", "swir16"], "maschera": "qa_pixel",
           "filtro": {"op": "and", "args": [
               {"op": "<", "args": [{"property": "eo:cloud_cover"}, 80]},
               {"op": "in", "args": [{"property": "platform"}, ["landsat-8", "landsat-9"]]}]},
           "chi2": 15.09, "rmse_min": 0.04, "finestra": 120, "quota": 0.9, "n_min": 4, "min_valido": 0.25},
    "S1": {"coll": "sentinel-1-rtc", "bande": ["vv", "vh"], "maschera": None, "filtro": None,
           "chi2": 9.21, "rmse_min": 1.5, "finestra": 120, "quota": 0.9, "n_min": 6, "min_valido": 0.5, "per_orbita": True, "min_orbite": 2},
}


# ---------------------------------------------------------------- rete

def _http(metodo, url, corpo=None, tentativi=5):
    dati = json.dumps(corpo).encode() if corpo is not None else None
    for i in range(tentativi):
        try:
            r = urllib.request.Request(url, data=dati, method=metodo,
                                       headers={"Content-Type": "application/json",
                                                "User-Agent": "osservatorio-cantieri/1.0"})
            return json.load(urllib.request.urlopen(r, timeout=90))
        except Exception:
            if i == tentativi - 1:
                raise
            time.sleep(2 ** i)


_gettoni, _blocco = {}, threading.Lock()


def firma(coll, href):
    """Il token SAS scade quando dice `msft:expiry`: per Landsat e Sentinel-1 anche 13 minuti dopo l'emissione (misurato
    il 29/11). Tenerlo 40 minuti a tempo fisso ha perso tutte le scene di 14 siti con un 403."""
    with _blocco:
        g = _gettoni.get(coll)
        if not g or time.time() > g[1] - 120:
            d = _http("GET", SAS.format(coll))
            scade = dt.datetime.fromisoformat(d["msft:expiry"].replace("Z", "+00:00")).timestamp()
            g = (d["token"], scade)
            _gettoni[coll] = g
    return f"{href}?{g[0]}"


def cerca(sigla, bbox, da):
    s = SENSORI[sigla]
    corpo = {"collections": [s["coll"]], "bbox": list(bbox), "limit": 1000,
             "datetime": f"{da.isoformat()}T00:00:00Z/.."}
    if s["filtro"]:
        corpo.update({"filter": s["filtro"], "filter-lang": "cql2-json"})
    voci, richiesta = [], ("POST", STAC, corpo)
    while richiesta:
        d = _http(*richiesta)
        voci += d.get("features", [])
        nxt = next((l for l in d.get("links", []) if l.get("rel") == "next"), None)
        if not nxt:
            break
        if nxt.get("method", "GET").upper() == "POST":
            richiesta = ("POST", nxt["href"], {**corpo, **(nxt.get("body") or {})})
        else:
            richiesta = ("GET", nxt["href"], None)
    return voci


def scegli(sigla, voci, bbox):
    """Una scena per passaggio: la stessa acquisizione compare in piu' tessere vicine, si tiene la piu' coprente."""
    aoi, migliori = box(*bbox), {}
    servono = set(SENSORI[sigla]["bande"]) | ({SENSORI[sigla]["maschera"]} if SENSORI[sigla]["maschera"] else set())
    for v in voci:
        # le scene radar 1SDH/1SSH sono in HH/HV, senza VV: non sono guasti, sono prodotti che questo metodo non legge
        if not servono <= set(v.get("assets", {})):
            continue
        p = v["properties"]
        chiave = (p.get("platform"), p["datetime"][:10], p.get("sat:relative_orbit"))
        cop = shape(v["geometry"]).intersection(aoi).area / aoi.area
        if cop >= 0.5 and cop > migliori.get(chiave, (0, None))[0]:
            migliori[chiave] = (cop, v)
    return sorted((v for _, v in migliori.values()), key=lambda v: v["properties"]["datetime"])


# ---------------------------------------------------------------- griglia e lettura

def griglia(lat, lon, mezzo_lato_km):
    n = int(round(2 * mezzo_lato_km * 1000 / RES))
    dlat, dlon = RES / 111_320, RES / (111_320 * math.cos(math.radians(lat)))
    W, N = lon - n / 2 * dlon, lat + n / 2 * dlat
    return {"T": Affine(dlon, 0, W, 0, -dlat, N), "n": n, "bbox": (W, N - n * dlat, W + n * dlon, N)}


def leggi(href, g, resampling):
    with rasterio.open(href) as src, WarpedVRT(src, crs="EPSG:4326", transform=g["T"], width=g["n"],
                                               height=g["n"], resampling=resampling) as v:
        return v.read(1)


def boxcar(a, r=2):
    """Media mobile (2r+1)x(2r+1) che ignora i NaN: toglie lo speckle del radar."""
    ok = np.isfinite(a)
    v = np.where(ok, a, 0.0)
    def somma(x):
        c = np.pad(x, ((r + 1, r), (r + 1, r))).cumsum(0).cumsum(1)
        k = 2 * r + 1
        return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    cnt = somma(ok.astype(float))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(ok & (cnt > 0), somma(v) / cnt, np.nan)


def osserva(sigla, voce, g):
    """Torna (frazione valida, matrice bande x pixel con NaN dove non valida, oppure None)."""
    s, a = SENSORI[sigla], voce["assets"]
    h = lambda k: firma(s["coll"], a[k]["href"])
    if sigla == "S2":
        scl = leggi(h("SCL"), g, Resampling.nearest)
        ok = np.isin(scl, (4, 5, 6, 7))      # vegetazione, suolo nudo, acqua, non classificato
        frazione = float(ok.mean())
        if frazione < s["min_valido"]:
            return frazione, None
        # dalla baseline 04.00 (25/01/2022) ESA somma 1000 ai valori: senza togliere l'offset, ogni scena dopo
        # quella data sembrerebbe un cambiamento
        off = 1000.0 if voce["properties"].get("s2:processing_baseline", "00.00") >= "04.00" else 0.0
        y = []
        for b in s["bande"]:
            dn = leggi(h(b), g, Resampling.bilinear).astype(np.float32)
            y.append(np.where(dn > 0, (dn - off) / 10_000, np.nan))
    elif sigla == "LS":
        qa = leggi(h("qa_pixel"), g, Resampling.nearest).astype(np.uint16)
        # bit 6 limpido o 7 acqua, e nessuno dei bit 1-5 (nuvola dilatata, cirro, nuvola, ombra, neve)
        ok = ((qa & 0b11000000) > 0) & ((qa & 0b00111110) == 0)
        frazione = float(ok.mean())
        if frazione < s["min_valido"]:
            return frazione, None
        y = []
        for b in s["bande"]:
            dn = leggi(h(b), g, Resampling.bilinear).astype(np.float32)
            y.append(np.where(dn > 0, dn * 0.0000275 - 0.2, np.nan))
    else:
        y = []
        for b in s["bande"]:
            lin = leggi(h(b), g, Resampling.bilinear).astype(np.float32)
            lin = boxcar(np.where(np.isfinite(lin) & (lin > 0), lin, np.nan))
            y.append(10 * np.log10(lin))
        ok = np.isfinite(y[0]) & np.isfinite(y[1])
        frazione = float(ok.mean())
        if frazione < s["min_valido"]:
            return frazione, None
    y = np.stack(y).reshape(len(s["bande"]), -1)
    y[:, ~ok.ravel()] = np.nan
    return frazione, y


# ---------------------------------------------------------------- modello per pixel

def anni(giorno):
    return (giorno - INIZIO).days / 365.25


def armoniche(giorno):
    w = 2 * math.pi * anni(giorno)
    return np.array([1.0, math.cos(w), math.sin(w)])


class Modello:
    """Armonico annuale per pixel, stimato per accumulo (equazioni normali): la memoria non cresce coi passaggi."""

    def __init__(self, P, B, par):
        self.par = par
        self.XtX = np.zeros((P, 3, 3))
        self.Xty = np.zeros((P, 3, B))
        self.yy = np.zeros((P, B))
        self.cnt = np.zeros(P, np.int32)
        self.pronto = False

    def base(self, giorno, y, orb=None):
        ok = np.isfinite(y).all(0)
        x = armoniche(giorno)
        yo = y[:, ok].T.astype(np.float64)
        self.XtX[ok] += np.outer(x, x)
        self.Xty[ok] += x[None, :, None] * yo[:, None, :]
        self.yy[ok] += yo ** 2
        self.cnt[ok] += 1

    def chiudi(self):
        P, B = self.yy.shape
        self.valido = self.cnt >= MIN_BASE
        self.beta = np.zeros((P, 3, B))
        v = self.valido
        if v.any():
            self.beta[v] = np.linalg.solve(self.XtX[v], self.Xty[v])
        rss = (self.yy - 2 * np.einsum("pkb,pkb->pb", self.beta, self.Xty)
               + np.einsum("pkb,pkl,plb->pb", self.beta, self.XtX, self.beta))
        dof = np.maximum(self.cnt - 3, 1)[:, None]
        # il pavimento dell'RMSE e' la soglia in unita' fisiche: sotto ~0,1 di riflettanza (o ~4 dB) non e' un cantiere
        self.rmse = np.maximum(np.sqrt(np.maximum(rss, 0) / dof), self.par["rmse_min"])
        self.avvio = np.zeros(P, np.int32)           # giorni dal 1970 del primo superamento del candidato, 0 = nessuno
        self.nv = np.zeros(P, np.int16)              # passaggi validi dall'avvio
        self.nf = np.zeros(P, np.int16)              # di cui fuori soglia
        self.cambio = np.zeros(P, np.int32)          # giorni dal 1970 del cambiamento confermato, 0 = nessuno
        self.ultima = np.array([0.0, 0.0])           # quota fuori soglia e giorno dell'ultima scena accettata
        self.pronto = True
        # le somme servono solo alla stima: lo stato salvato resta piccolo
        del self.XtX, self.Xty, self.yy

    def vivi(self):
        """Pixel in allerta: candidati con almeno 3 passaggi, non ancora confermati."""
        return (self.avvio > 0) & (self.nv >= 3) & (self.cambio == 0)

    def controlla(self, giorno, y, orb=None):
        """Torna (pixel valutati, in allerta, cambiati in tutto), oppure None se la scena e' scartata.

        Un candidato nasce al primo superamento; muore se i superamenti scendono sotto la quota; e' confermato
        quando, passati `finestra` giorni con almeno `n_min` passaggi validi, i superamenti restano sopra la quota.
        """
        p = self.par
        ok = np.isfinite(y).all(0) & self.valido
        if not ok.any():
            return None
        pred = np.einsum("k,pkb->bp", armoniche(giorno), self.beta)
        stat = np.nansum(((y - pred) / self.rmse.T) ** 2, axis=0)
        fuori = ok & (stat > p["chi2"])
        g = (giorno - GIORNO0).days
        attivi = ok & (self.cambio == 0)
        quota = float(fuori[attivi].mean()) if attivi.any() else 0.0
        # salto di scena: da sotto il 20% a sopra il 60% in meno di 20 giorni e' atmosfera, non un cantiere
        if quota > 0.6 and self.ultima[0] < 0.2 and g - self.ultima[1] < 20:
            return None
        self.ultima[:] = (quota, g)
        nuovo = attivi & fuori & (self.avvio == 0)
        self.avvio[nuovo], self.nv[nuovo], self.nf[nuovo] = g, 0, 0
        cand = attivi & (self.avvio > 0)
        self.nv[cand] += 1
        self.nf[cand] += fuori[cand]
        rapporto = self.nf / np.maximum(self.nv, 1)
        muore = cand & (self.nv >= 3) & (rapporto < p["quota"])
        self.avvio[muore], self.nv[muore], self.nf[muore] = 0, 0, 0
        conferma = cand & ~muore & (g - self.avvio >= p["finestra"]) & (self.nv >= p["n_min"])
        self.cambio[conferma] = self.avvio[conferma]
        allerta = cand & ~muore & ~conferma & (self.nv >= 3)
        return int(ok.sum()), int(allerta.sum()), int((self.cambio > 0).sum())

    def salva(self, f):
        np.savez_compressed(f, **{c: getattr(self, c) for c in CAMPI})

    @classmethod
    def carica(cls, f, par):
        d = np.load(f)
        m = cls.__new__(cls)
        m.par, m.pronto = par, True
        for c in CAMPI:
            setattr(m, c, d[c])
        return m


CAMPI = ("beta", "rmse", "valido", "avvio", "nv", "nf", "cambio", "cnt", "ultima")


class PerOrbita:
    """Radar: un modello per orbita relativa. Un edificio rimanda un'eco forte da un'orbita e debole dall'altra:
    mescolate in un modello solo, la persistenza al 90% non regge (29/11, Villaggio Olimpico: 0,9 ha confermati su
    18,5). Un pixel e' cambiato se e' confermato in almeno un'orbita; la data e' la piu' antica."""

    def __init__(self, P, B, par):
        self.P, self.B, self.par, self.orbite, self.pronto = P, B, par, {}, False

    def _m(self, orb):
        if orb not in self.orbite:
            self.orbite[orb] = Modello(self.P, self.B, self.par)
        return self.orbite[orb]

    def base(self, giorno, y, orb=None):
        self._m(orb).base(giorno, y)

    def chiudi(self):
        for m in self.orbite.values():
            if not m.pronto:
                m.chiudi()
        self.pronto = True

    def controlla(self, giorno, y, orb=None):
        m = self._m(orb)
        if not m.pronto:
            m.chiudi()          # orbita comparsa dopo il riferimento: nessun pixel col modello, nessun superamento
        e = m.controlla(giorno, y)
        return None if e is None else (e[0], int(self.vivi().sum()), int((self.cambio > 0).sum()))

    def _pronti(self):
        return [m for m in self.orbite.values() if m.pronto]

    def _richieste(self):
        """Orbite che devono confermare un pixel: `min_orbite`, ma non piu' di quante ne hanno un modello valido li'.
        Tarato il 29/11 sui radar per orbita: con «basta un'orbita» Firenze e Acropoli davano l'8,0% e il 7,1% di falsi,
        con «almeno due» l'1,4% e l'1,0%, mentre il Villaggio Olimpico passa da 87 a 229 pixel."""
        validi = np.sum([m.valido for m in self._pronti()], axis=0) if self._pronti() else np.zeros(self.P)
        return np.clip(validi, 1, self.par.get("min_orbite", 1))

    @property
    def cambio(self):
        pronti = self._pronti()
        if not pronti:
            return np.zeros(self.P, np.int32)
        date = np.stack([np.where(m.cambio > 0, m.cambio, np.iinfo(np.int32).max) for m in pronti])
        quante = (date < np.iinfo(np.int32).max).sum(0)
        prima = date.min(0)
        return np.where(quante >= self._richieste(), prima, 0).astype(np.int32)

    @property
    def valido(self):
        v = np.zeros(self.P, bool)
        for m in self._pronti():
            v |= m.valido
        return v

    def vivi(self):
        quante = np.sum([m.vivi() | (m.cambio > 0) for m in self._pronti()], axis=0) if self._pronti() else 0
        return (quante >= self._richieste()) & (self.cambio == 0)

    def salva(self, f):
        self.chiudi()
        np.savez_compressed(f, **{f"o{o}__{c}": getattr(m, c) for o, m in self.orbite.items() for c in CAMPI})

    @classmethod
    def carica(cls, f, par):
        d = np.load(f)
        if not any("__" in k for k in d.files):
            raise ValueError(f"{f.name}: stato del radar a modello unico, va rimisurato per orbita")
        x = cls.__new__(cls)
        x.par, x.orbite, x.pronto, x.B = par, {}, True, 2
        for k in d.files:
            o, c = k[1:].split("__", 1)
            m = x.orbite.setdefault(o, Modello.__new__(Modello))
            m.par, m.pronto = par, True
            setattr(m, c, d[k])
        x.P = next(iter(x.orbite.values())).cambio.size
        return x


def classe(sigla):
    return PerOrbita if SENSORI[sigla].get("per_orbita") else Modello


# ---------------------------------------------------------------- un sensore su un sito

def _misura_una_volta(sito, sigla, g, precedenti, da_capo, operai=24):
    s = SENSORI[sigla]
    f_stato = STATO / f"{sito['id']}_{sigla}.npz"
    P, B = g["n"] ** 2, len(s["bande"])
    m = None
    if f_stato.exists() and not da_capo and precedenti:
        try:
            m = classe(sigla).carica(f_stato, s)
            oss = precedenti
            # le scene arrivano in ritardo e non in ordine: si rileggono gli ultimi 10 giorni, i doppioni li toglie `visti`
            da = dt.date.fromisoformat(oss[-1][0]) - dt.timedelta(days=10)
        except (KeyError, ValueError) as e:          # stato di un formato vecchio: si rifa' da capo
            print(f"  {sigla}: {e}", flush=True)
            m = None
    if m is None:
        m, oss, da = classe(sigla)(P, B, s), [], INIZIO
    cache = os.environ.get("OSSERVA_CACHE")          # per la taratura: le serie grezze restano sul disco
    serie_grezza = []
    voci = scegli(sigla, cerca(sigla, g["bbox"], da), g["bbox"])
    visti = {o[2] for o in oss}
    voci = [v for v in voci if v["id"] not in visti]
    t0 = time.time()

    def lavora(v):
        for prova in (1, 2):
            try:
                return v, osserva(sigla, v, g)
            except Exception as e:                   # una scena illeggibile si salta e si conta
                if prova == 1 and ("403" in str(e) or "authenticat" in str(e).lower()):
                    with _blocco:
                        _gettoni.pop(s["coll"], None)   # token scaduto prima del previsto: se ne chiede uno nuovo
                    continue
                return v, ("errore", str(e)[:160])

    errori, primo_errore = 0, ""
    with ThreadPoolExecutor(operai) as pool:
        for v, esito in pool.map(lavora, voci):
            giorno = dt.date.fromisoformat(v["properties"]["datetime"][:10])
            if esito[0] == "errore":
                errori += 1
                primo_errore = primo_errore or f"{v['id']}: {esito[1]}"
                continue
            frazione, y = esito
            riga = [giorno.isoformat(), sigla, v["id"], round(frazione, 2), None, None]
            if y is not None:
                if cache:
                    serie_grezza.append((giorno, y.astype(np.float16)))
                orb = str(v["properties"].get("sat:relative_orbit"))
                if giorno < FINE_BASE:
                    m.base(giorno, y, orb)
                    riga[4], riga[5] = 0.0, 0.0
                else:
                    if not m.pronto:
                        m.chiudi()
                    esito = m.controlla(giorno, y, orb)
                    if esito is None:
                        riga[3] = -abs(riga[3])          # scartata dal salto di scena: quota negativa
                    else:
                        riga[4], riga[5] = round(esito[1] * HA_PX, 2), round(esito[2] * HA_PX, 2)
            oss.append(riga)
    if not m.pronto:
        m.chiudi()
    if cache and serie_grezza:
        pathlib.Path(cache).mkdir(parents=True, exist_ok=True)
        np.savez(pathlib.Path(cache) / f"{sito['id']}_{sigla}.npz",
                 giorni=np.array([(g - GIORNO0).days for g, _ in serie_grezza]),
                 y=np.stack([y for _, y in serie_grezza]))
    usate = sum(1 for o in oss if o[4] is not None)
    print(f"  {sigla}: {len(voci)} scene nuove lette in {time.time() - t0:.0f}s, {errori} illeggibili"
          f"{f' (la prima: {primo_errore})' if primo_errore else ''}; in tutto {usate} usate su {len(oss)}, "
          f"modello stimato su {int(m.valido.sum())} pixel su {P}", flush=True)
    return m, oss, errori, len(voci)


def misura_sensore(sito, sigla, g, precedenti, da_capo):
    """Un satellite con piu' del 5% di scene illeggibili si rifa' una volta con un token nuovo; se fallisce ancora, il
    sito fallisce e lo stato non si salva, cosi' il giro dopo lo rifa' (29/11: TUSAŞ, 516 scene Landsat su 516 perse)."""
    for tentativo in (1, 2):
        m, oss, errori, n = _misura_una_volta(sito, sigla, g, precedenti, da_capo)
        if errori <= 0.05 * max(n, 1):
            STATO.mkdir(parents=True, exist_ok=True)
            m.salva(STATO / f"{sito['id']}_{sigla}.npz")
            return m, oss, errori
        _gettoni.pop(SENSORI[sigla]["coll"], None)
        if tentativo == 1:
            print(f"  {sigla}: {errori} scene illeggibili su {n}, riprovo fra 30 s", flush=True)
            time.sleep(30)
    raise RuntimeError(f"{sigla}: {errori} scene illeggibili su {n} anche al secondo tentativo")


# ---------------------------------------------------------------- fusione e uscite

RAMPA = [(0.0, (122, 18, 82)), (0.33, (231, 76, 60)), (0.66, (253, 174, 97)), (1.0, (255, 236, 160))]   # 2019 scuro, oggi chiaro: deve coincidere con app.js


def colore(f):
    for (a, ca), (b, cb) in zip(RAMPA, RAMPA[1:]):
        if f <= b:
            u = (f - a) / (b - a)
            return tuple(int(ca[i] + u * (cb[i] - ca[i])) for i in range(3))
    return RAMPA[-1][1]


def fondi(modelli, n):
    ott = [modelli[s].cambio for s in ("S2", "LS") if s in modelli]
    d_ott = np.zeros(n * n, np.int32)
    for c in ott:
        d_ott = np.where((c > 0) & ((d_ott == 0) | (c < d_ott)), c, d_ott)
    d_sar = modelli["S1"].cambio if "S1" in modelli else np.zeros(n * n, np.int32)
    primo = np.where((d_ott > 0) & ((d_sar == 0) | (d_ott <= d_sar)), d_ott, d_sar)
    due = (d_ott > 0) & (d_sar > 0)
    return d_ott, d_sar, primo, due


def immagine(primo, due, n, f, oggi):
    g0, g1 = (FINE_BASE - GIORNO0).days, (oggi - GIORNO0).days
    rgba = np.zeros((n * n, 4), np.uint8)
    for i in np.flatnonzero(primo):
        rgba[i, :3] = colore(min(max((primo[i] - g0) / (g1 - g0), 0), 1))
        rgba[i, 3] = 235 if due[i] else 120
    Image.fromarray(rgba.reshape(n, n, 4), "RGBA").save(f, optimize=True)


def maschera(g, poligono):
    """Pixel della griglia dentro il poligono OSM del cantiere (E.8); senza poligono, tutto il riquadro."""
    n = g["n"]
    if not poligono:
        return np.ones(n * n, bool)
    from PIL import ImageDraw
    T = g["T"]
    img = Image.new("1", (n, n), 0)
    disegno = ImageDraw.Draw(img)
    gj = poligono["geojson"]
    for poli in (gj["coordinates"] if gj["type"] == "MultiPolygon" else [gj["coordinates"]]):
        for i, anello in enumerate(poli):
            punti = [((lon - T.c) / T.a, (lat - T.f) / T.e) for lon, lat in anello]
            disegno.polygon(punti, fill=0 if i else 1)    # il primo anello e' il bordo, gli altri sono buchi
    return np.array(img, bool).ravel()


def ha_sensori(modelli, dentro):
    return {k: round(int(((m.cambio > 0) & dentro).sum()) * HA_PX, 2) for k, m in modelli.items()}


def sintesi(sito, g, d_ott, d_sar, primo, due, oggi, oss, modelli):
    dentro = maschera(g, sito.get("poligono"))
    d_ott, d_sar, primo, due = d_ott[dentro], d_sar[dentro], primo[dentro], due[dentro]
    # inizio = giorno del 10% degli ettari confermati da ottico e radar, meta' = del 50%; servono almeno 1 ha confermato.
    # Tarato il 29/11: la soglia fissa dell'1% del riquadro anticipava Giga Texas di un anno (le cave vicine).
    conf = np.sort(primo[due])
    def quantile(q):
        if len(conf) < int(round(1 / HA_PX)):
            return None
        return (GIORNO0 + dt.timedelta(days=int(conf[int(q * (len(conf) - 1))]))).isoformat()
    # un cambiamento si conferma solo dopo `finestra` giorni: la lettura del presente e' l'allerta dopo l'ultimo
    # passaggio, letta dallo stato per pixel (candidati con almeno 3 passaggi, non ancora confermati) e dentro la maschera
    allerta = {}
    for sigla, m in modelli.items():
        usate = [o for o in oss if o[1] == sigla and o[4] is not None and o[3] > 0 and o[0] >= FINE_BASE.isoformat()]
        if usate:
            allerta[sigla] = {"data": usate[-1][0], "ha": round(int((m.vivi() & dentro).sum()) * HA_PX, 2)}
    g365 = (oggi - dt.timedelta(days=365) - GIORNO0).days
    mesi = []
    if (primo > 0).any():
        m = dt.date(FINE_BASE.year, 1, 1)
        while m <= oggi:
            fine = (dt.date(m.year + (m.month == 12), m.month % 12 + 1, 1) - GIORNO0).days
            mesi.append([m.isoformat()[:7], round(int(((primo > 0) & (primo < fine)).sum()) * HA_PX, 2),
                         round(int((due & (primo < fine)).sum()) * HA_PX, 2)])
            m = dt.date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    return {
        "ha_area": round(int(dentro.sum()) * HA_PX, 1),
        "misurato_su": (f"poligono OpenStreetMap {sito['poligono']['osm']}" if sito.get("poligono") else "riquadro"),
        "ha_cambiati": round(int((primo > 0).sum()) * HA_PX, 2),
        "ha_confermati": round(int(due.sum()) * HA_PX, 2),
        "ha_solo_ottico": round(int(((d_ott > 0) & ~due).sum()) * HA_PX, 2),
        "ha_solo_radar": round(int(((d_sar > 0) & ~due).sum()) * HA_PX, 2),
        "ha_ultimi_12_mesi": round(int((primo >= g365).sum()) * HA_PX, 2),
        "allerta": allerta,
        "ha_allerta": max((a["ha"] for k, a in allerta.items() if k in ("S2", "S1")), default=0.0),
        "inizio_misurato": quantile(0.1),
        "meta_misurata": quantile(0.5),
        "inizio_misurato_da": "10% degli ettari confermati da ottico e radar",
        "curva_mensile": mesi,
    }


def ricomponi(sito):
    """Rifa' mappa e sintesi dagli stati salvati, senza scaricare niente (per cambi di sintesi o di rampa)."""
    f_json = USCITA / "siti" / f"{sito['id']}.json"
    d = json.loads(f_json.read_text())
    g = griglia(sito["lat"], sito["lon"], sito["mezzo_lato_km"])
    modelli = {k: classe(k).carica(STATO / f"{sito['id']}_{k}.npz", SENSORI[k]) for k in SENSORI}
    oggi = dt.date.today()
    d_ott, d_sar, primo, due = fondi(modelli, g["n"])
    immagine(primo, due, g["n"], USCITA / "siti" / f"{sito['id']}.png", oggi)
    d.update({k: v for k, v in sito.items()})
    d["sintesi"] = sintesi(sito, g, d_ott, d_sar, primo, due, oggi, d["oss"], modelli)
    for k, v in ha_sensori(modelli, maschera(g, sito.get("poligono"))).items():
        d["sensori"][k]["ha_cambiati"] = v
    f_json.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    return d


def misura_sito(sito, da_capo=False, solo=None):
    """`solo`: i satelliti da misurare; gli altri si riprendono dallo stato e dalle osservazioni gia' scritte."""
    g = griglia(sito["lat"], sito["lon"], sito["mezzo_lato_km"])
    f_json = USCITA / "siti" / f"{sito['id']}.json"
    vecchio = json.loads(f_json.read_text()) if f_json.exists() else {}
    prec = vecchio.get("oss", [])
    print(f"{sito['id']}: griglia {g['n']}x{g['n']} a {RES:.0f} m", flush=True)
    modelli, oss, errori = {}, [], {}
    for sigla in SENSORI:
        if solo and sigla not in solo:
            m = classe(sigla).carica(STATO / f"{sito['id']}_{sigla}.npz", SENSORI[sigla])
            o = [x for x in prec if x[1] == sigla]
            e = vecchio.get("sensori", {}).get(sigla, {}).get("illeggibili_ultimo_giro", 0)
        else:
            m, o, e = misura_sensore(sito, sigla, g, [] if da_capo else [x for x in prec if x[1] == sigla], da_capo)
        modelli[sigla], errori[sigla] = m, e
        oss += o
    oss.sort(key=lambda o: (o[0], o[1]))
    oggi = dt.date.today()
    d_ott, d_sar, primo, due = fondi(modelli, g["n"])
    (USCITA / "siti").mkdir(parents=True, exist_ok=True)
    immagine(primo, due, g["n"], USCITA / "siti" / f"{sito['id']}.png", oggi)
    sensori = {}
    for sigla in SENSORI:
        mie = [o for o in oss if o[1] == sigla]
        usate = [o for o in mie if o[4] is not None]
        sensori[sigla] = {"passaggi": len(mie), "usati": len(usate), "illeggibili_ultimo_giro": errori[sigla],
                          "ultimo": mie[-1][0] if mie else None,
                          "ha_cambiati": ha_sensori({sigla: modelli[sigla]}, maschera(g, sito.get("poligono")))[sigla],
                          "pixel_col_modello": int(modelli[sigla].valido.sum())}
    W, S, E, N = g["bbox"]
    uscita = {**{k: v for k, v in sito.items()}, "metodo": METODO, "aggiornato": oggi.isoformat(),
              "riquadro": [round(W, 6), round(S, 6), round(E, 6), round(N, 6)], "pixel": g["n"],
              "sensori": sensori, "sintesi": sintesi(sito, g, d_ott, d_sar, primo, due, oggi, oss, modelli), "oss": oss}
    f_json.write_text(json.dumps(uscita, ensure_ascii=False, separators=(",", ":")))
    return uscita


def carica_siti():
    siti = []
    for f in sorted((RADICE / "ricerca").glob("*.json")) + [RADICE / "pipeline" / "controlli.json", RADICE / "pipeline" / "taratura.json"]:
        if f.exists():
            siti += json.loads(f.read_text())
    f_pol = RADICE / "pipeline" / "poligoni.json"
    poligoni = json.loads(f_pol.read_text()) if f_pol.exists() else {}
    visti = set()
    for s in siti:
        if s["id"] in poligoni:
            s["poligono"] = poligoni[s["id"]]
        assert s["id"] not in visti, f"id doppio: {s['id']}"
        visti.add(s["id"])
        assert -85 < s["lat"] < 85 and -180 <= s["lon"] <= 180 and 0.3 <= s["mezzo_lato_km"] <= 3, s["id"]
    return siti


def indice(siti):
    righe = []
    for s in siti:
        f = USCITA / "siti" / f"{s['id']}.json"
        if f.exists():
            d = json.loads(f.read_text())
            d.pop("oss")
            d["sintesi"].pop("curva_mensile")
            righe.append(d)
    (USCITA / "siti.json").write_text(json.dumps(righe, ensure_ascii=False, separators=(",", ":")))
    return len(righe)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--siti", help="id separati da virgola; senza, tutti")
    ap.add_argument("--da-capo", action="store_true", help="ignora lo stato e rifai dal 2017")
    ap.add_argument("--solo-sintesi", action="store_true", help="rifai mappe e sintesi dagli stati, senza scaricare")
    ap.add_argument("--sensori", help="misura solo questi satelliti (es. S1); gli altri dallo stato salvato")
    a = ap.parse_args()
    if a.solo_sintesi:
        fatti, saltati = [], []
        for s in carica_siti():
            if (a.siti and s["id"] not in a.siti.split(",")) or not (USCITA / "siti" / f"{s['id']}.json").exists():
                continue
            try:
                fatti.append(ricomponi(s)["id"])
            except Exception as e:                   # stati di una griglia diversa (coordinate cambiate) o a meta' giro
                saltati.append(f"{s['id']}: {e!r}"[:140])
        print(f"ricomposti {len(fatti)}, saltati {len(saltati)}: {saltati}; indice: {indice(carica_siti())} siti")
        sys.exit(0)
    tutti = carica_siti()
    scelti = [s for s in tutti if not a.siti or s["id"] in a.siti.split(",")]
    falliti = []
    for s in scelti:
        try:
            r = misura_sito(s, a.da_capo, a.sensori.split(",") if a.sensori else None)
            x = r["sintesi"]
            print(f"  => cambiati {x['ha_cambiati']} ha su {x['ha_area']}, confermati {x['ha_confermati']}, "
                  f"inizio misurato {x['inizio_misurato']} ({x['inizio_misurato_da']}), dichiarato "
                  f"{s.get('inizio_lavori', '')}", flush=True)
        except Exception as e:
            falliti.append(s["id"])
            print(f"  !! {s['id']} fallito: {e!r}", flush=True)
    print(f"indice: {indice(tutti)} siti; falliti {len(falliti)}: {falliti}")
    sys.exit(1 if falliti else 0)
