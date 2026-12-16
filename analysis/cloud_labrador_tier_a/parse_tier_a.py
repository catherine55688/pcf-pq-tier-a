#!/usr/bin/env python3
"""Parse Tier A upstream LaBRADOR/Greyhound benchmark logs.

Usage:
    python3 parse_tier_a.py <results_dir> [-o summary.json]

The output is deliberately labelled as upstream benchmark data, not as the
thesis joint statement (bilinear aggregate + Merkle-VC path + range).
Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import statistics
import sys
from pathlib import Path


def parse_elapsed(text: str):
    """Parse /usr/bin/time -v elapsed 'h:mm:ss' or 'm:ss' into seconds."""
    text = text.strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(text)
    except ValueError:
        return None


def parse_time_file(path: Path):
    out = {}
    if not path.exists():
        return out
    text = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    for line in text.splitlines():
        if "Elapsed (wall clock) time" in line:
            m = re.search(r"Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)\s*$", line)
            out["wall_s"] = parse_elapsed(m.group(1)) if m else None
        elif "User time (seconds)" in line:
            out["user_s"] = _to_float(line.split(":", 1)[1])
        elif "System time (seconds)" in line:
            out["sys_s"] = _to_float(line.split(":", 1)[1])
        elif "Maximum resident set size (kbytes)" in line:
            out["max_rss_kb"] = _to_int(line.split(":", 1)[1])
        elif "Percent of CPU this job got" in line:
            out["cpu_percent"] = _to_float(line.split(":", 1)[1].replace("%", ""))
    return out


def _to_float(s):
    try:
        return float(s.strip())
    except (ValueError, AttributeError):
        return None


def _to_int(s):
    try:
        return int(s.strip())
    except (ValueError, AttributeError):
        return None


def parse_log(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    proof = [float(x) for x in re.findall(r"^\s*Proof size:\s*([0-9.]+)\s*KB", text, re.M)]
    total = [float(x) for x in re.findall(r"^\s*Total proof size:\s*([0-9.]+)\s*KB", text, re.M)]
    witness = [float(x) for x in re.findall(r"^\s*Witness size:\s*([0-9.]+)\s*KB", text, re.M)]
    commit = [float(x) for x in re.findall(r"commit time:\s*([0-9.]+)s", text)]
    return {
        "proof_size_kb": proof,
        "proof_size_sum_kb": round(sum(proof), 2) if proof else None,
        "total_reported_kb": total[0] if total else None,
        "witness_size_kb": witness,
        "commit_time_s": commit,
    }


def parse_env(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff") if path.exists() else ""
    env = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith((" ", "\t")):
            k, v = line.split("=", 1)
            if k and re.match(r"^[A-Za-z0-9_.-]+$", k):
                env[k] = v
    m = re.search(r"^#define\s+N\s+(\d+)", text, re.M)
    q = re.search(r"^#define\s+LOGQ\s+(\d+)", text, re.M)
    model = re.search(r"^Model name:\s*(.+)$", text, re.M)
    flags = re.search(r"^flags\s*:\s*(.+)$", text, re.M)
    return {
        "raw_keys": env,
        "cpu_model": model.group(1).strip() if model else None,
        "cpu_flags_has_avx512f": bool(flags and "avx512f" in flags.group(1).split()),
        "upstream_N": int(m.group(1)) if m else None,
        "upstream_LOGQ": int(q.group(1)) if q else None,
    }


def stats(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0, "min": None, "median": None, "max": None}
    return {
        "n": len(vals),
        "min": round(min(vals), 4),
        "median": round(statistics.median(vals), 4),
        "max": round(max(vals), 4),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=None)
    args = ap.parse_args()

    root = args.results_dir
    if not root.is_dir():
        sys.exit(f"not a directory: {root}")

    env = parse_env(root / "env.txt")
    runs = []
    for log in sorted(root.glob("*_run*.log")):
        m = re.match(r"^(.*)_run(\d+)\.log$", log.name)
        if not m:
            continue
        test, run = m.group(1), int(m.group(2))
        base = root / f"{test}_run{run}"
        rec = {"test": test, "run": run}
        rec.update(parse_log(log))
        rec.update(parse_time_file(base.with_suffix(".time")))
        meta = base.with_suffix(".meta")
        if meta.exists():
            mm = re.search(r"exit_code=(\d+)", meta.read_text(encoding="utf-8", errors="replace"))
            rec["exit_code"] = int(mm.group(1)) if mm else None
        runs.append(rec)

    by_test = {}
    for test in sorted({r["test"] for r in runs}):
        rs = [r for r in runs if r["test"] == test]
        by_test[test] = {
            "runs": rs,
            "wall_ms": stats([(r.get("wall_s") or 0) * 1000 if r.get("wall_s") is not None else None for r in rs]),
            "proof_size_sum_kb": stats([r.get("proof_size_sum_kb") for r in rs]),
            "total_reported_kb": stats([r.get("total_reported_kb") for r in rs]),
            "commit_ms": stats([(r["commit_time_s"][0] * 1000) if r.get("commit_time_s") else None for r in rs]),
        }

    summary = {
        "scope": (
            "Tier A: upstream lattice-dogs/labrador benchmark on an AVX-512 VM. "
            "NOT the thesis joint statement (bilinear aggregate + Merkle-VC path + range)."
        ),
        "generated_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "environment": env,
        "parameters": {
            "upstream_N": env.get("upstream_N"),
            "upstream_LOGQ": env.get("upstream_LOGQ"),
            "note": "N/LOGQ are parsed from upstream data.h; they differ from the thesis parameters n=256, q=2^32-2^20+1, k=4, l=6.",
        },
        "tests": by_test,
        "caveats": [
            "test_greyhound's 'Proof size' comes from print_polcomprf_pp (Greyhound PCS), not necessarily a full wire-format LaBRADOR proof.",
            "test_chihuahua/test_dachshund print two 'Proof size' lines plus a 'Total proof size' that also includes the final witness; use proof_size_sum_kb and total_reported_kb separately.",
            "commit_ms is derived from the upstream '... commit time: Xs' line; for test_greyhound it is the Greyhound Pack commit time, not the full test wall time.",
            "Sizes are the upstream program's printed KB values, not independently serialized byte counts.",
            "Timing is single-thread, taskset-pinned, VM-dependent; report median/min/max and the environment.",
            "These results do not validate the thesis 40-80 KB LaBRADOR joint-proof estimate and cannot replace a measurement of the thesis R1CS relation.",
        ],
    }

    out = args.output or (root / "summary.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    for test, data in by_test.items():
        w = data["wall_ms"]
        p = data["proof_size_sum_kb"]
        t = data["total_reported_kb"]
        print(
            f"{test}: runs={len(data['runs'])} "
            f"wall_ms(median)={w['median']} proof_sum_kb(median)={p['median']} "
            f"total_reported_kb(median)={t['median']}"
        )


if __name__ == "__main__":
    main()
