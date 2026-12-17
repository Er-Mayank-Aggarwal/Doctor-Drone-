"""
hud.py - the on-screen dashboard (2D panels + clickable controls over the 3D view).

Panels: Fleet Overview + clickable D1-D9 pills | Selected drone (ground truth
vs. what the Doctor believes, plus the encrypted packet on air) | Clickable
Fault & Attack controls | Top playback/camera bar | Security monitor | Event log.
"""
from importlib.metadata import PackageNotFoundError, version as _pkg_version

from ursina import Button, Draggable, Entity, Text, clamp, camera, color, mouse, window

from core.states import FAILED_STATUSES, DroneStatus, SwarmState

MONO = "VeraMono.ttf"

try:
    _URSINA_MAJOR = int(_pkg_version("ursina").split(".")[0])
except (PackageNotFoundError, ValueError):
    _URSINA_MAJOR = 8


def _rgb(r, g, b):
    """Format an Ursina rich-text rgb() tag; Ursina 7.x passes args to color.rgba(r,g,b,a)."""
    return f"rgb({r},{g},{b},1)" if _URSINA_MAJOR < 8 else f"rgb({r},{g},{b})"


_CYAN = _rgb(0.4, 0.8, 1)
_YELLOW = _rgb(1, 0.85, 0.1)
_MAGENTA = _rgb(1, 0.4, 1)

STATE_TAG = {
    SwarmState.NORMAL: _rgb(0.3, 1, 0.4),
    SwarmState.WARNING: _YELLOW,
    SwarmState.ERROR_CONTROL: _rgb(1, 0.25, 0.25),
    SwarmState.RECOVERY_EVALUATION: _rgb(1, 0.55, 0.1),
    SwarmState.RECONFIGURING: _CYAN,
    SwarmState.NO_SAFE_FORMATION: _rgb(1, 0.25, 0.25),
}
STATUS_TAG = {
    DroneStatus.HEALTHY: _rgb(0.3, 1, 0.4),
    DroneStatus.DEGRADED: _YELLOW,
    DroneStatus.SUSPECT: _rgb(1, 0.55, 0.1),
    DroneStatus.CRITICAL: _rgb(1, 0.3, 0.3),
    DroneStatus.LOST: _rgb(1, 0.3, 0.3),
    DroneStatus.EXCLUDED: _rgb(0.6, 0.6, 0.6),
}
STATUS_BTN_COLOR = {
    DroneStatus.HEALTHY: color.rgb(0.14, 0.42, 0.20),
    DroneStatus.DEGRADED: color.rgb(0.55, 0.46, 0.08),
    DroneStatus.SUSPECT: color.rgb(0.62, 0.30, 0.06),
    DroneStatus.CRITICAL: color.rgb(0.58, 0.12, 0.12),
    DroneStatus.LOST: color.rgb(0.58, 0.12, 0.12),
    DroneStatus.EXCLUDED: color.rgb(0.24, 0.24, 0.26),
}
EVENT_TAG = {
    "FAULT_INJECTED": _rgb(1, 0.55, 0.1), "ATTACK": _MAGENTA, "SECURITY": _MAGENTA,
    "FAILURE_DETECTED": _rgb(1, 0.3, 0.3), "RECOVERY_COMPLETE": _CYAN,
    "SWARM_STATE": _CYAN, "STATUS_CHANGE": _YELLOW,
}
HIDDEN_EVENTS = {"SESSION_ESTABLISHED"}

FAULT_BUTTONS = [
    ("c", "Comm Loss [C]"),
    ("b", "Batt Leak [B]"),
    ("m", "Motor Fail [M]"),
    ("n", "Motor Warn [N]"),
    ("g", "GPS Loss [G]"),
    ("v", "Sensor [V]"),
    ("k", "Power Loss [K]"),
]
ATTACK_BUTTONS = [
    ("t", "Tamper [T]"),
    ("y", "Replay [Y]"),
    ("x", "Spoof [X]"),
]


def _panel(x, y, w, h):
    return Entity(parent=camera.ui, model="quad", origin=(-0.5, 0.5), position=(x, y, 1),
                  scale=(w, h), color=color.rgba(0.02, 0.04, 0.08, 0.78))


def _text(x, y, size=0.72):
    return Text("", parent=camera.ui, font=MONO, position=(x, y), origin=(-0.5, 0.5),
                scale=size, line_height=1.1)


def _btn(label, x, y, w, h, on_click, bg=None, text_size=0.52):
    b = Button(
        text=label,
        parent=camera.ui,
        position=(x, y, -0.1),
        scale=(w, h),
        radius=0.18,
        color=bg or color.rgb(0.14, 0.20, 0.30),
        text_size=text_size,
        text_color=color.white,
    )
    if b.text_entity:
        b.text_entity.font = MONO
    b.on_click = on_click
    return b


class Dashboard:
    def __init__(self, world, callbacks=None):
        self.world = world
        cb = callbacks or {}
        left = -window.aspect_ratio / 2 + 0.01
        right = window.aspect_ratio / 2 - 0.01
        pad = 0.01

        # --- Left column: Fleet overview, D1-D9 pills, Selected drone, Actions ---
        _panel(left, 0.49, 0.42, 0.28)                 # fleet overview + health table
        self.fleet = _text(left + pad, 0.49 - pad, 0.58)

        # Quick-select drone pills (D1..D9)
        self.drone_pills = {}
        ids = sorted(world.workers)
        pill_gap = 0.004
        pill_w = (0.42 - pill_gap * (max(len(ids), 1) - 1)) / max(len(ids), 1)
        for idx, drone_id in enumerate(ids):
            px = left + pill_w / 2 + idx * (pill_w + pill_gap)
            self.drone_pills[drone_id] = _btn(
                f"D{drone_id}", px, 0.185, pill_w, 0.036,
                lambda i=drone_id, fn=cb.get("select"): fn(i) if fn else None,
                text_size=0.48,
            )

        _panel(left, 0.16, 0.42, 0.19)                 # selected drone
        self.detail = _text(left + pad, 0.16 - pad, 0.57)

        _panel(left, -0.04, 0.42, 0.45)                # clickable faults & attacks
        self.actions_title = _text(left + pad, -0.05, 0.56)
        _btn("< Prev", left + 0.275, -0.063, 0.068, 0.030,
             lambda: cb.get("prev_drone") and cb["prev_drone"](),
             bg=color.rgb(0.18, 0.24, 0.34), text_size=0.45)
        _btn("Next >", left + 0.352, -0.063, 0.068, 0.030,
             lambda: cb.get("next_drone") and cb["next_drone"](),
             bg=color.rgb(0.18, 0.24, 0.34), text_size=0.45)

        col_w = 0.192
        btn_h = 0.038
        for i, (key, label) in enumerate(FAULT_BUTTONS):
            col = i % 2
            row = i // 2
            bx = left + pad + col_w / 2 + col * (col_w + 0.014)
            by = -0.112 - row * 0.046
            _btn(label, bx, by, col_w, btn_h,
                 lambda k=key, fn=cb.get("inject"): fn(k) if fn else None,
                 bg=color.rgb(0.42, 0.23, 0.08), text_size=0.48)

        self.attacks_label = _text(left + pad, -0.285, 0.52)
        self.attacks_label.text = f"<{_MAGENTA}>SECURITY ATTACKS<default>"
        for i, (key, label) in enumerate(ATTACK_BUTTONS):
            col = i % 2
            row = i // 2
            bx = left + pad + col_w / 2 + col * (col_w + 0.014)
            by = -0.332 - row * 0.046
            _btn(label, bx, by, col_w, btn_h,
                 lambda k=key, fn=cb.get("inject"): fn(k) if fn else None,
                 bg=color.rgb(0.38, 0.14, 0.38), text_size=0.48)

        self.controls_hint = _text(left + pad, -0.412, 0.48)
        self.controls_hint.text = (
            f"<{_CYAN}>Camera:<default> Right-drag / Arrows orbit | Scroll / +- zoom\n"
            f"<{_CYAN}>Keys  :<default> Space pause | Tab next drone | H reset cam"
        )

        # --- Top center toolbar ---
        bar_x = left + 0.43
        bar_w = (right - 0.49) - bar_x
        _panel(bar_x, 0.49, bar_w, 0.056)
        cx = bar_x + 0.006
        cy = 0.462
        bh = 0.038

        def _add_bar_btn(label, w, fn, bg=None):
            nonlocal cx
            b = _btn(label, cx + w / 2, cy, w, bh, fn, bg=bg, text_size=0.45)
            cx += w + 0.006
            return b

        self.btn_pause = _add_bar_btn("Pause", 0.070, lambda: cb.get("pause") and cb["pause"](),
                                      bg=color.rgb(0.16, 0.34, 0.22))
        self.btn_speed = _add_bar_btn("1x", 0.048, lambda: cb.get("speed") and cb["speed"]())
        self.btn_cam = _add_bar_btn("Cam: Doctor", 0.122, lambda: cb.get("cam_mode") and cb["cam_mode"]())
        _add_bar_btn("Top", 0.046, lambda: cb.get("top_view") and cb["top_view"]())
        _add_bar_btn("Reset Cam", 0.088, lambda: cb.get("reset_cam") and cb["reset_cam"]())
        self.btn_random = _add_bar_btn("Rnd: OFF", 0.086, lambda: cb.get("random") and cb["random"]())
        self.btn_inf_batt = _add_bar_btn("Inf Batt: OFF", 0.124, lambda: cb.get("inf_batt") and cb["inf_batt"]())
        self.btn_demo = _add_bar_btn("Run Demo", 0.084, lambda: cb.get("demo") and cb["demo"](),
                                     bg=color.rgb(0.16, 0.28, 0.48))
        _add_bar_btn("Restart", 0.072, lambda: cb.get("restart") and cb["restart"](),
                     bg=color.rgb(0.38, 0.16, 0.16))

        # --- Right column: Security monitor, Event log, Status tip ---
        _panel(right - 0.48, 0.49, 0.48, 0.125)        # security monitor
        self.security = _text(right - 0.48 + pad, 0.49 - pad, 0.57)

        ev_x, ev_y, ev_w, ev_h = right - 0.48, 0.355, 0.48, 0.255
        self._ev_bounds = (ev_x, ev_y, ev_w, ev_h)
        self._ev_visible = 13
        self.event_scroll = 0                          # 0 = pinned to latest (bottom)
        self._last_ev_count = 0

        self.events_panel = _panel(ev_x, ev_y, ev_w, ev_h)
        self.events_panel.collider = "box"             # lets EditorCamera ignore wheel over log
        self.events = _text(ev_x + pad, ev_y - pad, 0.54)

        # Event log scrollbar (up button, clickable track, draggable thumb, down button)
        sb_w = 0.018
        sb_x = right - sb_w / 2 - 0.005
        btn_h = 0.022
        top_btn_y = ev_y - 0.006 - btn_h / 2
        bot_btn_y = (ev_y - ev_h) + 0.006 + btn_h / 2
        self._track_top = top_btn_y - btn_h / 2 - 0.004
        self._track_bot = bot_btn_y + btn_h / 2 + 0.004
        self._track_h = self._track_top - self._track_bot
        track_cy = (self._track_top + self._track_bot) / 2

        _btn("^", sb_x, top_btn_y, sb_w, btn_h, lambda: self.scroll_events(3),
             bg=color.rgb(0.18, 0.25, 0.36), text_size=0.45)
        _btn("v", sb_x, bot_btn_y, sb_w, btn_h, lambda: self.scroll_events(-3),
             bg=color.rgb(0.18, 0.25, 0.36), text_size=0.45)

        self.scroll_track = Button(
            parent=camera.ui,
            position=(sb_x, track_cy, -0.05),
            scale=(sb_w, self._track_h),
            color=color.rgba(0.10, 0.14, 0.22, 0.9),
            highlight_color=color.rgba(0.15, 0.21, 0.32, 0.95),
            pressed_color=color.rgba(0.15, 0.21, 0.32, 0.95),
            radius=0.1,
        )
        self.scroll_track.on_click = self._on_track_click

        self.scroll_thumb = Draggable(
            parent=camera.ui,
            model="quad",
            collider="box",
            position=(sb_x, self._track_bot + 0.02, -0.15),
            scale=(sb_w - 0.002, self._track_h),
            color=color.rgb(0.35, 0.52, 0.72),
            highlight_color=color.rgb(0.48, 0.68, 0.92),
            lock=(1, 0, 1),
            min_y=self._track_bot + 0.012,
            max_y=self._track_top - 0.012,
        )

        _panel(right - 0.48, -0.425, 0.48, 0.065)      # status / demo banner
        self.status_bar = _text(right - 0.48 + pad, -0.425 - pad, 0.50)

    def set_world(self, world):
        self.world = world
        self.event_scroll = 0
        self._last_ev_count = 0

    def is_over_events(self, mx, my):
        ex, ey, ew, eh = self._ev_bounds
        return ex <= mx <= ex + ew and (ey - eh) <= my <= ey

    def _filtered_events(self):
        return [e for e in self.world.recent_events if e[1] not in HIDDEN_EVENTS]

    def scroll_events(self, delta):
        total = len(self._filtered_events())
        max_scroll = max(0, total - self._ev_visible)
        self.event_scroll = int(clamp(self.event_scroll + delta, 0, max_scroll))
        self._render_events()

    def _on_track_click(self):
        step = max(1, self._ev_visible - 2)
        if mouse.y > self.scroll_thumb.y:
            self.scroll_events(step)
        else:
            self.scroll_events(-step)

    def update(self):
        if self.scroll_thumb.dragging:
            ev = self._filtered_events()
            max_scroll = max(0, len(ev) - self._ev_visible)
            if max_scroll > 0:
                span = self.scroll_thumb.max_y - self.scroll_thumb.min_y
                frac = (self.scroll_thumb.y - self.scroll_thumb.min_y) / max(span, 1e-6)
                new_scroll = int(round(clamp(frac, 0.0, 1.0) * max_scroll))
                if new_scroll != self.event_scroll:
                    self.event_scroll = new_scroll
                    self._render_events(ev, sync_thumb=False)

    def _render_events(self, ev=None, sync_thumb=True):
        if ev is None:
            ev = self._filtered_events()
        total = len(ev)
        max_scroll = max(0, total - self._ev_visible)
        self.event_scroll = int(clamp(self.event_scroll, 0, max_scroll))

        end = total - self.event_scroll
        start = max(0, end - self._ev_visible)
        visible = ev[start:end]

        if self.event_scroll > 0:
            header = f"<{_CYAN}>EVENT LOG<default> <{_YELLOW}>(-{self.event_scroll}, v=latest)<default>"
        else:
            header = f"<{_CYAN}>EVENT LOG<default>"
        out = [header]
        for t, kind, drone, detail in visible:
            tag = EVENT_TAG.get(kind, "default")
            out.append(f"{t:6.1f} <{tag}>{drone or '':<6}<default> {detail[:38]}")
        self.events.text = "\n".join(out)

        if sync_thumb:
            ratio = min(1.0, self._ev_visible / max(total, 1))
            thumb_h = clamp(self._track_h * ratio, 0.024, self._track_h)
            self.scroll_thumb.scale_y = thumb_h
            min_y = self._track_bot + thumb_h / 2
            max_y = self._track_top - thumb_h / 2
            self.scroll_thumb.min_y = min_y
            self.scroll_thumb.max_y = max_y
            if max_scroll == 0 or max_y <= min_y:
                self.scroll_thumb.y = min_y
            else:
                frac = self.event_scroll / max_scroll
                self.scroll_thumb.y = min_y + frac * (max_y - min_y)

    # ------------------------------------------------------------------
    def refresh(self, selected_id, paused, speed, random_faults, follow,
                cam_mode="Doctor", demo_status="", inf_batt=False):
        w = self.world
        doc = w.doctor
        st = doc.state
        failed = sum(1 for r in doc.records.values() if r.status in FAILED_STATUSES or r.drone_id in doc.excluded)

        lines = [
            f"<{_CYAN}>DOCTOR DRONE - SWARM HEALTH<default>",
            f"t={w.time:6.1f}s  speed x{speed:g}" + (f"  <{_YELLOW}>PAUSED<default>" if paused else ""),
            f"Swarm state: <{STATE_TAG[st]}>{st.value}<default>",
            f"Active {len(doc.active)}/{len(w.workers)}  Failed {failed}"
            f"  Rnd faults {'ON' if random_faults else 'off'}",
            "",
            " ID  STATUS     BATT  MOTOR SCORE",
        ]
        for drone_id, rec in doc.records.items():
            rep = rec.last_report
            bat = f"{rep['battery']:5.1f}" if rep else "  -  "
            mot = f"{rep['motor']:4.2f}" if rep else " -  "
            mark = ">" if drone_id == selected_id else " "
            lines.append(f"{mark}D{drone_id:<2} <{STATUS_TAG[rec.status]}>{rec.status.value:<10}<default>"
                         f"{bat}  {mot}  {rec.score:5.1f}")
            pill = self.drone_pills.get(drone_id)
            if pill:
                base_c = STATUS_BTN_COLOR.get(rec.status, color.rgb(0.2, 0.2, 0.2))
                pill.color = base_c.tint(0.28) if drone_id == selected_id else base_c
                pill.highlight_color = pill.color.tint(0.18)
                pill.pressed_color = pill.color.tint(-0.18)
                pill.text_color = color.yellow if drone_id == selected_id else color.white
        self.fleet.text = "\n".join(lines)

        self.actions_title.text = f"<{_CYAN}>FAULTS FOR D{selected_id}<default>"
        self.btn_pause.text = "Play" if paused else "Pause"
        self.btn_pause.color = color.rgb(0.45, 0.34, 0.10) if paused else color.rgb(0.16, 0.34, 0.22)
        self.btn_speed.text = f"{speed:g}x"
        self.btn_cam.text = f"Cam: {cam_mode}"
        self.btn_random.text = f"Rnd: {'ON' if random_faults else 'OFF'}"
        self.btn_random.color = color.rgb(0.48, 0.25, 0.08) if random_faults else color.rgb(0.14, 0.20, 0.30)
        self.btn_inf_batt.text = f"Inf Batt: {'ON' if inf_batt else 'OFF'}"
        self.btn_inf_batt.color = color.rgb(0.14, 0.42, 0.34) if inf_batt else color.rgb(0.14, 0.20, 0.30)

        self.detail.text = self._detail_text(selected_id)
        self.security.text = (
            f"<{_MAGENTA}>SECURITY MONITOR<default>  ECDH+ECDSA -> AES-256-GCM\n"
            f"Packets authenticated : {doc.security['ok']}\n"
            f"Forged/tampered reject: {doc.security['AUTH_FAIL']}\n"
            f"Replays blocked       : {doc.security['REPLAY']}\n"
            f"Unknown senders       : {doc.security['UNKNOWN_SENDER']}\n"
            f"Radio loss: link {w.network.stats['dropped_link']}  random {w.network.stats['dropped_random']}"
        )

        ev = self._filtered_events()
        if self.event_scroll > 0 and len(ev) > self._last_ev_count:
            self.event_scroll += len(ev) - self._last_ev_count
        self._last_ev_count = len(ev)
        self._render_events(ev, sync_thumb=not self.scroll_thumb.dragging)

        self.status_bar.text = demo_status or (
            f"<{_CYAN}>Tip:<default> Click D1-D9 (or a 3D drone), then click any fault/attack.\n"
            f"Press <{_CYAN}>Run Demo<default> to auto-play the scripted fault & attack scenario."
        )

    def _detail_text(self, drone_id):
        w = self.world
        d = w.workers.get(drone_id)
        if d is None:
            return ""
        rec = w.doctor.records[drone_id]
        rep = rec.last_report or {}
        pkt = w.network.captured.get(d.name)
        cipher = pkt["ciphertext"][:16].hex() if pkt else "-"
        pos = rep.get("position")
        pos_s = "NO GPS" if rep and pos is None else (f"({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f})" if pos else "-")
        age = w.time - rec.last_seen
        return "\n".join([
            f"<{_CYAN}>SELECTED: {d.name}<default>",
            f"Doctor sees : <{STATUS_TAG[rec.status]}>{rec.status.value}<default>",
            f"  reason    : {rec.reason[:34]}",
            f"  last heard: {age:4.1f}s ago   pos {pos_s}",
            f"Ground truth: {d.mode.value}  batt {d.battery:5.1f}%",
            f"  motor {d.motor_health:.2f} radio {'OK' if d.radio_ok else 'DOWN'}"
            f" gps {'OK' if d.gps_ok else 'X'} sensor {'OK' if d.sensor_ok else 'X'}",
            f"On air (encrypted, pkt #{pkt['counter'] if pkt else '-'}):",
            f"  {cipher}...",
            f"Doctor decrypted: batt {rep.get('battery', '-')} motor {rep.get('motor', '-')}",
        ])
