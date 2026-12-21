#!/bin/sh
# Download the zzzauctioncalc.com modules the benchmark uses into $1 (default ~/.cache/solver_comparison/zzzcalc).
# The site is unversioned; compare against zzzcalc/SITE_SHA256 to see whether it changed since the published run.
set -e
D=${1:-$HOME/.cache/solver_comparison/zzzcalc}
mkdir -p "$D/screen-share"
for f in catalog.json engine.mjs value-range.mjs screen-share/automatic.mjs screen-share/solver.mjs; do
  curl -sSf -m 60 "https://zzzauctioncalc.com/$f" -o "$D/$f"
done
(cd "$D" && sha256sum catalog.json engine.mjs value-range.mjs screen-share/automatic.mjs screen-share/solver.mjs)
