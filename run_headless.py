"""
run_headless.py - run the simulation WITHOUT graphics, as fast as possible.

Use this for experiments: change something in core/algorithms.py or
config.py, run this, compare the numbers.

    python run_headless.py                 # scripted scenario from config.py
    python run_headless.py --random 300    # 300 s with random faults
    python run_headless.py --runs 10       # 10 runs with different seeds -> averages
"""
import argparse
import json
import time

import numpy as np

import config
from core.world import SwarmWorld

SHOW_EVENTS = {"FAULT_INJECTED", "ATTACK", "SECURITY", "FAILURE_DETECTED",
               "RECOVERY_COMPLETE", "SWARM_STATE", "STATUS_CHANGE"}


def single_run(seed, duration, scenario, verbose, run_name=None):
    config.RANDOM_SEED = seed
    world = SwarmWorld(config, run_name=run_name)
    world.run(duration, scenario)
    if verbose:
        world.logger.flush()
        for t, kind, drone, detail in world.logger.conn.execute("SELECT * FROM events ORDER BY rowid"):
            if kind in SHOW_EVENTS:
                print(f"{t:7.2f}  {kind:<18} {drone or '':<7} {detail}")
    summary = world.summary()
    path = world.logger.path
    world.close()
    return summary, path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--random", type=float, metavar="SECONDS",
                    help="ignore the scripted scenario, enable random faults for SECONDS")
    ap.add_argument("--runs", type=int, default=1, help="number of runs (different seeds)")
    args = ap.parse_args()

    if args.random:
        config.RANDOM_FAULTS_ENABLED = True
        duration, scenario = args.random, []
    else:
        duration, scenario = config.HEADLESS_DURATION, config.HEADLESS_SCENARIO

    results = []
    t0 = time.time()
    base_seed = config.RANDOM_SEED          # single_run() changes config.RANDOM_SEED
    for i in range(args.runs):
        seed = base_seed + i
        prefix = "random" if args.random else "scripted"
        summary, path = single_run(seed, duration, scenario, verbose=(args.runs == 1),
                                   run_name=f"{prefix}_seed{seed}")
        results.append(summary)
        print(f"\n--- run {i + 1}/{args.runs} (seed {seed}) -> {path}")
        print(json.dumps(summary, indent=2))

    if args.runs > 1:
        lat = [r["mean_detection_latency_s"] for r in results if r["mean_detection_latency_s"] is not None]
        print("\n=========== AVERAGE OVER RUNS ===========")
        print(f"mean detection latency : {np.mean(lat):.2f} s" if lat else "no detections")
        print(f"false alarms (SUSPECT) : {np.mean([r['false_alarms(SUSPECT)'] for r in results]):.2f}")
        print(f"false failures         : {np.mean([r['false_failures'] for r in results]):.2f}")
        print(f"drones still active    : {np.mean([r['active_drones'] for r in results]):.2f}")
    print(f"\nfinished in {time.time() - t0:.1f} s real time.  Plot a run with:  python plot_results.py")


if __name__ == "__main__":
    main()
