# Notas para retomar

Estado al guardar: ver `git log`. El informe es `README.md` (lo genera `scripts/build_report.py`).

- Bloque fijado actual: 9762032 (2026-12-20). Foto anterior: 9675844 (2026-12-08), en el historial de git (commit e992806). Datos crudos en `datos/`.
- Para actualizar: elegir bloque finalizado; `scan_accounts.py accounts.tsv <bloque>`, `scan_stake.py <bloque> stake.tsv`, `rank.py`; luego `run2.sh <bloque> <10 direcciones>` (reusa cachés y bloques ya decodificados) y `REPORT_DATE=AAAA-MM-DD save_to_repo.sh`.
- `datos/hist/<dir>.cache.json`: saldos leídos de la cadena (reanudable). `*.ledger.jsonl`: historial. `*.summary.json`: chequeos.
- Para completar o rehacer una billetera (los scripts usan rutas de trabajo fijas; ajustar `scripts/run2.sh` y `save_to_repo.sh`):
  1. `python scripts/history.py <dir> <carpeta_hist> <bloque> --max-changes 8000 --no-decode` (bisección contra nodos archivo; necesita `lib.py`)
  2. `python scripts/decode_tmc.py <dir> <carpeta_hist> <bloque>` (eventos vía API pública de taomarketcap)
  3. `python scripts/build_report.py <carpeta holders del repo> <log del escaneo de cuentas> <fecha>`
- Pendiente: verificación independiente del ranking y de las etiquetas (los agentes fallaron por límite de uso).
- Billetera (`taowallet/`): completa; nunca se envió una transacción real con fondos.
