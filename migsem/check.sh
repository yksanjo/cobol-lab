#!/bin/sh
# Build and run every migsem corpus case; compare stdout to expected_output.txt.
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
  got=$(cd "$d" && ./bin/case 2>&1)
  if [ "$got" = "$(cat "$d/expected_output.txt")" ]; then
    echo "PASS $d"
  else
    echo "FAIL $d"; echo "  got:  $got"; echo "  want: $(cat "$d/expected_output.txt")"; fail=1
  fi
done
exit $fail
