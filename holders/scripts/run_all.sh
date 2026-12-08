#!/bin/bash
# Reconstruct history for each top holder, one at a time (polite to the public nodes).
cd /tmp/claude-0/s/253074704009/scratchpad/holders
PIN=9675844
for A in "$@"; do
  if [ -f "hist/$A.summary.json" ]; then echo "SKIP $A (done)"; continue; fi
  echo "START $A $(date -u +%H:%M:%S)"
  ./venv/bin/python scripts/history.py "$A" /tmp/claude-0/s/253074704009/scratchpad/holders/hist $PIN --max-changes 8000 2>&1 | grep -v "Substrate Request Exception" | tail -3
  echo "END $A $(date -u +%H:%M:%S) rc=$?"
done
echo ALL_DONE
