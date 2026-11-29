#!/usr/bin/env python3
"""Autoprova del modello per pixel su serie sintetiche: deve dire si' al gradino e no a stagioni, nuvole sparse e
foschia. Quattro classi da 50 pixel: con troppi pochi pixel la quota di scena non ha senso statistico."""
import datetime as dt
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path.home() / ".claude" / "lib"))
from misura import autoprova  # noqa: E402
from osserva import FINE_BASE, GIORNO0, INIZIO, Modello, armoniche  # noqa: E402

rng = np.random.default_rng(7)
GRADINO = dt.date(2021, 6, 1)
FOSCHIA = INIZIO + dt.timedelta(days=5 * 377)   # una data della serie, nel 2022
N, B = 50, 2
STAGIONE, GRAD, NUVOLE, FERMO = (np.arange(4 * N) // N == i for i in range(4))


def serie():
    giorni = [INIZIO + dt.timedelta(days=d) for d in range(0, (dt.date(2024, 1, 1) - INIZIO).days, 5)]
    m = Modello(4 * N, B, {"chi2": 9.21, "rmse_min": 0.005, "finestra": 120, "quota": 0.8, "n_min": 6})
    m.scartate = []
    for n, g in enumerate(giorni):
        y = np.full((B, 4 * N), 0.2) + rng.normal(0, 0.01, (B, 4 * N))
        y[:, STAGIONE] += 0.15 * armoniche(g)[1]
        if g >= GRADINO:
            y[:, GRAD] += 0.25
        if g >= FINE_BASE and n % 7 == 0:
            y[:, NUVOLE] += 0.5          # un'osservazione su sette sporca, mai tre di fila
        if g == FOSCHIA:
            y += 0.5                     # foschia su tutta la scena: va scartata, non contata
        if g < FINE_BASE:
            m.base(g, y)
        else:
            if not m.pronto:
                m.chiudi()
            if m.controlla(g, y) is None:
                m.scartate.append(g)
    return m


m = serie()
date = np.array([GIORNO0 + dt.timedelta(days=int(c)) if c else None for c in m.cambio], dtype=object)
casi = [
    ("il gradino del 2021 e' un cambiamento in tutti i suoi pixel", "gradino", True),
    ("la data del gradino esce entro 10 giorni", "data", True),
    ("le stagioni non sono un cambiamento", STAGIONE, False),
    ("nuvole sparse non sono un cambiamento", NUVOLE, False),
    ("un pixel fermo non cambia", FERMO, False),
    ("la scena con la foschia e' scartata", "foschia", True),
    ("nessun'altra scena e' scartata", "altre", False),
]
def verifica(x):
    if isinstance(x, np.ndarray):
        return bool((m.cambio[x] > 0).any())
    return {"gradino": lambda: bool((m.cambio[GRAD] > 0).all()),
            "data": lambda: all(abs((d - GRADINO).days) <= 10 for d in date[GRAD]),
            "foschia": lambda: FOSCHIA in m.scartate,
            "altre": lambda: any(g != FOSCHIA for g in m.scartate)}[x]()
autoprova(casi, verifica, "modello armonico per pixel")
print(f"autoprova: 7 casi su 7, 4 negativi; gradino datato {min(date[GRAD])}..{max(date[GRAD])}, scartate {m.scartate}")


# ---- secondo tentativo dei satelliti con scene illeggibili (rete simulata, nessuna chiamata vera)
import tempfile  # noqa: E402
import osserva as o  # noqa: E402

o.STATO = pathlib.Path(tempfile.mkdtemp(prefix="prova-osserva-"))
o.time.sleep = lambda s: None
o.scegli = lambda sigla, voci, bbox: voci
o.cerca = lambda sigla, bbox, da: [{"id": f"s{i}", "properties": {"datetime": f"{2017 + i // 12}-{1 + i % 12:02d}-05T10:00:00Z"}}
                                   for i in range(30)]
G = {"n": 4, "bbox": (0, 0, 1, 1)}


def giro(guasti_per_tentativo):
    stato = {"tentativo": 0, "visti": set()}
    def finto(sigla, v, g):
        if v["id"] == "s0" and v["id"] in stato["visti"]:
            stato["tentativo"] += 1
        stato["visti"].add(v["id"])
        if stato["tentativo"] < guasti_per_tentativo:
            raise IOError("token scaduto")
        return 1.0, np.full((5, 16), 0.1, np.float32)
    o.osserva = finto
    try:
        o.misura_sensore({"id": f"prova{guasti_per_tentativo}"}, "S2", G, [], True)
        return "salvato" if (o.STATO / f"prova{guasti_per_tentativo}_S2.npz").exists() else "non salvato"
    except RuntimeError:
        return "fallito"


esiti = {k: giro(k) for k in (0, 1, 2)}
autoprova([
    ("satellite sano: salvato al primo giro", 0, True),
    ("guasto solo al primo tentativo: salvato al secondo", 1, True),
    ("guasto a entrambi i tentativi: il sito fallisce, stato non salvato", 2, False),
], lambda k: esiti[k] == "salvato", "secondo tentativo")
print(f"autoprova del secondo tentativo: 3 casi su 3, 1 negativo; esiti {esiti}")


# ---- radar per orbita: due geometrie, la regola «almeno due orbite» (ripristino delle funzioni vere dopo i finti)
import importlib  # noqa: E402
o = importlib.reload(o)
P1 = 4    # 0 gradino in entrambe le orbite, 1 gradino in una sola, 2 fermo con medie diverse per orbita, 3 fermo
par = {"chi2": 9.21, "rmse_min": 0.3, "finestra": 120, "quota": 0.9, "n_min": 6, "min_orbite": 2}


def radar(orbite_valide):
    m = o.PerOrbita(P1, 2, par)
    for n, g in enumerate(INIZIO + dt.timedelta(days=d) for d in range(0, (dt.date(2024, 1, 1) - INIZIO).days, 6)):
        orb = orbite_valide[n % len(orbite_valide)]
        y = np.full((2, P1), -12.0 if orb == "A" else -15.0) + rng.normal(0, 0.3, (2, P1))
        if g >= GRADINO:
            y[:, 0] += 6
            if orb == "A":
                y[:, 1] += 6
        if g < FINE_BASE:
            m.base(g, y, orb)
        else:
            if not m.pronto:
                m.chiudi()
            m.controlla(g, y, orb)
    return m.cambio


due, una = radar(["A", "B"]), radar(["A"])
autoprova([
    ("gradino visto da due orbite: cambiato", "due0", True),
    ("gradino visto da una sola orbita su due: non basta", "due1", False),
    ("pixel fermo con medie diverse per orbita: non cambiato", "due2", False),
    ("una sola orbita col modello: il gradino basta", "una0", True),
], lambda k: bool({"due": due, "una": una}[k[:-1]][int(k[-1])] > 0), "radar per orbita")
print("autoprova del radar per orbita: 4 casi su 4, 2 negativi")
