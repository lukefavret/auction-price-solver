#!/bin/sh
# Clone the three comparison repos at the commits the 2026-12-11 benchmark used.
# Usage: sh tools/solver_comparison/fetch_inputs.sh [dir]   (default ~/.cache/solver_comparison)
set -e
DIR=${1:-${INPUTS:-$HOME/.cache/solver_comparison}}
mkdir -p "$DIR"
get() { # name url commit
  if [ ! -d "$DIR/$1/.git" ]; then git clone -q "$2" "$DIR/$1"; fi
  git -C "$DIR/$1" fetch -q origin && git -C "$DIR/$1" checkout -q "$3"
  echo "$1 at $(git -C "$DIR/$1" rev-parse --short HEAD)"
}
get nerou2 https://github.com/Nerou2/auction-price-solver 06f729c
get zzz-auction https://github.com/Wuwang777/zzz-auction e2a8569
get zzz-gavel https://github.com/JohnathanT55/zzz-gavel 738748f
