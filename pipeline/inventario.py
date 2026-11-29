#!/usr/bin/env python3
"""E.6: inventario dei siti — per ogni sito, OGNI satellite guasto (non solo l'ultimo: il 29/11 un inventario che
teneva un motivo per sito ha nascosto otto Landsat persi dietro i guasti del radar). Esce 1 se c'e' da rifare."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path.home() / ".claude" / "lib"))
from misura import autoprova, conta  # noqa: E402


def guasti(d):
    """Elenco dei problemi di una scheda: scene illeggibili oltre il 5% per ogni satellite."""
    out = []
    for k, x in d.get("sensori", {}).items():
        err = x.get("illeggibili_ultimo_giro", 0)
        n = x.get("passaggi", 0) + err
        if n and err > 0.05 * n:
            out.append(f"{k}: {err} scene illeggibili su {n}")
    return out


autoprova([
    ("due satelliti guasti: due problemi", {"sensori": {"S2": {"passaggi": 9, "illeggibili_ultimo_giro": 0},
                                                         "LS": {"passaggi": 0, "illeggibili_ultimo_giro": 300},
                                                         "S1": {"passaggi": 10, "illeggibili_ultimo_giro": 90}}}, True),
    ("un solo satellite guasto non basta per il caso a due", {"sensori": {"LS": {"passaggi": 0, "illeggibili_ultimo_giro": 300},
                                                                            "S1": {"passaggi": 500, "illeggibili_ultimo_giro": 1}}}, False),
    ("scheda sana: nessun problema", {"sensori": {"S2": {"passaggi": 900, "illeggibili_ultimo_giro": 3}}}, False),
], lambda d: len(guasti(d)) == 2, "inventario")

if __name__ == "__main__":
    from osserva import USCITA, carica_siti
    siti, problemi = carica_siti(), {}
    for s in siti:
        f = USCITA / "siti" / f"{s['id']}.json"
        try:
            g = guasti(json.loads(f.read_text()))
        except (OSError, ValueError) as e:
            g = [f"scheda mancante o illeggibile ({type(e).__name__})"]
        if g:
            problemi[s["id"]] = g
    for i, g in problemi.items():
        print(f"DA RIFARE {i}: " + "; ".join(g))
    print(conta(len(siti) - len(problemi), len(siti), "siti integri", 30))
    sys.exit(1 if problemi else 0)
