#!/usr/bin/env bash
# dev88: the model-free test of the checkpoint store behind --state-dir (portable C, a stub engine).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${REDLITE_BUILD_OUT:-$ROOT/.deps/redmetal}"
mkdir -p "$OUT"

if [[ "$(uname -s)" == "Darwin" ]]; then CC_CMD=(xcrun --sdk "${REDLITE_SDK:-macosx}" clang -mcpu="${REDLITE_MCPU:-native}"); else CC_CMD=("${CC:-cc}" -march=native); fi
"${CC_CMD[@]}" -O2 -std=c11 -D_FILE_OFFSET_BITS=64 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Wpedantic -I"$ROOT/native" \
  "$ROOT/native/redlite_native_statecache_offline_test.c" "$ROOT/native/redlite_native_statecache.c" -o "$OUT/redlite-statecache-offline-test"
"$OUT/redlite-statecache-offline-test"
echo "Built $OUT/redlite-statecache-offline-test"
