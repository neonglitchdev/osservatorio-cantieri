# Osservatorio dei cantieri – Codifica delle aree
Versione 1.3 del 29/11/2026. Fonti: codice del repository (sito/index.html, sito/app.js, pipeline/osserva.py, pipeline/poligoni.py, pipeline/riprese_metro.py), richieste di Francesco del 29/11/2026 (l'ultima: «immagini aggiornate costantemente e a non più di un metro dal suolo»).

| Codice | Macro-sezione | Che cosa comprende (pagine di oggi) | Dettaglio in questa versione |
|---|---|---|---|
| A | Globo | Globo CesiumJS, mosaici, scene, confronto | Sì |
| B | Elenco dei cantieri | Filtri, ricerca, ordinamento, righe | Sì |
| C | Scheda del cantiere | Letture, grafico, passaggi, fonti, metodo | Sì |
| D | Linea del tempo | Corsie dei satelliti, intervallo, lati A/B | Sì |
| E | Pipeline di misura | Ricerca, lettura, modello, soglie, fusione, stato | Sì |
| F | Elenco dei siti | Ricerca per settore, controlli, candidati | Sì |
| G | Giro quotidiano e pubblicazione | launchd, gh-pages | Sì |
| M | Regole trasversali | Telefono, tastiera, licenze, prove | Sì |
| Z | Cassetto delle idee | Idee rimandate | Sì |

## A – Globo (/, sito/index.html #globo, sito/app.js avviaGlobo)
- **A.1** – Mosaico annuale Sentinel-2 cloudless di EOX: 2016 e 2018-2025 (il 2017 di EOX è vuoto).
- **A.2** – Segnaposti dei cantieri: colore e forma per settore, nome sotto i 2.600 km.
- **A.3** – Riquadro del cantiere e mappa del cambiamento: PNG per sito, rampa 2019→oggi, pieno se ottico e radar, tenue se un solo satellite.
- **A.4** – Scena del passaggio scelto dal tiler del Planetary Computer (S2, Landsat, S1), limitata a 2,5 riquadri attorno al cantiere.
- **A.5** – Confronto diviso A/B con divisore trascinabile e da tastiera.
- **A.6** – Lettura delle scene in alto a destra e crediti delle fonti.
- **A.7** – Alta risoluzione d'archivio (Esri World Imagery Wayback, 199 versioni dal 2014) nel confronto A/B: solo da guardare, non entra nelle misure.
  - **A.7.1** – Per ogni lato, l'ultima ripresa sotto il metro fatta entro il giorno della scena (E.9), con la data vera di ripresa, la risoluzione, la fonte e lo scarto dalla scena; non più la versione per data di pubblicazione.
  - **A.7.2** – Riprese NAIP (USDA, 0,3-1 m, Stati Uniti) dal tiler del Planetary Computer.
  - **A.7.3** – Ortofoto regionali aperte via WMS dove sono più recenti o più fini di Esri: Bassa Sassonia (LGLN, 20 cm, CC BY 4.0), Renania Settentrionale-Vestfalia (Geobasis NRW, 10 cm, dl-de/zero-2.0) e Queensland (QSIP, data del volo dalle impronte dell'ImageServer). Norge i bilder escluso: chiede l'autenticazione.
- **A.8** – Quota minima della telecamera: 1.200 m con i satelliti, 300 m con l'alta risoluzione (un pixel dello schermo ~0,24 m).

## B – Elenco dei cantieri (#vista-elenco)
- **B.1** – Filtri per settore con conteggio.
- **B.2** – Ricerca per nome, luogo, paese, committente.
- **B.3** – Ordinamento: più attivi adesso, ettari, inizio misurato, nome.
- **B.4** – Riga: nome, luogo, ettari cambiati, ettari in allerta.
- **B.5** – Stato vuoto e stato di errore.

## C – Scheda del cantiere (#vista-scheda)
- **C.1** – Intestazione: settore, nome, luogo, committente, che cosa si costruisce.
- **C.2** – Letture: cambiati dal 2019, confermati da ottico e radar, in allerta adesso, inizio misurato contro dichiarato.
- **C.3** – Grafico mensile cumulato degli ettari cambiati.
- **C.4** – Tabella dei passaggi per satellite.
- **C.5** – Perché conta, fonti, verifica delle coordinate, nota dei candidati.
- **C.6** – Nota di metodo.
- **C.7** – Esito dei controlli del metodo (negativi e positivi).
- **C.8** – Immagini sotto il metro: quante riprese, la data e l'età dell'ultima, risoluzione e fonte (E.9).

## D – Linea del tempo (#tempo, #linea)
- **D.1** – Corsie S2, LS, S1: passaggi usati e nuvolosi, fascia del riferimento 2017-2018.
- **D.2** – Intervallo: dal 2017, 12 mesi, 90 giorni.
- **D.3** – Scelta del passaggio: clic, frecce, lati A e B.
- **D.4** – Interruttori: confronto, mappa del cambiamento.
- **D.5** – Legenda della rampa.

## E – Pipeline di misura (pipeline/osserva.py)
- **E.1** – Ricerca STAC sul Planetary Computer e una scena per passaggio (la più coprente).
- **E.2** – Lettura su griglia comune di 10 m; maschere SCL e QA_PIXEL; offset della baseline 04.00; speckle del radar.
- **E.3** – Modello armonico annuale per pixel sul 2017-2018.
- **E.4** – Soglia statistica e fisica, persistenza (finestra 120 giorni, quota 90%), salto di scena; radar con un modello per orbita relativa e conferma in almeno due orbite.
- **E.5** – Fusione ottico/radar, immagine del cambiamento, sintesi (inizio misurato, allerta, curva mensile).
- **E.6** – Stato incrementale in pipeline/stato.
- **E.7** – Taratura (pipeline/calibra.py), autoprova (pipeline/prova_osserva.py) e verifica delle date (pipeline/verifica_date.py).
- **E.8** – Poligoni OpenStreetMap dei cantieri (pipeline/poligoni.py per nome, pipeline/poligoni_contenitori.py per l'area che contiene il centro, pipeline/poligoni.json): le cifre si contano dentro il poligono.
- **E.9** – Riprese sotto il metro di ogni sito (pipeline/riprese_metro.py): data vera di ripresa letta nei metadati Wayback al centro del sito, solo nelle versioni in cui la tessera cambia (servizio tilemap), più NAIP e le ortofoto regionali (ORTOFOTO); cache in pipeline/stato/metro, uscita in sito/dati/metro.

## F – Elenco dei siti (ricerca/*.json, pipeline/controlli.json, pipeline/taratura.json)
- **F.1** – Ricerca per settore: difesa, aerospazio, ai, immobiliare, hospitality.
- **F.2** – Controlli negativi (Firenze, Acropoli, Barolo) e positivi (Giga Berlin, Giga Texas).
- **F.3** – Candidati da OpenStreetMap, ammessi dalla misura (ricerca/candidati.json).

## G – Giro quotidiano e pubblicazione
- **G.1** – launchd it.francesco.osservatorio-cantieri alle 07:15 e alle 19:15 (dal 29/11: un distacco del disco non costa un giorno e le scene nuove arrivano prima), pipeline/giro_quotidiano.sh.
- **G.2** – pipeline/pubblica.sh: ramo gh-pages, GitHub Pages.

## M – Regole trasversali
- **M.1** – Uso da telefono: pannello come foglio in basso.
- **M.2** – Tastiera e accessibilità.
- **M.3** – Attribuzioni e licenze (EOX 2018+ CC BY-NC-SA 4.0, uso non commerciale).
- **M.4** – Prove prima del rilascio: autoprova, rubrica, sguardo, fotografie con le tessere caricate.

## Z – Cassetto delle idee
- **Z.1** – ritirato (era «Immagini d'archivio ad alta risoluzione (Esri Wayback)», realizzato come A.7 il 29/11/2026)
- **Z.2** – CCDC completo: nuovo modello dopo il cambiamento, per seguire le fasi successive del cantiere.
- **Z.3** – ritirato (era «Riquadro dal poligono OpenStreetMap», realizzato come E.8 il 29/11/2026)
- **Z.4** – Luci notturne (VIIRS) per l'accensione dei data center.

## Domande per codice
| Domanda | Codice |
|---|---|
