"""
plot_results.py - turn a run's SQLite log into graphs for the project report.

    python plot_results.py                    # newest database in logs/
    python plot_results.py logs/run_xxx.db    # a specific run
    python plot_results.py --no-show          # only save the PNGs

Creates next to the database:
    <run>_health.png    battery + Doctor's health score, one panel per drone
    <run>_summary.png   swarm state timeline, active drones, detection latency
"""
import argparse
import glob
import os
import sqlite3

import matplotlib.pyplot as plt

BLUE, ORANGE, GREY, TEXT = "#257de0", "#f47230", "#9c9c9c", "#333333"
STATE_ORDER = ["NORMAL", "WARNING", "RECONFIGURING", "RECOVERY_EVALUATION",
               "ERROR_CONTROL", "NO_SAFE_FORMATION"]

plt.rcParams.update({
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": GREY, "axes.labelcolor": TEXT, "xtick.color": TEXT, "ytick.color": TEXT,
    "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.8, "font.size": 9,
})


def latest_db():
    files = glob.glob(os.path.join("logs", "*.db"))
    if not files:
        raise SystemExit("No logs/*.db found - run main.py or run_headless.py first.")
    return max(files, key=os.path.getmtime)


def plot_health(conn, out_path):
    drones = [r[0] for r in conn.execute("SELECT DISTINCT drone FROM telemetry")]
    drones.sort(key=lambda d: int(d[1:]))
    faults = conn.execute("SELECT drone, fault, fault_t, detection_latency FROM metrics").fetchall()

    cols = 3
    rows = (len(drones) + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(12, 2.6 * rows), sharex=True, sharey=True)
    axes = axes.flatten() if hasattr(axes, "flatten") else [axes]
    for ax, drone in zip(axes, drones):
        data = conn.execute("SELECT t, battery, score FROM telemetry WHERE drone=? ORDER BY t", (drone,)).fetchall()
        t = [r[0] for r in data]
        ax.plot(t, [r[1] for r in data], color=BLUE, lw=2, label="Battery % (true)")
        ax.plot(t, [r[2] for r in data], color=ORANGE, lw=2, label="Health score (Doctor)")
        title = drone
        for d, fault, ft, lat in faults:
            if d != drone:
                continue
            ax.axvline(ft, color=GREY, ls="--", lw=1)
            if lat is not None:
                ax.axvline(ft + lat, color=TEXT, lw=1)
            title += f"  |  {fault}" + (f" (detected {lat:.1f}s)" if lat is not None else "")
        ax.set_title(title, loc="left", fontsize=9, color=TEXT)
        ax.set_ylim(0, 105)
    for ax in axes[len(drones):]:
        ax.set_visible(False)
    handles, labels = axes[0].get_legend_handles_labels()
    handles += [plt.Line2D([], [], color=GREY, ls="--"), plt.Line2D([], [], color=TEXT)]
    labels += ["fault injected", "failure confirmed"]
    fig.legend(handles, labels, loc="upper center", ncol=4, frameon=False)
    fig.supxlabel("Simulation time (s)")
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(out_path, dpi=130)
    return fig


def plot_summary(conn, out_path):
    swarm = conn.execute("SELECT t, state, active FROM swarm ORDER BY t").fetchall()
    metrics = conn.execute("SELECT drone, fault, first_warning_latency, detection_latency FROM metrics").fetchall()

    fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(10, 9), gridspec_kw={"height_ratios": [1.3, 1, 1.3]})

    t = [r[0] for r in swarm]
    a1.step(t, [STATE_ORDER.index(r[1]) for r in swarm], where="post", color=BLUE, lw=2)
    a1.set_yticks(range(len(STATE_ORDER)), STATE_ORDER)
    a1.set_title("Doctor's error-control state over time", loc="left")

    a2.step(t, [r[2] for r in swarm], where="post", color=BLUE, lw=2)
    a2.set_title("Drones active in the formation", loc="left")
    a2.set_xlabel("Simulation time (s)")
    a2.set_ylim(bottom=0)

    if metrics:
        names = [f"{r[0]} {r[1]}" for r in metrics]
        y = range(len(metrics))
        warn = [r[2] if r[2] is not None else 0 for r in metrics]
        det = [r[3] if r[3] is not None else 0 for r in metrics]
        a3.barh([i + 0.2 for i in y], warn, height=0.38, color=BLUE, label="first warning")
        a3.barh([i - 0.2 for i in y], det, height=0.38, color=ORANGE, label="failure confirmed")
        for i, r in enumerate(metrics):
            if r[3] is None:
                a3.text(0.2, i - 0.2, "not confirmed as failure", va="center", color=TEXT, fontsize=8)
        a3.set_yticks(list(y), names)
        a3.invert_yaxis()
        a3.legend(frameon=False, loc="lower right")
    a3.set_title("Detection latency per injected fault (s)", loc="left")
    a3.set_xlabel("seconds after the fault")

    fig.tight_layout()
    fig.savefig(out_path, dpi=130)
    return fig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("db", nargs="?", help="path to a run database (default: newest in logs/)")
    ap.add_argument("--no-show", action="store_true", help="save PNGs without opening windows")
    args = ap.parse_args()

    db = args.db or latest_db()
    conn = sqlite3.connect(db)
    base = os.path.splitext(db)[0]
    plot_health(conn, base + "_health.png")
    plot_summary(conn, base + "_summary.png")
    print(f"Saved {base}_health.png and {base}_summary.png")

    events = conn.execute("SELECT kind, COUNT(*) FROM events GROUP BY kind ORDER BY 2 DESC").fetchall()
    print("\nEvent counts:")
    for kind, n in events:
        print(f"  {kind:<20} {n}")
    if not args.no_show:
        plt.show()


if __name__ == "__main__":
    main()
