#!/bin/sh
# What GnuCOBOL's own checks catch, with no scanner involved.
#
#   sh benchmark/compiler_checks.sh            # from the repo root
#
# 1. Compile-time: cobc -Wall on every benchmark and bank program.
# 2. Runtime: every bank binary built twice, once as usual and once with
#    -debug (all runtime exception checks on), then the single-record
#    attacks and the frozen ledger batches replayed against both.
#
# Work happens in a fresh folder under /tmp, so the repo is not touched.
# The report goes to stdout.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)

echo "# Compiler checks, $(cobc --version | head -1)"
echo
echo "## 1. cobc -Wall warnings"
for src in "$ROOT"/benchmark/*.cbl "$ROOT"/bank/*.cbl; do
  name=${src#"$ROOT"/}
  fmt=""
  # hello.cbl is free format; everything else is fixed format.
  head -1 "$src" | grep -q '^ ' || fmt="-free"
  out=$(cobc -Wall $fmt -fsyntax-only "$src" 2>&1)
  n=$(printf '%s\n' "$out" | grep -c 'warning' || true)
  echo
  echo "### $name: $n warning(s)"
  [ -n "$out" ] && printf '%s\n' "$out" | sed "s|$ROOT/||g"
done

echo
echo "## 2. Runtime checks (-debug) vs a normal build"
for mode in normal debug; do
  cp -R "$ROOT/bank" "$WORK/$mode"
  flag=""
  [ "$mode" = debug ] && flag="-debug"
  ( cd "$WORK/$mode" &&
    for src in BANK BANKFIX BANKTRUNC BANKTRUNCFIX BANKALLFIX BANKSAFE; do
      cobc -x $flag -o "$(echo "$src" | tr A-Z a-z)" "$src.cbl"
    done )
done

for bin in bank bankfix banktrunc banktruncfix bankallfix banksafe; do
  for mode in normal debug; do
    echo
    echo "### $bin, $mode build: single-record attacks"
    ( cd "$WORK/$mode" && python3 attacker.py --binary "./$bin" 2>&1 | tail -8 )
    echo
    echo "### $bin, $mode build: frozen ledger batches"
    ( cd "$WORK/$mode" && python3 ledger_replay.py --binary "./$bin" 2>&1 | tail -6 )
  done
done
echo
echo "Work folder: $WORK"
