# 3D Animation & UI Library

The 3D visualization and on-screen dashboard are built with **Ursina** (`ursina>=8.0` in `requirements.txt`), which runs on top of the **Panda3D** game engine.

## How Each File Uses Ursina

* **`main.py`**
  * Creates the `Ursina` application window, `DirectionalLight`, `AmbientLight`, and `EditorCamera`.
  * Runs the frame loop (`update()`), stepping the simulation physics at a fixed `SIM_DT = 0.05` s via an accumulator so behavior stays deterministic regardless of display FPS.
  * Routes keyboard shortcuts, camera modes (`Doctor`, `Selected`, `Free`), and mouse-wheel scrolling over the Event Log.

* **`viz/scene3d.py`**
  * Renders the 3D world (`SwarmScene`) in read-only mode (reads `SwarmWorld` state without mutating it):
    * Ground plane and grid, mission waypoint route `Mesh`, and base landing pads.
    * 3D quadcopters (`DroneModel`) built from `Entity` cubes with `basic_lighting_shader`, spinning rotors (`hub.rotation_y += 1500 * time.dt`), and color-coded status lights.
    * Live telemetry link lines (`Mesh` lines shown while radio & power are active) and translucent formation slot spheres.

* **`viz/hud.py`**
  * Draws the 2D overlay (`Dashboard`) on `camera.ui` using `Entity` quads, `Text`, `Button`, and `Draggable`:
    * Fleet Overview table and `D1`–`D9` quick-select pills.
    * Selected Drone inspector (Doctor's diagnosis vs. ground truth and encrypted packet preview).
    * Clickable Fault & Security Attack buttons and top control toolbar (including `Inf Batt: OFF/ON`).
    * Security Monitor counters and scrollable Event Log (`^` / `v` buttons, clickable track, draggable thumb, and mouse-wheel support).

* **`record_demo.py`**
  * Uses **Ursina** (`app.step()` + `win.getScreenshot()`) together with **imageio** (`libx264`) to render the scripted scenario frames directly into `demo.mp4`.
