# Ten disposable database jobs on one Mac

In the [recorded run](results.json), ten jobs took a median of **7.0570 seconds** with one worker and **1.9151 seconds** with five. The ratio of those medians was **3.685×**, a **72.86%** reduction in elapsed batch time.

The Mac had an Apple M5 Pro, 48 GiB of memory and macOS 27.3. Hatchra 0.4.0 used Colima 0.10.3 with 4 virtual CPUs and 4 GiB of memory shared by five slots.

## Reproduce the run

Use a provisioned, idle Hatchra test engine with five slots and the default profile paths. Follow the [installation instructions](../README.md) first. Python 3.11+, the Docker CLI and Hatchra must be on your PATH. Reserve the engine for the entire run. Use an empty test profile with no containers or volumes.

To match the recorded cold start, begin with the disposable engine stopped. From the repository root, run the following commands on the Mac.

```sh
hatchra engine status
hatchra vm-status
python3 benchmarks/benchmark.py > my-results.json
```

Check that the script exited successfully before using the JSON. It prints the report before checking the final inventory. If the engine was already running, the warm-up measures a warm job. Check `engine_initially_running` before comparing runs.

## What the script measures

The [script](benchmark.py) times one warm-up job separately. In this sample it took **10.7104 seconds** including engine startup and the full database job. This single observation cannot isolate VM boot time.

Each job starts a fresh `hatchra exec --data` sandbox. It checks that a shared key name is absent in Redis, writes a unique marker, creates the same PostgreSQL table name, inserts 1,000 rows and verifies the row count and Redis marker. Any failed check aborts the run.

Five pairs of batches alternate which worker count runs first. Each batch measures wall time from thread pool creation through completion of all ten CLI calls. The 100 measured jobs exclude the warm-up. Both inventory snapshots, taken after warm-up and after the last batch, showed zero active jobs, queued jobs, reported orphans, containers and volumes. The script checks the Docker engine ID before counting containers and volumes and never prunes resources.

These results compare concurrency on one machine for one small workload. They do not measure individual job latency, sustained throughput, isolation against hostile code or performance relative to Docker Desktop.
