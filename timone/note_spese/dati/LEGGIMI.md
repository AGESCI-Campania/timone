# Comuni italiani

`comuni_italiani.csv`: 7893 comuni con codice ISTAT, nome, provincia, regione e centro geografico.

- Fonte: ISTAT, licenza IODL 2.0. Codici e nomi dall'[elenco dei comuni](https://www.istat.it/storage/codici-unita-amministrative/Elenco-comuni-italiani.xlsx);
  coordinate calcolate sui [confini amministrativi al 1° gennaio 2026](https://www.istat.it/storage/cartografia/confini_amministrativi/generalizzati/2026/Limiti01012026_g.zip).
- Il file è quello preparato per `segreteria-hirpinia` (commit `bcd83fe`). Confrontato il 30/12/2026 con
  l'elenco ISTAT aggiornato al 21/02/2026: stessi codici, tranne **Castegnero Nanto** (024129), nato da una
  fusione e assente dai confini di gennaio. Non è nel file: le coordinate non si inventano.
- Per aggiornarlo si sostituisce il CSV e si esegue `manage.py dati_iniziali`: aggiunge i comuni nuovi e
  lascia quelli già usati nelle note.
