#!/bin/zsh
# G.1 – alle 07:15 e alle 19:15: passaggi nuovi dei tre satelliti per tutti i siti, poi pubblicazione. Codice, nessun modello.
set -uo pipefail
R=/Volumes/Samsung/Progetti/osservatorio-cantieri
[[ -d $R/.venv ]] || { echo "$(date '+%F %T') Samsung staccato: giro saltato"; exit 0; }
cd $R
mkdir -p log
L=log/giro-$(date +%F).log
echo "$(date '+%F %T') inizio" >> $L
.venv/bin/python pipeline/osserva.py >> $L 2>&1
esito=$?
echo "$(date '+%F %T') misura finita, uscita $esito" >> $L
.venv/bin/python pipeline/inventario.py >> $L 2>&1 || echo "$(date '+%F %T') inventario: ci sono siti da rifare (sopra)" >> $L
# E.9: riprese sotto il metro, solo le versioni Wayback nuove (una al mese) e NAIP
.venv/bin/python pipeline/riprese_metro.py >> $L 2>&1 || echo "$(date '+%F %T') riprese sotto il metro: qualche versione senza risposta, si richiede domani" >> $L
pipeline/pubblica.sh >> $L 2>&1 && echo "$(date '+%F %T') pubblicato" >> $L
exit $esito
