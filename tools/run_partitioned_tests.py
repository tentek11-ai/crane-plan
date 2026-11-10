"""Run every top-level pytest file once in a bounded fresh process.

The manifest is the sorted repository inventory at process start.  The runner
rejects duplicate or missing paths before execution and writes a machine-readable
summary plus one complete log per file.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def _run_one(root: Path, path: Path, log_dir: Path, timeout_s: int) -> dict[str, object]:
    started = time.monotonic()
    command = [sys.executable, "-m", "pytest", path.as_posix(), "-q"]
    child_env = os.environ.copy()
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    partition_temp = log_dir / "tmp" / path.stem
    partition_temp.mkdir(parents=True, exist_ok=False)
    child_env["TEMP"] = str(partition_temp)
    child_env["TMP"] = str(partition_temp)
    try:
        result = subprocess.run(
            command,
            cwd=root,
            env=child_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
        return_code = result.returncode
        output = result.stdout + result.stderr
        timed_out = False
    except subprocess.TimeoutExpired as error:
        return_code = 124
        output = (error.stdout or "") + (error.stderr or "")
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        output += f"\nTIMEOUT after {timeout_s}s\n"
        timed_out = True
    duration = round(time.monotonic() - started, 3)
    log_path = log_dir / f"{path.stem}.log"
    log_path.write_text(output, encoding="utf-8")
    return {
        "path": path.as_posix(),
        "return_code": return_code,
        "timed_out": timed_out,
        "duration_s": duration,
        "log": log_path.as_posix(),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--logs", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    inventory = sorted((root / "06_tests").glob("test_*.py"))
    manifest = [path.relative_to(root) for path in inventory]
    if not manifest or len(manifest) != len(set(manifest)):
        raise SystemExit("partition manifest is empty or contains duplicates")
    discovered = {path.relative_to(root) for path in (root / "06_tests").glob("test_*.py")}
    if set(manifest) != discovered:
        raise SystemExit("partition manifest has omissions or unexpected paths")
    log_dir = args.logs.resolve()
    log_dir.mkdir(parents=True, exist_ok=False)
    (log_dir / "manifest.json").write_text(
        json.dumps([path.as_posix() for path in manifest], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    started = time.monotonic()
    records = []
    isolated = [path for path in manifest if path.name == "test_full_pprk_end_to_end.py"]
    parallel = [path for path in manifest if path not in isolated]
    for path in isolated:
        record = _run_one(root, path, log_dir, args.timeout)
        records.append(record)
        print(f"{record['return_code']:>3} {record['duration_s']:>8}s {record['path']}", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(_run_one, root, path, log_dir, args.timeout): path
            for path in parallel
        }
        for future in as_completed(futures):
            record = future.result()
            records.append(record)
            print(f"{record['return_code']:>3} {record['duration_s']:>8}s {record['path']}", flush=True)
    records.sort(key=lambda item: item["path"])
    summary = {
        "schema": 1,
        "python": sys.executable,
        "partition_count": len(records),
        "unique_partition_count": len({item["path"] for item in records}),
        "timeout_s": args.timeout,
        "workers": max(1, args.workers),
        "duration_s": round(time.monotonic() - started, 3),
        "passed": sum(item["return_code"] == 0 for item in records),
        "failed": sum(item["return_code"] != 0 for item in records),
        "partitions": records,
    }
    (log_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps({key: summary[key] for key in (
        "partition_count", "unique_partition_count", "duration_s", "passed", "failed"
    )}))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
