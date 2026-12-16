#!/usr/bin/env bash
# Tier A benchmark: upstream lattice-dogs/labrador on an AVX-512 Linux VM.
#
# This script does NOT benchmark the thesis joint statement
# (bilinear aggregate + Merkle-VC path + range).  It only measures the
# upstream Greyhound / Chihuahua / Dachshund + Labrador test programs.
# Read README.md before using the output in the thesis.
#
# Usage (on the cloud VM):
#   bash run_tier_a.sh
# Optional environment variables:
#   REPO_URL, LABRADOR_COMMIT, WORKDIR, OUTDIR, RUNS, CPU,
#   SKIP_APT=1, ALLOW_NO_AVX512=1, TESTS="test_greyhound test_chihuahua"
#
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/lattice-dogs/labrador.git}"
LABRADOR_COMMIT="${LABRADOR_COMMIT:-}"
WORKDIR="${WORKDIR:-$HOME/labrador-tier-a}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUTDIR="${OUTDIR:-$WORKDIR/results-$STAMP}"
RUNS="${RUNS:-5}"
CPU="${CPU:-0}"
SKIP_APT="${SKIP_APT:-0}"
ALLOW_NO_AVX512="${ALLOW_NO_AVX512:-0}"
TESTS="${TESTS:-test_greyhound test_chihuahua test_dachshund}"

log() { printf '[%s] %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

[[ "$(uname -s)" == "Linux" ]] || die "run this on a Linux x86_64 cloud VM"
[[ "$(uname -m)" == "x86_64" ]] || die "x86_64 is required"
[[ "$RUNS" =~ ^[1-9][0-9]*$ ]] || die "RUNS must be a positive integer"

if [[ "$SKIP_APT" != "1" ]]; then
  command -v apt-get >/dev/null 2>&1 || die "apt-get not found; install build-essential git time coreutils manually"
  SUDO=""
  if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then SUDO="sudo"; fi
  log "installing build dependencies"
  $SUDO apt-get update -y
  $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y \
    build-essential git time coreutils util-linux
fi

mkdir -p "$WORKDIR" "$OUTDIR"

if [[ ! -d "$WORKDIR/labrador/.git" ]]; then
  log "cloning $REPO_URL"
  rm -rf "$WORKDIR/labrador"
  git clone "$REPO_URL" "$WORKDIR/labrador"
fi
cd "$WORKDIR/labrador"
if [[ -n "$LABRADOR_COMMIT" ]]; then
  log "checking out pinned commit $LABRADOR_COMMIT"
  git fetch --all --tags
  git checkout "$LABRADOR_COMMIT"
fi
COMMIT="$(git rev-parse HEAD 2>/dev/null || echo unknown)"

{
  echo "date_utc=$(date -u +%FT%TZ)"
  echo "hostname=$(hostname)"
  echo "uname=$(uname -a)"
  echo "repo_url=$REPO_URL"
  echo "commit=$COMMIT"
  echo "runs=$RUNS"
  echo "cpu_pin=$CPU"
  echo "tests=$TESTS"
  echo "--- lscpu ---"
  lscpu || true
  echo "--- cpu flags ---"
  grep -m1 '^flags' /proc/cpuinfo || true
  echo "--- data.h parameters ---"
  grep -E '^#define[[:space:]]+(N|LOGQ)' data.h || true
  echo "--- gcc ---"
  gcc --version || true
  echo "--- make ---"
  make --version | head -n 1 || true
  echo "--- memory ---"
  free -h || true
  echo "--- nproc ---"
  nproc || true
} > "$OUTDIR/env.txt" 2>&1

FLAGS="$(grep -m1 '^flags' /proc/cpuinfo || true)"
if ! grep -q 'avx512f' <<<"$FLAGS"; then
  log "WARNING: avx512f is not visible in /proc/cpuinfo"
  if [[ "$ALLOW_NO_AVX512" != "1" ]]; then
    die "choose an AVX-512 instance, or set ALLOW_NO_AVX512=1 (build will probably fail)"
  fi
fi
for f in avx512vl avx512bw avx512dq vaes; do
  if ! grep -q "$f" <<<"$FLAGS"; then log "WARNING: CPU flag $f not visible"; fi
done

log "building: $TESTS"
make clean >/dev/null 2>&1 || true
make CC="${CC:-gcc}" $TESTS 2>&1 | tee "$OUTDIR/build.log"

for t in $TESTS; do
  [[ -x "./$t" ]] || die "build did not produce ./$t"
done

for t in $TESTS; do
  for i in $(seq 1 "$RUNS"); do
    base="$OUTDIR/${t}_run${i}"
    log "running $t run $i/$RUNS"
    set +e
    taskset -c "$CPU" /usr/bin/time -v -o "${base}.time" \
      timeout 1800 "./$t" > "${base}.log" 2> "${base}.err"
    rc=$?
    set -e
    printf 'exit_code=%s\n' "$rc" > "${base}.meta"
    if [[ $rc -ne 0 ]]; then log "WARNING: $t run $i exited with $rc"; fi
  done
done

sha256sum "$OUTDIR"/*.log "$OUTDIR"/*.err "$OUTDIR"/*.time > "$OUTDIR/SHA256SUMS" 2>/dev/null || true
tar -czf "$WORKDIR/tier_a_results.tar.gz" -C "$OUTDIR" .
log "done; results directory: $OUTDIR"
log "archive: $WORKDIR/tier_a_results.tar.gz"
log "next: python3 parse_tier_a.py \"$OUTDIR\" -o \"$OUTDIR/summary.json\""
