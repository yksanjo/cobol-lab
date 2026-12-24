#!/bin/sh
# Build and run every migsem corpus case; compare stdout to expected_output.txt.
# If the case has naive.py (a plausible line-by-line translation), it must
# print something different, or the case no longer shows its hazard.
# Usage: sh migsem/check.sh        (from anywhere)
cd "$(dirname "$0")/corpus" || exit 2
fail=0
for d in */; do
  d=${d%/}
  src=$(ls "$d"/*.cbl | head -1)
  mkdir -p "$d/bin"
  if ! cobc -x -o "$d/bin/case" "$src" 2>"$d/bin/cobc.err"; then
    echo "FAIL $d (compile)"; cat "$d/bin/cobc.err"; fail=1; continue
  fi
  # compare stdout only; stderr (runtime warnings) goes to bin/stderr
  want=$(cat "$d/expected_output.txt")
  got=$(cd "$d" && ./bin/case 2>bin/stderr)
  if [ "$got" != "$want" ]; then
    echo "FAIL $d"; echo "  got:  $got"; echo "  want: $want"; fail=1; continue
  fi
  if [ -f "$d/naive.py" ]; then
    naive=$(cd "$d" && python3 -I naive.py 2>/dev/null)
    if [ "$naive" = "$want" ]; then
      echo "FAIL $d (naive.py agrees with COBOL: hazard not shown)"; fail=1; continue
    fi
    echo "PASS $d  (naive translation differs)"
  else
    echo "PASS $d"
  fi
done
exit $fail
