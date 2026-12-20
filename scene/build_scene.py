#!/usr/bin/env python3
"""Dari Nol Menjadi Mesin -- procedural inline-four engine, Blender 4.x / bpy.

Self-contained: no external assets, no network, deterministic.
Renders headless with Cycles CPU (GitHub Actions ubuntu-latest, apt blender).

Usage:
  blender -b --factory-startup -noaudio --python scene/build_scene.py -- \
      --start 1 --end 1248 --samples 32 --out frames/
  blender -b --factory-startup -noaudio --python scene/build_scene.py -- \
      --preview --out preview/

Timeline: 1248 frames @ 24 fps = 52 s, 720x1280 vertical.
  1-120    exploded view opening (title / intro narration)
  120-264  blok mesin settles as the foundation
  264-456  piston + batang penghubung + poros engkol assemble
  456-648  kepala silinder + poros nok + katup descend
  648-840  timing, pelumasan (karter/filter oli), pengapian, manifold
  840-912  complete engine
  912-1152 transparent cutaway, engine running (firing order 1-3-4-2)
  1152-1248 opaque hero orbit, closing lines
Narration (48.8 s) starts at 1.5 s in the assembled video.
"""
import argparse
import math
import os
import sys

import bpy
from mathutils import Vector

FPS = 24
TOTAL_FRAMES = 1248
CYL_X = [-0.825, -0.275, 0.275, 0.825]      # cylinder centres along X
CRANK_Z = -0.35                              # crankshaft axis height
CRANK_R = 0.20                               # crank throw (stroke = 0.40)
ROD_L = 0.58                                 # connecting-rod length
PHASE = [0.0, math.pi, math.pi, 0.0]         # inline-four: 1&4 up, 2&3 down
FIRE_DEG = {0: 0, 2: 180, 3: 360, 1: 540}    # firing order 1-3-4-2 over 720 deg
RUN_START, RUN_END = 912, 1152
RUN_REVS = 6.0                               # crank revolutions while running

# ---------------------------------------------------------------- materials
MATS = {}


def mat(name, color, metallic=0.9, roughness=0.35, alpha=1.0, emission=None,
        emission_strength=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if emission is not None:
        # Blender 4.x: "Emission Color" / "Emission Strength"
        for key in ("Emission Color", "Emission"):
            if key in bsdf.inputs:
                bsdf.inputs[key].default_value = (*emission, 1.0)
                break
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    MATS[name] = m
    return m


def make_materials():
    mat("AluminiumCor", (0.62, 0.64, 0.66), 0.85, 0.42)      # cast block/head
    mat("AluminiumCorCut", (0.62, 0.64, 0.66), 0.85, 0.42)   # cutaway-animated
    mat("BajaPoles", (0.78, 0.80, 0.83), 1.0, 0.18)          # polished steel
    mat("BajaGelap", (0.30, 0.31, 0.34), 0.95, 0.38)         # dark steel
    mat("BesiTuang", (0.36, 0.37, 0.39), 0.80, 0.55)         # cast iron
    mat("HitamDoff", (0.07, 0.07, 0.08), 0.40, 0.50)         # valve cover/coils
    mat("HitamCut", (0.07, 0.07, 0.08), 0.40, 0.50)          # cover, cutaway-animated
    mat("AksenMerah", (0.55, 0.05, 0.05), 0.60, 0.35)
    mat("Tembaga", (0.62, 0.32, 0.16), 1.0, 0.30)            # exhaust/copper
    mat("Kuningan", (0.66, 0.50, 0.20), 1.0, 0.32)
    mat("LinerGelap", (0.12, 0.12, 0.13), 0.70, 0.45)        # cylinder bores
    mat("Lantai", (0.80, 0.81, 0.82), 0.0, 0.90)
    mat("Percikan", (0.10, 0.10, 0.10), 0.0, 0.5,
        emission=(1.0, 0.75, 0.25), emission_strength=18.0)


# ---------------------------------------------------------------- helpers
def collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def empty(name, loc=(0, 0, 0), parent=None, coll=None):
    o = bpy.data.objects.new(name, None)
    o.empty_display_type = "PLAIN_AXES"
    o.empty_display_size = 0.08
    o.location = loc
    (coll or bpy.context.scene.collection).objects.link(o)
    if parent:
        o.parent = parent
    return o


def _finish(o, material, parent, coll, bevel=0.0, smooth=False):
    if material:
        o.data.materials.append(MATS[material])
    if bevel > 0:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 2
    if smooth:
        for p in o.data.polygons:
            p.use_smooth = True
    if coll:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    if parent:
        o.parent = parent
    return o


def box(name, loc, dims, material, parent=None, coll=None, bevel=0.015,
        rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    o.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return _finish(o, material, parent, coll, bevel=bevel)


def cyl(name, loc, radius, depth, material, parent=None, coll=None,
        axis="Z", vertices=32, rot=(0, 0, 0)):
    r = {"Z": (0, 0, 0), "X": (0, math.radians(90), 0),
         "Y": (math.radians(90), 0, 0)}[axis]
    r = tuple(r[i] + rot[i] for i in range(3))
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=depth,
                                        vertices=vertices, location=loc,
                                        rotation=r)
    o = bpy.context.object
    o.name = name
    return _finish(o, material, parent, coll, smooth=True)


def torus(name, loc, major, minor, material, parent=None, coll=None,
          rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=major, minor_radius=minor,
                                     major_segments=40, minor_segments=10,
                                     location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    return _finish(o, material, parent, coll, smooth=True)


def tube(name, points, radius, material, parent=None, coll=None, cyclic=False):
    """Polyline tube (manifold runners, chain, springs) via bevelled curve."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 3
    sp = cu.splines.new("POLY")
    sp.points.add(len(points) - 1)
    for p, co in zip(sp.points, points):
        p.co = (*co, 1.0)
    sp.use_cyclic_u = cyclic
    o = bpy.data.objects.new(name, cu)
    (coll or bpy.context.scene.collection).objects.link(o)
    if material:
        cu.materials.append(MATS[material])
    if parent:
        o.parent = parent
    return o


def bolt(name, loc, parent, coll, axis="Z", r=0.028, h=0.035):
    return cyl(name, loc, r, h, "BajaGelap", parent, coll, axis=axis,
               vertices=6)


def key(obj, frame, loc=None, rot=None, scale=None):
    if loc is not None:
        obj.location = loc
        obj.keyframe_insert("location", frame=frame)
    if rot is not None:
        obj.rotation_euler = rot
        obj.keyframe_insert("rotation_euler", frame=frame)
    if scale is not None:
        obj.scale = scale
        obj.keyframe_insert("scale", frame=frame)


def assemble_keys(obj, exploded, start, end, assembled=(0.0, 0.0, 0.0)):
    """Hold exploded pose, then settle into place between start..end."""
    key(obj, 1, loc=exploded)
    key(obj, max(1, start), loc=exploded)
    key(obj, end, loc=assembled)
    key(obj, TOTAL_FRAMES, loc=assembled)


# ---------------------------------------------------------------- engine parts
def build_block(coll):
    g = empty("BlokMesin", coll=coll)
    box("BlokUtama", (0, 0, 0.05), (2.2, 0.9, 1.2), "AluminiumCorCut", g, coll,
        bevel=0.03)
    # deck plate + cylinder bores (dark liners with machined rims)
    box("DekBlok", (0, 0, 0.66), (2.24, 0.94, 0.05), "BajaPoles", g, coll,
        bevel=0.01)
    for i, x in enumerate(CYL_X):
        cyl(f"LinerSilinder{i+1}", (x, 0, 0.60), 0.195, 0.16, "LinerGelap",
            g, coll)
        torus(f"BibirLiner{i+1}", (x, 0, 0.685), 0.195, 0.016, "BajaPoles",
              g, coll)
    # side ribs + main-bearing bulkheads hint + front/rear faces
    for i in range(9):
        x = -1.0 + i * 0.25
        box(f"RusukBlok{i}", (x, -0.465, 0.05), (0.05, 0.04, 0.95),
            "AluminiumCorCut", g, coll, bevel=0.008)
    for sx in (-1.12, 1.12):
        box("MukaBlok", (sx, 0, 0.05), (0.05, 0.86, 1.14),
            "AluminiumCorCut", g, coll, bevel=0.01)
    for i in range(10):  # head bolts around the deck
        x = -1.0 + (i % 5) * 0.5
        y = -0.38 if i < 5 else 0.38
        bolt(f"BautDek{i}", (x, y, 0.70), g, coll)
    assemble_keys(g, (0, 0, 0.45), 120, 264)
    return g


def build_oil_pan(coll):
    g = empty("KarterOli", coll=coll)
    box("KarterAtas", (0, 0, -0.62), (2.05, 0.82, 0.16), "BesiTuang", g, coll,
        bevel=0.03)
    box("KarterBawah", (0.1, 0, -0.82), (1.55, 0.66, 0.26), "BesiTuang", g,
        coll, bevel=0.06)
    bolt("BautPembuangan", (0.65, 0, -0.97), g, coll, r=0.04, h=0.05)
    for i in range(12):
        x = -0.95 + (i % 6) * 0.38
        y = -0.36 if i < 6 else 0.36
        bolt(f"BautKarter{i}", (x, y, -0.53), g, coll, r=0.022, h=0.03)
    # oil filter: blue-ish canister on the front side
    cyl("FilterOli", (0.85, -0.58, -0.35), 0.13, 0.30, "AksenMerah", g, coll,
        axis="Y")
    cyl("FilterOliTutup", (0.85, -0.74, -0.35), 0.115, 0.03, "BajaGelap", g,
        coll, axis="Y")
    assemble_keys(g, (0, -1.20, -0.18), 648, 800)
    return g


def build_crank(coll):
    """Crankshaft group; rotates about X while running. Origin on the axis."""
    g = empty("PorosEngkol", loc=(0, 0, CRANK_Z), coll=coll)
    cyl("JurnalUtama", (0, 0, 0), 0.085, 2.5, "BajaPoles", g, coll, axis="X")
    for i, x in enumerate(CYL_X):
        ph = PHASE[i]
        py, pz = CRANK_R * math.sin(ph), CRANK_R * math.cos(ph)
        # crank pin + two webs/counterweights
        cyl(f"PinEngkol{i+1}", (x, py, pz), 0.07, 0.20, "BajaPoles", g, coll,
            axis="X")
        for dx in (-0.14, 0.14):
            web = box(f"Bandul{i+1}", (x + dx, -py * 0.55, -pz * 0.55),
                      (0.07, 0.42, 0.42), "BajaGelap", g, coll, bevel=0.03)
            web.rotation_euler = (ph, 0, 0)
    for x in (-1.05, -0.55, 0.0, 0.55, 1.05):  # main journals
        cyl("JurnalBesar", (x, 0, 0), 0.105, 0.12, "BajaGelap", g, coll,
            axis="X")
    # flywheel (rear, -X) and front pulley (+X)
    cyl("Flywheel", (-1.38, 0, 0), 0.46, 0.09, "BesiTuang", g, coll, axis="X",
        vertices=48)
    torus("RingGear", (-1.38, 0, 0), 0.46, 0.035, "BajaGelap", g, coll,
          rot=(0, math.radians(90), 0))
    for i in range(6):
        a = i * math.pi / 3
        bolt(f"BautFlywheel{i}", (-1.44, 0.16 * math.sin(a),
                                  0.16 * math.cos(a)), g, coll, axis="X")
    cyl("PuliEngkol", (1.42, 0, 0), 0.30, 0.10, "BajaGelap", g, coll,
        axis="X", vertices=40)
    torus("AlurPuli", (1.42, 0, 0), 0.30, 0.028, "HitamDoff", g, coll,
          rot=(0, math.radians(90), 0))
    bolt("BautPuli", (1.50, 0, 0), g, coll, axis="X", r=0.05, h=0.06)
    # assembly: slides in from the front, axis height kept
    key(g, 1, loc=(0, -1.25, CRANK_Z - 0.25))
    key(g, 300, loc=(0, -1.25, CRANK_Z - 0.25))
    key(g, 456, loc=(0, 0, CRANK_Z))
    key(g, RUN_START, loc=(0, 0, CRANK_Z), rot=(0, 0, 0))
    key(g, TOTAL_FRAMES, loc=(0, 0, CRANK_Z))
    return g


def piston_pin_z(theta, i):
    ph = theta + PHASE[i]
    return CRANK_Z + CRANK_R * math.cos(ph) + math.sqrt(
        ROD_L ** 2 - (CRANK_R * math.sin(ph)) ** 2)


def build_pistons_rods(coll):
    pistons, rods = [], []
    for i, x in enumerate(CYL_X):
        g = empty(f"Piston{i+1}", loc=(x, 0, piston_pin_z(0, i)), coll=coll)
        cyl("MahkotaPiston", (0, 0, 0.10), 0.185, 0.20, "BajaPoles", g, coll,
            vertices=40)
        cyl("SkirtPiston", (0, 0, -0.06), 0.175, 0.14, "AluminiumCor", g,
            coll, vertices=40)
        for j, dz in enumerate((0.17, 0.13, 0.09)):  # piston rings
            torus(f"RingPiston{i+1}_{j}", (0, 0, dz), 0.187, 0.010,
                  "BajaGelap", g, coll)
        cyl("PinPiston", (0, 0, 0), 0.045, 0.30, "BajaGelap", g, coll,
            axis="X")
        pistons.append(g)
        # connecting rod: built along +Z, origin at its midpoint
        rod = empty(f"BatangPenghubung{i+1}", coll=coll)
        box("BatangRod", (0, 0, 0), (0.09, 0.055, ROD_L - 0.10), "BajaGelap",
            rod, coll, bevel=0.02)
        cyl("KepalaRodBesar", (0, 0, -ROD_L / 2), 0.115, 0.10, "BajaGelap",
            rod, coll, axis="X")
        cyl("KepalaRodKecil", (0, 0, ROD_L / 2), 0.075, 0.09, "BajaGelap",
            rod, coll, axis="X")
        bolt("BautRod", (0.07, 0, -ROD_L / 2 - 0.05), rod, coll, axis="X",
             r=0.02, h=0.03)
        rods.append(rod)
    return pistons, rods


def pose_piston_rod(pistons, rods, theta, frame, exploded=0.0):
    """Key piston/rod poses for crank angle theta (exploded: 0..1 lift)."""
    for i, x in enumerate(CYL_X):
        ph = theta + PHASE[i]
        pin = Vector((x, CRANK_R * math.sin(ph),
                      CRANK_Z + CRANK_R * math.cos(ph)))
        pz = piston_pin_z(theta, i)
        lift = exploded * (1.05 + 0.12 * i)
        key(pistons[i], frame, loc=(x, -exploded * 0.25, pz + lift))
        top = Vector((x, -exploded * 0.25, pz + lift))
        bottom = pin + Vector((0, -exploded * 1.0, -exploded * 0.25))
        mid = (top + bottom) / 2
        d = top - bottom
        rods[i].rotation_euler = (math.atan2(-d.y, d.z), 0, 0)
        rods[i].location = mid
        rods[i].keyframe_insert("location", frame=frame)
        rods[i].keyframe_insert("rotation_euler", frame=frame)


def build_head(coll):
    g = empty("KepalaSilinder", coll=coll)
    box("KepalaUtama", (0, 0, 0.82), (2.2, 0.9, 0.34), "AluminiumCorCut", g,
        coll, bevel=0.03)
    for i, x in enumerate(CYL_X):  # combustion-chamber hints on underside
        cyl(f"RuangBakar{i+1}", (x, 0, 0.66), 0.17, 0.04, "LinerGelap", g,
            coll)
    for i in range(9):
        x = -1.0 + i * 0.25
        box(f"RusukKepala{i}", (x, -0.465, 0.82), (0.05, 0.04, 0.26),
            "AluminiumCorCut", g, coll, bevel=0.008)
    assemble_keys(g, (0, 0, 1.00), 456, 600)
    return g


def build_cams_valves(coll):
    cams, valves = [], []
    for side, (y, label) in enumerate(((-0.22, "Intake"), (0.22, "Exhaust"))):
        g = empty(f"PorosNok{label}", loc=(0, y, 1.06), coll=coll)
        cyl("BatangNok", (0, 0, 0), 0.055, 2.45, "BajaPoles", g, coll,
            axis="X")
        for i, x in enumerate(CYL_X):
            for dx in (-0.07, 0.07):  # two lobes per cylinder
                ph = PHASE[i] / 2 + side * 1.9 + (0.5 if dx > 0 else 0.0)
                lobe = cyl(f"Nok{label}{i+1}", (x + dx, 0.035 * math.sin(ph),
                                                0.035 * math.cos(ph)),
                           0.085, 0.045, "BajaGelap", g, coll, axis="X")
                lobe.scale = (1.0, 1.0, 1.25)
        for x in (-1.0, -0.5, 0.0, 0.5, 1.0):
            cyl("JurnalNok", (x, 0, 0), 0.075, 0.09, "BajaGelap", g, coll,
                axis="X")
        key(g, 1, loc=(0, y + (0.5 if side else -0.5), 1.85))
        key(g, 500, loc=(0, y + (0.5 if side else -0.5), 1.85))
        key(g, 648, loc=(0, y, 1.06), rot=(0, 0, 0))
        key(g, RUN_START, loc=(0, y, 1.06), rot=(0, 0, 0))
        key(g, TOTAL_FRAMES, loc=(0, y, 1.06))
        cams.append(g)
    for i, x in enumerate(CYL_X):
        for side, y in enumerate((-0.22, 0.22)):
            g = empty(f"Katup{i+1}_{side}", loc=(x, y, 0), coll=coll)
            cyl("BatangKatup", (0, 0, 0.86), 0.022, 0.34, "BajaPoles", g,
                coll)
            cyl("PayungKatup", (0, 0, 0.70), 0.075, 0.035, "BajaPoles", g,
                coll, vertices=24)
            cyl("RetainerKatup", (0, 0, 1.00), 0.065, 0.03, "BajaGelap", g,
                coll)
            pts = []  # valve spring helix
            for k in range(49):
                a = k / 48 * math.pi * 10
                pts.append((0.062 * math.sin(a), 0.062 * math.cos(a),
                            0.78 + 0.20 * k / 48))
            tube("PerKatup", pts, 0.011, "BajaGelap", g, coll)
            key(g, 1, loc=(x, y + (0.55 if side else -0.55), 0.95))
            key(g, 500, loc=(x, y + (0.55 if side else -0.55), 0.95))
            key(g, 648, loc=(x, y, 0))
            key(g, RUN_START, loc=(x, y, 0))
            key(g, TOTAL_FRAMES, loc=(x, y, 0))
            valves.append(g)
    return cams, valves


def build_cover_ignition(coll):
    g = empty("PenutupKatup", coll=coll)
    box("CoverUtama", (0, 0, 1.24), (2.18, 0.84, 0.26), "HitamCut", g, coll,
        bevel=0.07)
    box("GarisAksenCover", (0, -0.30, 1.38), (1.9, 0.10, 0.02), "AksenMerah",
        g, coll, bevel=0.008)
    for i in range(8):
        x = -0.95 + (i % 4) * 0.63
        y = -0.34 if i < 4 else 0.34
        bolt(f"BautCover{i}", (x, y, 1.39), g, coll, r=0.024, h=0.03)
    cyl("TutupOli", (-0.85, 0.18, 1.42), 0.09, 0.07, "HitamDoff", g, coll)
    assemble_keys(g, (0, 0, 1.25), 700, 840)

    sparks = []
    ig = empty("Pengapian", coll=coll)
    for i, x in enumerate(CYL_X):
        cyl(f"Busi{i+1}", (x, 0, 0.95), 0.035, 0.55, "BajaPoles", ig, coll)
        cyl(f"KeramikBusi{i+1}", (x, 0, 1.28), 0.045, 0.16, "Lantai", ig,
            coll)
        box(f"Koil{i+1}", (x, 0, 1.52), (0.20, 0.20, 0.24), "HitamDoff", ig,
            coll, bevel=0.04)
        box(f"KonektorKoil{i+1}", (x, -0.16, 1.52), (0.10, 0.12, 0.10),
            "BajaGelap", ig, coll, bevel=0.02)
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.055,
                                             location=(x, 0, 0.70))
        s = bpy.context.object
        s.name = f"Percikan{i+1}"
        _finish(s, "Percikan", ig, coll, smooth=True)
        s.scale = (0.001, 0.001, 0.001)
        sparks.append(s)
    assemble_keys(ig, (0, 0, 1.80), 700, 840)
    return g, ig, sparks


def build_timing(coll):
    g = empty("SistemTiming", coll=coll)
    gears = []
    specs = [("GearEngkol", -0.0, CRANK_Z, 0.16),
             ("GearNokIntake", -0.22, 1.06, 0.30),
             ("GearNokExhaust", 0.22, 1.06, 0.30)]
    for name, y, z, r in specs:
        gg = empty(name, loc=(1.30, y, z), coll=coll)
        cyl("GearDisc", (0, 0, 0), r, 0.07, "BajaGelap", gg, coll, axis="X",
            vertices=36)
        cyl("GearHub", (0.05, 0, 0), r * 0.35, 0.06, "BajaPoles", gg, coll,
            axis="X")
        for k in range(12):  # teeth
            a = k * math.pi / 6
            t = box("GigiGear", (0, (r + 0.02) * math.sin(a),
                                 (r + 0.02) * math.cos(a)),
                    (0.06, 0.055, 0.055), "BajaGelap", gg, coll, bevel=0.008)
            t.rotation_euler = (a, 0, 0)
        key(gg, RUN_START, rot=(0, 0, 0))
        key(gg, TOTAL_FRAMES, rot=(0, 0, 0))
        gears.append(gg)
    # chain loop around the three gears (in the YZ plane at x=1.30)
    pts = []
    for k in range(41):
        a = k / 40 * math.pi * 2
        y = 0.34 * math.sin(a)
        z = 0.36 + 0.78 * math.cos(a)
        pts.append((1.30, y, z))
    tube("RantaiTiming", pts, 0.028, "HitamDoff", g, coll, cyclic=True)
    box("PenutupTiming", (1.36, 0, 0.36), (0.06, 0.95, 1.85),
        "AluminiumCorCut", g, coll, bevel=0.04)
    assemble_keys(g, (1.15, 0, 0.25), 648, 800)
    # gears are children of scene, not of g: move them with the same keys
    for gg in gears:
        base = Vector(gg.location)
        key(gg, 1, loc=base + Vector((1.15, 0, 0.25)))
        key(gg, 648, loc=base + Vector((1.15, 0, 0.25)))
        key(gg, 800, loc=base)
        key(gg, TOTAL_FRAMES, loc=base)
    return g, gears


def build_manifolds(coll):
    gi = empty("ManifoldIntake", coll=coll)
    cyl("PlenumIntake", (0, 0.88, 1.02), 0.17, 1.9, "AluminiumCor", gi, coll,
        axis="X", vertices=28)
    for i, x in enumerate(CYL_X):
        tube(f"RunnerIntake{i+1}",
             [(x, 0.45, 0.88), (x, 0.72, 0.92), (x, 0.86, 1.0)],
             0.085, "AluminiumCor", gi, coll)
    cyl("ThrottleBody", (1.12, 0.88, 1.02), 0.14, 0.22, "BajaGelap", gi,
        coll, axis="X")
    assemble_keys(gi, (0, 1.05, 0.55), 648, 820)

    ge = empty("ManifoldExhaust", coll=coll)
    for i, x in enumerate(CYL_X):
        tube(f"RunnerExhaust{i+1}",
             [(x, -0.45, 0.82), (x, -0.78, 0.72),
              (x * 0.55, -0.88, 0.30), (0.15, -0.88, 0.02)],
             0.075, "Tembaga", ge, coll)
    cyl("KolektorExhaust", (0.15, -0.88, -0.18), 0.11, 0.42, "Tembaga", ge,
        coll)
    assemble_keys(ge, (0, -1.05, 0.35), 648, 820)
    return gi, ge


# ---------------------------------------------------------------- scene setup
def build_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    make_materials()
    coll = collection("MesinInline4")

    build_block(coll)
    build_oil_pan(coll)
    crank = build_crank(coll)
    pistons, rods = build_pistons_rods(coll)
    build_head(coll)
    cams, valves = build_cams_valves(coll)
    _cover, _ign, sparks = build_cover_ignition(coll)
    _timing, gears = build_timing(coll)
    build_manifolds(coll)

    # piston/rod assembly keys, then running keys
    for frame, expl in ((1, 1.0), (300, 1.0), (456, 0.0), (RUN_START, 0.0)):
        pose_piston_rod(pistons, rods, 0.0, frame, exploded=expl)
    steps = 60
    for s in range(steps + 1):
        f = RUN_START + round((RUN_END - RUN_START) * s / steps)
        theta = RUN_REVS * 2 * math.pi * s / steps
        pose_piston_rod(pistons, rods, theta, f, exploded=0.0)
        key(crank, f, rot=(theta, 0, 0))
        for c in cams:
            key(c, f, rot=(theta / 2, 0, 0))
        key(gears[0], f, rot=(theta, 0, 0))
        for gg in gears[1:]:
            key(gg, f, rot=(theta / 2, 0, 0))
        for i, v in enumerate(valves):
            cyl_i, side = divmod(i, 2)
            lift = max(0.0, math.sin(theta / 2 + PHASE[cyl_i] / 2
                                     + side * 1.9)) ** 3 * 0.07
            key(v, f, loc=(CYL_X[cyl_i], -0.22 if side == 0 else 0.22,
                           -lift))
        deg = math.degrees(theta) % 720
        for i, sp in enumerate(sparks):
            d = min(abs(deg - FIRE_DEG[i]), 720 - abs(deg - FIRE_DEG[i]))
            sc = 1.6 if d < 14 else 0.001
            key(sp, f, scale=(sc, sc, sc))
    # after running: settle back to assembled rest pose for the hero shot
    pose_piston_rod(pistons, rods, 0.0, TOTAL_FRAMES, exploded=0.0)
    for sp in sparks:
        key(sp, TOTAL_FRAMES, scale=(0.001, 0.001, 0.001))

    # cutaway: fade block/head/cover/timing-cover material alpha
    for mat_name in ("AluminiumCorCut", "HitamCut"):
        alpha = MATS[mat_name].node_tree.nodes[
            "Principled BSDF"].inputs["Alpha"]
        for frame, val in ((1, 1.0), (880, 1.0), (RUN_START, 0.16),
                           (RUN_END, 0.16), (1190, 1.0),
                           (TOTAL_FRAMES, 1.0)):
            alpha.default_value = val
            alpha.keyframe_insert("default_value", frame=frame)

    # studio: floor, world, lights
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, -1.28))
    floor = bpy.context.object
    floor.name = "LantaiStudio"
    floor.data.materials.append(MATS["Lantai"])
    world = bpy.data.worlds.new("Studio")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (0.82, 0.83, 0.84, 1.0)
    bg.inputs[1].default_value = 0.85

    def area_light(name, loc, energy, size, color=(1, 1, 1)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = energy
        ld.shape = "RECTANGLE"
        ld.size = size
        ld.size_y = size * 0.6
        ld.color = color
        o = bpy.data.objects.new(name, ld)
        scene.collection.objects.link(o)
        o.location = loc
        target = empty(name + "Target", loc=(0, 0, 0.2))
        con = o.constraints.new("TRACK_TO")
        con.target = target
        con.track_axis = "TRACK_NEGATIVE_Z"
        con.up_axis = "UP_Y"
        return o

    area_light("KeyLight", (4.5, -4.5, 6.0), 900, 5.0)
    area_light("FillLight", (-5.0, -3.0, 3.0), 320, 4.0, (0.92, 0.96, 1.0))
    area_light("RimLight", (-2.0, 5.0, 5.5), 650, 3.5)

    # camera: slow orbit sway + gentle zoom, headroom for title/subtitles
    cam_data = bpy.data.cameras.new("Kamera")
    cam_data.lens = 52
    cam = bpy.data.objects.new("Kamera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    target = empty("TargetKamera", loc=(0, 0, 0.25))
    con = cam.constraints.new("TRACK_TO")
    con.target = target
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    # (frame, azimuth_deg from -Y toward +X, elevation_deg, distance)
    cam_keys = [(1, 34, 20, 8.1), (264, 26, 22, 6.8), (456, 40, 24, 6.4),
                (648, 24, 22, 6.4), (840, 36, 20, 6.0), (912, 30, 24, 5.7),
                (1032, 44, 26, 5.7), (1152, 30, 22, 5.9),
                (TOTAL_FRAMES, 38, 20, 6.3)]
    for frame, az, el, dist in cam_keys:
        azr, elr = math.radians(az), math.radians(el)
        loc = (dist * math.cos(elr) * math.sin(azr),
               -dist * math.cos(elr) * math.cos(azr),
               0.25 + dist * math.sin(elr))
        key(cam, frame, loc=loc)

    # render settings
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.05
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1280
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.image_settings.file_format = "PNG"
    scene.frame_start = 1
    scene.frame_end = TOTAL_FRAMES
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "Medium High Contrast"
    except Exception:
        pass
    print(f"SCENE OK: {len(bpy.data.objects)} objects, "
          f"{len(bpy.data.materials)} materials")
    return scene


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=TOTAL_FRAMES)
    ap.add_argument("--samples", type=int, default=32)
    ap.add_argument("--out", default="frames")
    ap.add_argument("--preview", action="store_true",
                    help="render 6 low-res stills to verify the scene")
    args = ap.parse_args(argv)

    scene = build_scene()
    os.makedirs(args.out, exist_ok=True)
    if args.preview:
        scene.cycles.samples = 8
        scene.render.resolution_percentage = 50
        for frame in (60, 300, 540, 760, 1000, 1220):
            scene.frame_set(frame)
            scene.render.filepath = os.path.join(
                args.out, f"preview_{frame:04d}.png")
            bpy.ops.render.render(write_still=True)
            print(f"PREVIEW frame {frame} done")
        return
    scene.cycles.samples = args.samples
    scene.frame_start = args.start
    scene.frame_end = args.end
    scene.render.filepath = os.path.join(args.out, "frame_####.png")
    bpy.ops.render.render(animation=True)
    print(f"RENDER OK frames {args.start}-{args.end} "
          f"samples={args.samples} -> {args.out}")


if __name__ == "__main__":
    main()
