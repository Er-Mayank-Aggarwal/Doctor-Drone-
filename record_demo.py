"""
record_demo.py - render the scripted 3D Doctor Drone demo directly to an MP4 video.

    python record_demo.py                  # saves demo.mp4 (< 10 MB)
    python record_demo.py --out logs/demo.mp4 --duration 90 --sim-speed 2
"""
import argparse
import os

import imageio.v2 as imageio
import numpy as np
from ursina import (AmbientLight, DirectionalLight, EditorCamera, Ursina,
                    application, camera, color, lerp, window)

import config
from core.world import SwarmWorld
from viz.hud import Dashboard
from viz.scene3d import SwarmScene, v3


def capture_frame():
    application.base.graphicsEngine.renderFrame()
    tex = application.base.win.getScreenshot()
    raw = tex.getRamImageAs("RGB")
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((tex.getYSize(), tex.getXSize(), 3))
    return np.flipud(arr).copy()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="demo.mp4", help="output MP4 path")
    ap.add_argument("--duration", type=float, default=90.0, help="simulation seconds to record")
    ap.add_argument("--sim-speed", type=float, default=2.0, help="simulation speed multiplier in video")
    ap.add_argument("--fps", type=int, default=20, help="video framerate")
    args = ap.parse_args()

    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    app = Ursina(
        title="Doctor Drone - Recording Demo",
        size=(1280, 720),
        borderless=True,
        development_mode=False,
    )
    window.color = color.rgb(0.55, 0.72, 0.90)
    DirectionalLight(rotation=(45, -45, 0))
    AmbientLight(color=color.rgba(0.6, 0.6, 0.6, 1))

    world = SwarmWorld(config, run_name="demo_video")
    scene3d = SwarmScene(world, on_select=lambda _: None)
    hud = Dashboard(world)

    cam = EditorCamera(rotation=(35, 0, 0))
    cam.position = v3(world.doctor.position)
    cam.target_z = -28
    camera.z = -28
    camera.fov = 70

    pending = sorted(config.HEADLESS_SCENARIO)
    selected = 1
    sim_per_frame = args.sim_speed / args.fps
    steps_per_frame = max(1, round(sim_per_frame / config.SIM_DT))
    total_frames = int(round(args.duration / (steps_per_frame * config.SIM_DT)))

    # Warm up a couple of render frames so shaders/fonts settle
    for _ in range(3):
        app.step()

    writer = imageio.get_writer(
        args.out,
        fps=args.fps,
        codec="libx264",
        pixelformat="yuv420p",
        macro_block_size=16,
        ffmpeg_params=["-crf", "26", "-preset", "medium", "-movflags", "+faststart"],
    )

    try:
        for frame_idx in range(total_frames):
            for _ in range(steps_per_frame):
                while pending and pending[0][0] <= world.time:
                    _, drone_id, kind = pending.pop(0)
                    selected = drone_id
                    world.faults.apply(drone_id, kind)
                world.step(config.SIM_DT)

            # Gentle camera orbit so the 3D formation depth is easy to see
            cam.rotation_y = 22.0 * np.sin(frame_idx / total_frames * 2 * np.pi)
            cam.position = lerp(cam.position, v3(world.doctor.position), 0.15)
            scene3d.update(selected)

            nxt = f"Demo: next D{pending[0][1]} {pending[0][2]} @ {pending[0][0]:.0f}s" if pending else "Demo: all scenario events triggered"
            hud.refresh(selected, False, args.sim_speed, False, True, cam_mode="Doctor", demo_status=nxt)

            app.step()
            writer.append_data(capture_frame())
    finally:
        writer.close()
        world.close()

    size_mb = os.path.getsize(args.out) / (1024 * 1024)
    print(f"Saved {args.out} ({total_frames} frames, {total_frames / args.fps:.1f}s video, {size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
