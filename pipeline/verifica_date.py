#!/usr/bin/env python3
"""Verifica esterna: la data d'inizio misurata contro quella dichiarata dalle fonti, sito per sito.

Esiti: «coincide» entro 12 mesi; «prima» o «dopo» oltre 12 mesi; «nessun cambiamento» se la misura non supera la
soglia; «senza data» se le fonti non danno un mese o un anno. I controlli negativi devono dare «nessun cambiamento».
"""
import datetime as dt
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path.home() / ".claude" / "lib"))
from misura import autoprova, conta  # noqa: E402

RADICE = pathlib.Path(__file__).resolve().parent.parent


def esito(dichiarato, misurato, atteso=None):
    if atteso == "fermo":
        return "fermo, come atteso" if not misurato else "falso allarme"
    if not misurato:
        return "nessun cambiamento"
    if not dichiarato:
        return "senza data"
    d = dt.date.fromisoformat(dichiarato + ("-07-01" if len(dichiarato) == 4 else "-15"))
    mesi = (dt.date.fromisoformat(misurato) - d).days / 30.44
    tolleranza = 12 + (6 if len(dichiarato) == 4 else 0)      # un anno senza mese vale sei mesi di incertezza in piu'
    return "coincide" if abs(mesi) <= tolleranza else ("prima" if mesi < 0 else "dopo")


autoprova([
    ("Giga Berlin, stesso mese", ("2020-02", "2020-02-18"), True),
    ("misurato due anni prima", ("2025-03", "2023-01-10"), False),
    ("misurato due anni dopo", ("2019", "2022-01-01"), False),
    ("anno senza mese, 14 mesi dopo", ("2023", "2024-09-01"), True),
], lambda x: esito(*x) == "coincide", "verifica delle date")

if __name__ == "__main__":
    righe = []
    for f in sorted((RADICE / "sito" / "dati" / "siti").glob("*.json")):
        d = json.loads(f.read_text())
        x = d["sintesi"]
        e = esito(d.get("inizio_lavori", ""), x.get("inizio_misurato"), d.get("atteso"))
        righe.append((d["settore"], d["id"], d.get("inizio_lavori", ""), x.get("inizio_misurato"), x["ha_cambiati"],
                      x["ha_confermati"], x.get("ha_allerta"), e))
    for r in sorted(righe):
        print(f"{r[0]:11s} {r[1]:38s} dich {r[2] or '—':8s} mis {r[3] or '—':10s} cambiati {r[4]:7.1f} conf {r[5]:7.1f} allerta {r[6] if r[6] is not None else '—':>6} {r[7]}")
    cantieri = [r for r in righe if r[0] != "controllo"]
    con_data = [r for r in cantieri if r[7] in ("coincide", "prima", "dopo")]
    print(conta(sum(r[7] == "coincide" for r in con_data), len(con_data), "cantieri con l'inizio misurato entro 12 mesi da quello dichiarato", 10))
    print(conta(sum(r[7] == "nessun cambiamento" for r in cantieri), len(cantieri), "cantieri senza cambiamento oltre la soglia", 10))
    ctrl = [r for r in righe if r[0] == "controllo"]
    print("controlli:", ", ".join(f"{r[1]}: {r[7]}" for r in ctrl))
