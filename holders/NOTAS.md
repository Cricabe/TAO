# Notas para retomar

Estado al guardar: ver `git log`. El informe es `README.md` (lo genera `scripts/build_report.py`).

- Bloque fijado: 9675844. Todos los datos crudos están en `datos/`.
- `datos/hist/<dir>.cache.json`: saldos leídos de la cadena (reanudable). `*.ledger.jsonl`: historial. `*.summary.json`: chequeos.
- Para completar o rehacer una billetera (los scripts usan rutas de trabajo fijas; ajustar `scripts/run2.sh` y `save_to_repo.sh`):
  1. `python scripts/history.py <dir> <carpeta_hist> 9675844 --max-changes 8000 --no-decode` (bisección contra nodos archivo; necesita `lib.py`)
  2. `python scripts/decode_tmc.py <dir> <carpeta_hist> 9675844` (eventos vía API pública de taomarketcap)
  3. `python scripts/build_report.py <carpeta holders del repo>`
- Pendiente: verificación independiente del ranking y de las etiquetas (los agentes fallaron por límite de uso); reintentar bloques con error de decodificación (`rows_with_decode_errors` en cada summary).
- Billetera (`taowallet/`): completa; nunca se envió una transacción real con fondos.
