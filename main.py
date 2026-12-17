"""
main.py - 3D Doctor Drone swarm simulator.   Run:  python main.py

The simulation logic is in core/ (your algorithms: core/algorithms.py).
This file creates the window, wires the interactive HUD and camera controls,
and steps the world with a fixed time step.
"""
import atexit

from ursina import (AmbientLight, DirectionalLight, EditorCamera, Ursina,
                    application, camera, clamp, color, held_keys, lerp, mouse,
                    time, window)

import config
from core.world import SwarmWorld
from viz.hud import Dashboard
from viz.scene3d import SwarmScene, v3

FAULT_KEYS = {
    "c": "comm_loss", "b": "battery_leak", "m": "motor_failure", "n": "motor_warning",
    "g": "gps_loss", "v": "sensor_fault", "k": "power_loss",
    "t": "tamper", "y": "replay", "x": "spoof",
}
SPEEDS = [0.25, 0.5, 1, 2, 4, 8]
CAM_MODES = ["Doctor", "Selected", "Free"]

app = Ursina(title="Doctor Drone - Swarm Health & Recovery Simulator",
             size=(1600, 900), borderless=False, development_mode=False)
window.color = color.rgb(0.55, 0.72, 0.90)        # sky
DirectionalLight(rotation=(45, -45, 0))
AmbientLight(color=color.rgba(0.6, 0.6, 0.6, 1))

world = SwarmWorld(config)
atexit.register(lambda: world.close())              # always save the SQLite log


class UI:
    selected = 1
    paused = False
    speed_index = SPEEDS.index(config.SIM_SPEED) if config.SIM_SPEED in SPEEDS else 2
    cam_mode_index = 0                            # 0=Doctor, 1=Selected, 2=Free
    accumulator = 0.0
    hud_timer = 0.0
    demo_queue = []
    notice = ""
    notice_until = 0.0


def _set_notice(msg, duration=3.0):
    UI.notice = msg
    UI.notice_until = time.time() + duration


def select(drone_id):
    if drone_id in world.workers:
        UI.selected = drone_id
        UI.hud_timer = 0.0


def cycle_drone(step):
    ids = sorted(world.workers)
    if not ids:
        return
    idx = ids.index(UI.selected) if UI.selected in ids else 0
    select(ids[(idx + step) % len(ids)])


def inject_action(key):
    kind = FAULT_KEYS.get(key)
    if not kind:
        return
    if not world.faults.apply(UI.selected, kind):
        msg = f"D{UI.selected}: {kind} not possible right now"
        world.log("INFO", f"D{UI.selected}", f"{kind} not possible right now")
        _set_notice(msg)
    else:
        _set_notice(f"Injected {kind} on D{UI.selected}")
    UI.hud_timer = 0.0


def toggle_pause():
    UI.paused = not UI.paused
    UI.hud_timer = 0.0


def cycle_speed():
    # Cycle through the practical interactive speeds 0.5x -> 1x -> 2x -> 4x
    quick = [1, 2, 3, 4]
    if UI.speed_index in quick:
        UI.speed_index = quick[(quick.index(UI.speed_index) + 1) % len(quick)]
    else:
        UI.speed_index = 2
    UI.hud_timer = 0.0


def cycle_cam_mode():
    UI.cam_mode_index = (UI.cam_mode_index + 1) % len(CAM_MODES)
    UI.hud_timer = 0.0


def toggle_random():
    config.RANDOM_FAULTS_ENABLED = not config.RANDOM_FAULTS_ENABLED
    world.log("INFO", "", f"random faults {'ON' if config.RANDOM_FAULTS_ENABLED else 'OFF'}")
    UI.hud_timer = 0.0


def toggle_inf_batt():
    config.INFINITE_BATTERY = not config.INFINITE_BATTERY
    state = "ON (no normal drain)" if config.INFINITE_BATTERY else "OFF"
    world.log("INFO", "", f"infinite battery {state}")
    _set_notice(f"Infinite battery {state}", 2.5)
    UI.hud_timer = 0.0


def start_demo():
    if not config.HEADLESS_SCENARIO:
        return
    t0 = config.HEADLESS_SCENARIO[0][0]
    UI.demo_queue = [
        (world.time + (t - t0) + 1.5, drone_id, kind)
        for t, drone_id, kind in config.HEADLESS_SCENARIO
    ]
    UI.paused = False
    _set_notice("Demo started: faults & attacks will trigger automatically", 4.0)
    UI.hud_timer = 0.0


def reset_camera():
    UI.cam_mode_index = 0
    cam.rotation = (35, 0, 0)
    cam.target_z = -28
    cam.position = v3(world.doctor.position)
    UI.hud_timer = 0.0


def top_view():
    UI.cam_mode_index = 0
    cam.rotation = (86, 0, 0)
    cam.target_z = -46
    cam.position = v3(world.doctor.position)
    UI.hud_timer = 0.0


def restart_sim():
    global world, scene3d
    world.close()
    world = SwarmWorld(config)
    scene3d.destroy()
    scene3d = SwarmScene(world, on_select=select)
    hud.set_world(world)
    UI.selected = 1
    UI.paused = False
    UI.accumulator = 0.0
    UI.demo_queue = []
    reset_camera()
    _set_notice("Simulation restarted", 2.5)
    print(f"Logging to {world.logger.path}")


cam = EditorCamera(rotation=(35, 0, 0))
cam.position = v3(world.doctor.position)
cam.target_z = -28
camera.z = -28
camera.fov = 70

scene3d = SwarmScene(world, on_select=select)
hud = Dashboard(world, callbacks={
    "select": select,
    "prev_drone": lambda: cycle_drone(-1),
    "next_drone": lambda: cycle_drone(1),
    "inject": inject_action,
    "pause": toggle_pause,
    "speed": cycle_speed,
    "cam_mode": cycle_cam_mode,
    "top_view": top_view,
    "reset_cam": reset_camera,
    "random": toggle_random,
    "inf_batt": toggle_inf_batt,
    "demo": start_demo,
    "restart": restart_sim,
})


def _demo_status():
    if time.time() < UI.notice_until and UI.notice:
        return UI.notice
    if UI.demo_queue:
        nxt_t, d_id, kind = UI.demo_queue[0]
        rem = max(0.0, nxt_t - world.time)
        return f"Demo running ({len(UI.demo_queue)} left) - next: D{d_id} {kind} in {rem:.1f}s"
    return ""


def update():
    # fixed-step simulation (deterministic, independent of frame rate)
    if not UI.paused:
        UI.accumulator += time.dt * SPEEDS[UI.speed_index]
        steps = 0
        while UI.accumulator >= config.SIM_DT and steps < 400:
            while UI.demo_queue and UI.demo_queue[0][0] <= world.time:
                _, d_id, kind = UI.demo_queue.pop(0)
                UI.selected = d_id
                world.faults.apply(d_id, kind)
            world.step(config.SIM_DT)
            UI.accumulator -= config.SIM_DT
            steps += 1

    # Easy keyboard orbit & zoom (works without holding right mouse)
    yaw = (held_keys["right arrow"] - held_keys["left arrow"]) * 90 * time.dt
    pitch = (held_keys["up arrow"] - held_keys["down arrow"]) * 60 * time.dt
    zoom = (held_keys["="] + held_keys["+"] - held_keys["-"]) * 25 * time.dt
    if yaw or pitch:
        cam.rotation_y += yaw
        cam.rotation_x += pitch
    if zoom:
        cam.target_z += zoom
    cam.smoothing_helper.rotation_x = clamp(cam.smoothing_helper.rotation_x, 5, 89)
    cam.target_z = clamp(cam.target_z, -120, -6)

    if mouse.middle and CAM_MODES[UI.cam_mode_index] != "Free":
        UI.cam_mode_index = 2                     # manual pan -> Free camera

    scene3d.update(UI.selected)
    mode = CAM_MODES[UI.cam_mode_index]
    if mode == "Doctor":
        cam.position = lerp(cam.position, v3(world.doctor.position), min(1, 3 * time.dt))
    elif mode == "Selected" and UI.selected in world.workers:
        cam.position = lerp(cam.position, v3(world.workers[UI.selected].position), min(1, 3 * time.dt))

    hud.update()
    UI.hud_timer -= time.dt
    if UI.hud_timer <= 0:                         # text rebuild is costly -> 6x per second
        UI.hud_timer = 1 / 6
        cam_label = f"D{UI.selected}" if mode == "Selected" else mode
        hud.refresh(UI.selected, UI.paused, SPEEDS[UI.speed_index],
                    config.RANDOM_FAULTS_ENABLED, mode != "Free",
                    cam_mode=cam_label, demo_status=_demo_status(),
                    inf_batt=config.INFINITE_BATTERY)


def input(key):
    if key in ("scroll up", "scroll down") and hud.is_over_events(mouse.x, mouse.y):
        hud.scroll_events(3 if key == "scroll up" else -3)
        return
    if key in [str(i) for i in range(1, 10)] and int(key) in world.workers:
        select(int(key))
    elif key == "tab":
        cycle_drone(-1 if held_keys["shift"] else 1)
    elif key in FAULT_KEYS:
        inject_action(key)
    elif key in ("p", "space"):
        toggle_pause()
    elif key == "]":
        UI.speed_index = min(UI.speed_index + 1, len(SPEEDS) - 1)
        UI.hud_timer = 0.0
    elif key == "[":
        UI.speed_index = max(UI.speed_index - 1, 0)
        UI.hud_timer = 0.0
    elif key == "r":
        toggle_random()
    elif key == "i":
        toggle_inf_batt()
    elif key in ("o", "f"):
        cycle_cam_mode()
    elif key == "h":
        reset_camera()
    elif key == "escape":
        world.close()
        application.quit()


if __name__ == "__main__":
    print(f"Logging to {world.logger.path}")
    app.run()
