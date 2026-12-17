"""
scene3d.py - the 3D world: ground, base, mission route and the drone models.

Visual only. It READS the simulation state every frame and never changes it.
Drone colour = the Doctor's diagnosis (so you see what your algorithm thinks):
    green HEALTHY | yellow DEGRADED | orange SUSPECT | red CRITICAL/LOST | grey EXCLUDED
"""
from ursina import BoxCollider, Entity, Mesh, Text, Vec3, color, destroy, time
from ursina.shaders import basic_lighting_shader

LIT = basic_lighting_shader     # simple shading on the drone models so they look 3D

from core.states import DroneMode, DroneStatus

STATUS_COLORS = {
    DroneStatus.HEALTHY: color.rgb(0.20, 0.85, 0.35),
    DroneStatus.DEGRADED: color.rgb(1.00, 0.85, 0.10),
    DroneStatus.SUSPECT: color.rgb(1.00, 0.50, 0.05),
    DroneStatus.CRITICAL: color.rgb(0.95, 0.15, 0.15),
    DroneStatus.LOST: color.rgb(0.95, 0.15, 0.15),
    DroneStatus.EXCLUDED: color.rgb(0.45, 0.45, 0.45),
}
DOCTOR_COLOR = color.rgb(0.95, 0.95, 1.0)


def v3(p):
    return Vec3(float(p[0]), float(p[1]), float(p[2]))


class DroneModel(Entity):
    """A simple quadcopter built from cubes: body, 2 crossed arms, 4 spinning rotors."""

    def __init__(self, name, body_color, size=1.0, **kwargs):
        super().__init__(**kwargs)
        self.scale = size
        self.body = Entity(parent=self, shader=LIT, model="cube", scale=(0.7, 0.22, 0.7), color=body_color)
        Entity(parent=self, shader=LIT, model="cube", scale=(2.0, 0.07, 0.12), rotation_y=45, color=color.dark_gray)
        Entity(parent=self, shader=LIT, model="cube", scale=(2.0, 0.07, 0.12), rotation_y=-45, color=color.dark_gray)
        self.rotors = []
        for x, z in ((0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7)):
            hub = Entity(parent=self, position=(x, 0.1, z))
            Entity(parent=hub, shader=LIT, model="cube", scale=(0.7, 0.02, 0.09), color=color.light_gray)
            Entity(parent=hub, shader=LIT, model="cube", scale=(0.09, 0.02, 0.7), color=color.light_gray)
            self.rotors.append(hub)
        self.light = Entity(parent=self, shader=LIT, model="sphere", y=0.2, scale=0.28, color=body_color)
        self.label = Text(name, parent=self, y=1.1, scale=16 / size, billboard=True,
                          origin=(0, 0), color=color.white)
        self.spin = True

    def spin_rotors(self):
        if self.spin:
            for hub in self.rotors:
                hub.rotation_y += 1500 * time.dt


class SwarmScene:
    def __init__(self, world, on_select):
        self.world = world
        self.root = Entity()
        cfg = world.cfg

        # ground + grid
        Entity(parent=self.root, model="plane", scale=220, color=color.rgb(0.22, 0.30, 0.24),
               texture="white_cube", texture_scale=(110, 110))

        # mission route (where the Doctor flies)
        pts = [Vec3(x, 0.05, z) for x, z in cfg.MISSION_WAYPOINTS]
        Entity(parent=self.root, model=Mesh(vertices=pts + [pts[0]], mode="line", thickness=3),
               color=color.rgba(0.4, 0.7, 1.0, 0.8))

        # base with landing pads
        for drone in world.workers.values():
            Entity(parent=self.root, model="cube", position=v3(drone.home_pad) + Vec3(0, 0.03, 0),
                   scale=(1.6, 0.05, 1.6), color=color.rgb(0.75, 0.55, 0.15))
        Text("BASE", parent=Entity(parent=self.root, position=v3(cfg.BASE_POSITION) + Vec3(2.5, 2.5, -2)),
             scale=25, billboard=True, origin=(0, 0), color=color.orange)

        # doctor drone (bigger, white, red cross on top)
        self.doctor_model = DroneModel("DOCTOR", DOCTOR_COLOR, size=2.0, parent=self.root)
        Entity(parent=self.doctor_model, shader=LIT, model="cube", y=0.13, scale=(0.5, 0.03, 0.14), color=color.red)
        Entity(parent=self.doctor_model, shader=LIT, model="cube", y=0.13, scale=(0.14, 0.03, 0.5), color=color.red)

        # worker drones + telemetry links + formation slot markers
        self.models, self.links, self.slots = {}, {}, {}
        for drone_id, drone in world.workers.items():
            m = DroneModel(drone.name, STATUS_COLORS[DroneStatus.HEALTHY], size=1.3, parent=self.root)
            BoxCollider(m, center=(0, 0, 0), size=(2.2, 1.2, 2.2))
            m.on_click = (lambda i=drone_id: on_select(i))
            self.models[drone_id] = m
            self.links[drone_id] = Entity(parent=self.root,
                                          model=Mesh(vertices=[Vec3(0, 0, 0), Vec3(0, 0, 0)],
                                                     mode="line", thickness=1.5))
            self.slots[drone_id] = Entity(parent=self.root, model="sphere", scale=0.35,
                                          color=color.rgba(1, 1, 1, 0.25))

        self.selection_ring = Entity(parent=self.root, model="cube", scale=(3.4, 0.02, 3.4),
                                     color=color.rgba(0.3, 0.8, 1.0, 0.45))

    def destroy(self):
        destroy(self.root)

    def update(self, selected_id):
        world = self.world
        doctor = world.doctor

        self.doctor_model.position = v3(doctor.position)
        self.doctor_model.spin_rotors()

        for drone_id, drone in world.workers.items():
            m = self.models[drone_id]
            rec = doctor.records[drone_id]
            m.position = v3(drone.position)
            c = STATUS_COLORS[rec.status]
            m.body.color = c
            m.light.color = c

            if drone.mode in (DroneMode.FALLING, DroneMode.CRASHED):
                m.rotation = Vec3(35, m.rotation_y, 20)       # tumbled
                m.spin = False
                m.body.color = color.rgb(0.25, 0.25, 0.25)
            elif drone.mode == DroneMode.LANDED:
                m.spin = False
            m.spin_rotors()

            # telemetry link line: visible only while the radio works
            link = self.links[drone_id]
            link.enabled = drone.radio_ok and drone.powered and drone_id in doctor.active
            if link.enabled:
                link.model.vertices = [v3(doctor.position), v3(drone.position)]
                link.model.generate()
                link.color = color.rgba(c.r, c.g, c.b, 0.35)

            # target slot (shows where the recovery algorithm wants the drone)
            slot = self.slots[drone_id]
            slot.enabled = drone_id in doctor.active
            if slot.enabled:
                slot.position = v3(doctor.position + doctor.offsets[drone_id])

        sel = world.workers.get(selected_id)
        if sel:
            p = v3(sel.position)
            self.selection_ring.position = Vec3(p.x, max(p.y - 0.15, 0.05), p.z)
        else:
            self.selection_ring.position = Vec3(0, -100, 0)
