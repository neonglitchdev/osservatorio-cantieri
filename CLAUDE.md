# Osservatorio dei cantieri

Codifica delle aree: docs/CODIFICA.md (skill emadev)

- Pipeline: `.venv/bin/python pipeline/osserva.py [--siti a,b] [--da-capo]` (Planetary Computer, nessuna chiave).
- Autoprova: `.venv/bin/python pipeline/prova_osserva.py` (7 casi, 4 negativi). Taratura: `pipeline/calibra.py <cache>`.
- Giro quotidiano: launchd `it.francesco.osservatorio-cantieri` alle 07:15 e alle 19:15, `pipeline/giro_quotidiano.sh`, pubblica su gh-pages.
- Sito in linea: https://neonglitchdev.github.io/osservatorio-cantieri/
