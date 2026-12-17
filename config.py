"""
config.py - every tunable number of the simulation lives here.

Change values here instead of hunting through the code.
Coordinate system (same as Ursina):  x = right,  y = UP (altitude),  z = forward.
Units: metres, seconds, percent.
"""

# ----------------------------------------------------------------------------
# Fleet
# ----------------------------------------------------------------------------
NUM_WORKER_DRONES = 9          # drones monitored by the Doctor (Doctor is extra -> 10 in total)
RANDOM_SEED = 42               # same seed = same run (important for fair experiments)

# ----------------------------------------------------------------------------
# Flight / motion (simple kinematic model, NOT real aerodynamics)
# ----------------------------------------------------------------------------
CRUISE_ALTITUDE = 6.0          # m
FORMATION_RADIUS = 8.0         # m, radius of the circle around the Doctor
MAX_SPEED = 5.0                # m/s
ACCELERATION = 3.0             # how fast velocity follows the desired velocity (1/s)
POSITION_GAIN = 1.2            # P-gain: desired_velocity = gain * (target - position)
ARRIVAL_TOLERANCE = 0.6        # m, "close enough" to a formation slot
GRAVITY = 9.81                 # used only when a drone loses power and falls

# The Doctor flies this loop of waypoints and the swarm follows it.
SWARM_MOVES = True
DOCTOR_SPEED = 1.2             # m/s (slow, so the formation is easy to watch)
MISSION_WAYPOINTS = [          # (x, z) on the ground plane; altitude = CRUISE_ALTITUDE
    (0, 0), (25, 0), (25, 25), (0, 25),
]

# Landing pads for drones sent home (Return To Base)
BASE_POSITION = (-15.0, 0.0, -15.0)
BASE_PAD_SPACING = 2.5

# ----------------------------------------------------------------------------
# Battery
# ----------------------------------------------------------------------------
INITIAL_BATTERY_RANGE = (65.0, 100.0)   # each drone starts with a random battery %
BATTERY_DRAIN_PER_SEC = 0.25            # %/s at normal flight
BATTERY_DRAIN_VARIATION = 0.2           # +/-20 % per-drone difference
BATTERY_FAULT_MULTIPLIER = 15.0         # "battery leak" fault drains 15x faster
INFINITE_BATTERY = False                # True = disable normal battery drain (drones stay up)

# ----------------------------------------------------------------------------
# Telemetry / communication
# ----------------------------------------------------------------------------
TELEMETRY_INTERVAL = 0.5       # s, each drone sends a health report this often
COMMAND_INTERVAL = 0.5         # s, Doctor sends formation commands this often
PACKET_LOSS_PROBABILITY = 0.03 # random radio loss for every packet (0 .. 1)
LOST_LINK_TIMEOUT = 8.0        # s without commands -> drone flies home on its own

# ----------------------------------------------------------------------------
# Fault detection thresholds (used by the baseline algorithms)
# ----------------------------------------------------------------------------
HEARTBEAT_TIMEOUT = 1.6        # s without report -> SUSPECT  (WARNING)
CONFIRM_TIMEOUT = 4.0          # s without report -> LOST     (failure confirmed)
BATTERY_WARNING = 30.0         # % -> DEGRADED
BATTERY_CRITICAL = 15.0        # % -> CRITICAL (sent home)
MOTOR_WARNING = 0.7            # motor health 0..1 -> DEGRADED
MOTOR_CRITICAL = 0.35          # -> CRITICAL (emergency landing)
MIN_DRONES_FOR_FORMATION = 2   # fewer healthy drones than this -> no safe formation

# ----------------------------------------------------------------------------
# Random faults (set probabilities to 0 to only use manual / scripted faults)
# Probability PER DRONE PER SECOND.
# ----------------------------------------------------------------------------
RANDOM_FAULTS_ENABLED = False
RANDOM_FAULT_RATES = {
    "comm_loss":      0.002,
    "motor_failure":  0.001,
    "gps_loss":       0.001,
    "sensor_fault":   0.001,
    "battery_leak":   0.0005,
}

# ----------------------------------------------------------------------------
# Simulation clock
# ----------------------------------------------------------------------------
SIM_DT = 0.05                  # s, fixed physics step (20 Hz) -> deterministic results
SIM_SPEED = 1.0                # 2.0 = twice real time in the 3D view
TELEMETRY_LOG_INTERVAL = 1.0   # s, how often health snapshots go into SQLite
LOG_DIR = "logs"

# ----------------------------------------------------------------------------
# Scripted scenario for run_headless.py (time_s, drone_id, fault_or_attack)
# Faults:  comm_loss, battery_leak, motor_failure, motor_warning, gps_loss,
#          sensor_fault, power_loss
# Attacks: tamper, replay, spoof
# ----------------------------------------------------------------------------
HEADLESS_DURATION = 120.0
HEADLESS_SCENARIO = [
    (10.0, 3, "comm_loss"),
    (20.0, 5, "tamper"),
    (22.0, 5, "replay"),
    (25.0, 7, "spoof"),
    (30.0, 2, "battery_leak"),
    (45.0, 6, "motor_failure"),
    (60.0, 4, "gps_loss"),
    (75.0, 8, "power_loss"),
]
