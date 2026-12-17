"""
logger.py - saves every event and periodic health snapshots to SQLite.

One database file per run in logs/. Open it with plot_results.py, with
"DB Browser for SQLite", or with pandas:  pd.read_sql("select * from events", conn)
"""
import json
import os
import sqlite3
import time


class EventLogger:
    def __init__(self, log_dir="logs", run_name=None, settings=None):
        os.makedirs(log_dir, exist_ok=True)
        run_name = run_name or time.strftime("run_%Y%m%d_%H%M%S")
        self.path = os.path.join(log_dir, f"{run_name}.db")
        if os.path.exists(self.path):
            os.remove(self.path)
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript("""
            CREATE TABLE events    (t REAL, kind TEXT, drone TEXT, detail TEXT);
            CREATE TABLE telemetry (t REAL, drone TEXT, battery REAL, motor REAL,
                                    score REAL, status TEXT, mode TEXT,
                                    x REAL, y REAL, z REAL);
            CREATE TABLE swarm     (t REAL, state TEXT, active INTEGER);
            CREATE TABLE metrics   (drone TEXT, fault TEXT, fault_t REAL,
                                    first_warning_latency REAL, detection_latency REAL);
            CREATE TABLE settings  (key TEXT, value TEXT);
        """)
        for k, v in (settings or {}).items():
            self.conn.execute("INSERT INTO settings VALUES (?, ?)", (k, json.dumps(v)))
        self.conn.commit()

    def event(self, t, kind, drone, detail):
        self.conn.execute("INSERT INTO events VALUES (?,?,?,?)", (t, kind, drone, detail))

    def telemetry(self, t, drone, battery, motor, score, status, mode, pos):
        self.conn.execute("INSERT INTO telemetry VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (t, drone, battery, motor, score, status, mode, *map(float, pos)))

    def swarm(self, t, state, active):
        self.conn.execute("INSERT INTO swarm VALUES (?,?,?)", (t, state, active))

    def metric(self, drone, fault, fault_t, first_warning_latency, detection_latency):
        self.conn.execute("INSERT INTO metrics VALUES (?,?,?,?,?)",
                          (drone, fault, fault_t, first_warning_latency, detection_latency))

    def flush(self):
        self.conn.commit()

    def close(self):
        try:
            self.conn.commit()
            self.conn.close()
        except sqlite3.ProgrammingError:
            pass        # already closed
