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
