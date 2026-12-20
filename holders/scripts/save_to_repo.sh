#!/bin/bash
# Copy scripts, raw data and the generated report into the repo's holders/ directory.
set -e
S=/tmp/claude-0/s/253074704009/scratchpad/holders; R=/home/user/TAO/holders
mkdir -p $R/scripts $R/datos/hist $R/datos/dl
cp $S/scripts/*.py $S/scripts/*.sh $R/scripts/
cp $S/ranking_top500.json $S/stake.tsv.prices.json $R/datos/
cp $S/dl/tmc_exchanges.json $S/dl/tmc_top25.json $R/datos/dl/
gzip -9 -c $S/accounts.tsv > $R/datos/accounts.tsv.gz
gzip -9 -c $S/stake.tsv > $R/datos/stake.tsv.gz
gzip -9 -c $S/stake.tsv.positions.jsonl > $R/datos/stake.positions.jsonl.gz
cp $S/hist/*.json $S/hist/*.jsonl $R/datos/hist/ 2>/dev/null || true
python3 $S/scripts/build_report.py $R $S/scan_accounts2.log "${REPORT_DATE:-$(date -u +%F)}"
