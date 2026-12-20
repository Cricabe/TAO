#!/bin/bash
cd /tmp/claude-0/s/253074704009/scratchpad/holders
PIN=$1; shift
for a in "$@"; do
  if [ -f hist/$a.summary.json ] && grep -q "\"pin_block\": $PIN" hist/$a.summary.json && grep -q taomarketcap hist/$a.summary.json; then continue; fi
  echo "START $a $(date -u +%T)" >> run2.log
  ./venv/bin/python scripts/history.py $a $PWD/hist $PIN --max-changes 8000 --no-decode > /dev/null 2>> run2.log
  if grep -q '"complete": true' hist/$a.summary.json; then ./venv/bin/python scripts/decode_tmc.py $a $PWD/hist $PIN >> run2.log 2>&1; fi
  echo "END $a $(date -u +%T)" >> run2.log
done
echo ALLDONE >> run2.log
