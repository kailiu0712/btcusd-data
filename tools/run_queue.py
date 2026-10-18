"""
Run a list of shell commands with bounded concurrency, in order.

    python tools/run_queue.py <queue.txt> [--jobs N]

Each line of the queue file is ``<name>\\t<command>``; output goes to
``logs/<name>.log``, and ``logs/queue_status.csv`` records start, end and exit
code of every job as it finishes.  Lines starting with # are ignored.  A job
whose ``--out`` directory already holds ``meta.json`` (a finished run) is
skipped, so running a queue again resumes it.
"""

from __future__ import annotations

import csv
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def finished(cmd: str) -> bool:
    words = shlex.split(cmd)
    return "--out" in words and (ROOT / words[words.index("--out") + 1] / "meta.json").exists()


def main(qfile: str, jobs: int) -> None:
    lines = [l.rstrip("\n") for l in Path(qfile).read_text(encoding="utf-8").splitlines()]
    todo = [l.split("\t", 1) for l in lines if l.strip() and not l.startswith("#")]
    todo = [(name, cmd) for name, cmd in todo if not finished(cmd)]
    print(f"{len(todo)} job(s) to run", flush=True)
    (ROOT / "logs").mkdir(exist_ok=True)
    status = ROOT / "logs" / "queue_status.csv"
    if not status.exists():
        status.write_text("name,start,end,exit_code,wall_s\n")
    running: list[tuple[str, subprocess.Popen, float, object]] = []
    while todo or running:
        while todo and len(running) < jobs:
            name, cmd = todo.pop(0)
            log = open(ROOT / "logs" / f"{name}.log", "w")
            p = subprocess.Popen(cmd, shell=True, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            running.append((name, p, time.time(), log))
        time.sleep(5)
        for item in list(running):
            name, p, t0, log = item
            if p.poll() is not None:
                log.close()
                with open(status, "a", newline="") as f:
                    csv.writer(f).writerow([name, time.strftime("%H:%M:%S", time.localtime(t0)),
                                            time.strftime("%H:%M:%S"), p.returncode,
                                            round(time.time() - t0)])
                running.remove(item)


if __name__ == "__main__":
    n = int(sys.argv[sys.argv.index("--jobs") + 1]) if "--jobs" in sys.argv else 6
    main(sys.argv[1], n)
