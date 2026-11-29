#!/usr/bin/env python3
"""Taratura per satellite sulle serie grezze salvate (OSSERVA_CACHE): controlli negativi e positivi, varianti di soglia.

Per ogni satellite e variante: quota del riquadro cambiata su ogni controllo, e per i positivi la data in cui il
cambiato raggiunge l'1% del riquadro, contro la data dichiarata. La scelta si scrive in SENSORI di osserva.py.
Uso: .venv/bin/python pipeline/calibra.py /Volumes/Samsung/tmp/osservatorio-taratura
"""
import datetime as dt
import itertools
import pathlib
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path.home() / ".claude" / "lib"))
from misura import scrivi_risultato  # noqa: E402
from osserva import FINE_BASE, GIORNO0, RADICE, SENSORI, Modello, carica_siti  # noqa: E402

CACHE = pathlib.Path(sys.argv[1])
VARIANTI = {
    "S2": [dict(rmse_min=r, quota=q) for r, q in itertools.product((0.03, 0.04, 0.05), (0.8, 0.9))],
    "LS": [dict(rmse_min=r, quota=q) for r, q in itertools.product((0.03, 0.04, 0.05), (0.8, 0.9))],
    "S1": [dict(rmse_min=r, quota=q) for r, q in itertools.product((1.5, 2.0, 2.5), (0.8, 0.9))],
}


def gira(lavoro):
    sid, sigla, var = lavoro
    d = np.load(CACHE / f"{sid}_{sigla}.npz")
    giorni, Y = d["giorni"], d["y"]
    m = Modello(Y.shape[2], Y.shape[1], {**SENSORI[sigla], **var})
    for g, y in zip(giorni, Y):
        giorno = GIORNO0 + dt.timedelta(days=int(g))
        if giorno < FINE_BASE:
            m.base(giorno, y.astype(np.float32))
        else:
            if not m.pronto:
                m.chiudi()
            m.controlla(giorno, y.astype(np.float32))
    c = m.cambio
    soglia = max(100, int(0.01 * c.size))
    s = np.sort(c[c > 0])
    inizio = (GIORNO0 + dt.timedelta(days=int(s[soglia - 1]))).isoformat() if len(s) >= soglia else None
    return sid, sigla, var, float((c > 0).mean()), inizio


if __name__ == "__main__":
    siti = {s["id"]: s for s in carica_siti() if s["settore"] == "controllo"}
    lavori = [(sid, k, v) for sid in siti for k, vs in VARIANTI.items() for v in vs if (CACHE / f"{sid}_{k}.npz").exists()]
    print(f"{len(lavori)} giri su {len(siti)} controlli", flush=True)
    righe = []
    with ProcessPoolExecutor(3) as pool:
        for sid, k, var, quota, inizio in pool.map(gira, lavori):
            s = siti[sid]
            dich = s.get("inizio_lavori") or ""
            scarto = (dt.date.fromisoformat(inizio) - dt.date.fromisoformat(dich + "-15")).days if inizio and len(dich) == 7 else None
            righe.append({"sito": sid, "atteso": s["atteso"], "sensore": k, **var, "cambiato": quota, "inizio": inizio, "scarto_giorni": scarto})
    print(f"{'sensore':7s} {'variante':22s} " + " ".join(f"{sid[10:22]:>13s}" for sid in siti))
    for k, vs in VARIANTI.items():
        for v in vs:
            celle = []
            for sid in siti:
                r = next((x for x in righe if x["sito"] == sid and x["sensore"] == k and all(x[a] == b for a, b in v.items())), None)
                celle.append("—" if not r else f"{100 * r['cambiato']:5.1f}%{'' if r['scarto_giorni'] is None or r['atteso'] == 'fermo' else f' {r['scarto_giorni']:+d}g'}")
            print(f"{k:7s} {str(v):22s} " + " ".join(f"{c:>13s}" for c in celle))
    print("negativi:", [s for s in siti if siti[s]["atteso"] == "fermo"], "positivi:", [s for s in siti if siti[s]["atteso"] == "cambia"])
    print("risultato in", scrivi_risultato(RADICE / "pipeline" / "taratura", righe, "taratura"))
