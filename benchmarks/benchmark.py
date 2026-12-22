"""Run with Python 3.11+ on a Mac provisioned with Hatchra 0.4.0.
Only uses disposable hatchra exec --data sandboxes. No persistent database needed.
Run on an idle test engine. The warm-up is excluded from all batch comparisons.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import statistics as stats
import subprocess
import time

N, ROUNDS = 10, 5
TEST = r"""
set -eu
test "$(redis-cli --raw EXISTS tutorial_key)" = 0
test "$(redis-cli --raw SET tutorial_key "$1" NX)" = OK
psql -Xq -v ON_ERROR_STOP=1 -c "CREATE TABLE tutorial_probe (id integer PRIMARY KEY, marker integer);
INSERT INTO tutorial_probe SELECT n, $1 FROM generate_series(1,1000) AS n;"
test "$(psql -XAtq -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM tutorial_probe WHERE marker = $1")" = 1000
test "$(redis-cli --raw GET tutorial_key)" = "$1"
printf '%s\n' "$1"
"""

def run(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=150).strip()

def job(i):
    marker = str(i)
    out = run("hatchra", "exec", "--data", "--", "sh", "-ec", TEST, "probe", marker)
    if out != marker:
        raise RuntimeError("unexpected result")

def inventory():
    slots = json.loads(run("hatchra", "vm-status"))
    gc = json.loads(run("hatchra", "gc"))
    state = json.loads(run("hatchra", "engine", "status"))
    if not state["running"]:
        raise RuntimeError("engine offline")
    base = Path.home()
    cmd = ["docker", "--config", str(base/".local/share/hatchra/docker"),
           "--host", "unix://" + str(base/".colima/hatchra/docker.sock")]
    env = {k:v for k,v in os.environ.items() if not k.startswith("DOCKER_")}
    def query(*args):
        return subprocess.check_output(cmd+list(args), env=env, text=True, timeout=15).strip()
    if query("info", "--format", "{{.ID}}") != state["id"]:
        raise RuntimeError("unexpected Docker engine")
    return dict(active=len(slots["active"]), queued=slots["queued"], orphans=len(gc["orphans"]),
                containers=len(query("ps", "-aq").splitlines()),
                volumes=len(query("volume", "ls", "-q").splitlines()))

def main():
    slots = json.loads(run("hatchra", "vm-status"))
    if slots["active"] or slots["queued"] or slots["limit"] != 5:
        raise SystemExit("Requires an idle, five-slot engine")
    report = {"version":run("hatchra","--version"), "jobs_per_batch": N, "pairs":ROUNDS,
              "engine_initially_running":json.loads(run("hatchra","engine","status"))["running"]}
    t = time.perf_counter()
    job(0)
    report["warmup_s"] = round(time.perf_counter()-t, 4)
    report["before"] = inventory()
    if any(report["before"].values()):
        raise SystemExit("Non-empty starting inventory. Nothing was pruned.")
    batches = []
    for r in range(ROUNDS):
        for width in ((1,5) if r%2 == 0 else (5,1)):
            offset = len(batches)*N+1
            t = time.perf_counter()
            with ThreadPoolExecutor(max_workers=width) as pool:
                list(pool.map(job,range(offset,offset+N)))
            batches.append(dict(pair=r+1,workers=width,seconds=round(time.perf_counter()-t,4)))
    report["batches"] = batches
    a,b = [stats.median(x["seconds"] for x in batches if x["workers"]==w) for w in (1,5)]
    report.update(completed=N*len(batches),serial_median_s=a,parallel_median_s=b,
                  speedup=round(a/b,3),time_saved_pct=round(100*(1-b/a),2),after=inventory())
    print(json.dumps(report,indent=2))
    if any(report["after"].values()):
        raise SystemExit("Nonempty final inventory. Check attribution before drawing conclusions.")

if __name__ == "__main__":
    main()
