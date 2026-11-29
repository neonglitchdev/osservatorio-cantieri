# Osservatorio dei cantieri

Globo dei cantieri di difesa, aerospazio, data center AI, immobiliare e hospitality, misurati a ogni passaggio di
Sentinel-2 (10 m), Landsat 8/9 (30 m) e Sentinel-1 (radar, 10 m) dal 2017, con le scene del Planetary Computer.

- **In linea**: https://neonglitchdev.github.io/osservatorio-cantieri/
- **Metodo v2** (`pipeline/osserva.py`): modello armonico annuale per pixel sul 2017-2018; un passaggio è fuori soglia
  oltre il 99% statistico e una soglia fisica; il cambiamento è confermato se resta fuori soglia nel 90% dei passaggi dei
  120 giorni seguenti. Soglie tarate su tre luoghi fermi e due cantieri dalla data nota (`pipeline/calibra.py`).
- **Aggiornamento**: ogni mattina, `pipeline/giro_quotidiano.sh`.
- **Codifica delle aree**: `docs/CODIFICA.md`.

Immagini: Copernicus Sentinel-2 e Sentinel-1 (ESA), Landsat (USGS), via Microsoft Planetary Computer; mosaici annuali
Sentinel-2 cloudless di EOX IT Services (2016 CC BY 4.0, dal 2018 CC BY-NC-SA 4.0); nomi © OpenStreetMap.
