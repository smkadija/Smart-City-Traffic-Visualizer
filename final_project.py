    #!/usr/bin/env python3
    """
    UrbanFlow 3D - Smart City Traffic Visualizer  (visual redesign)
    Track C | Game & Graphics | CSE, LU

    Python + PyOpenGL + GLUT, legacy fixed-function pipeline. No other dependencies.
    Run:  python urbanflow_3d.py        (set URBANFLOW_DEBUG=1 to keep PyOpenGL error checking on)

    CONTROLS
      Mouse drag / arrows : orbit camera      Wheel / PgUp PgDn : zoom
      1 Hero  2 Aerial  3 Street level  4 Follow vehicle  5 Cinematic rail   (smooth transitions)
      TAB next vehicle to follow             Q  quality  HIGH / MEDIUM / LOW
      N day/night   T auto day-night cycle   W rain + lightning   A adaptive / fixed signals
      E ambulance (signal pre-emption)       [ ] traffic density
      M minimap  H help  P pause  R reset  S screenshot  ESC quit

    CG TECHNIQUES (see also the README text in the delivery message)
      1 Primitives     : boxes, quads, fans, strips, quadrics, lofted + lathed meshes everywhere
      2 Transformations: glTranslate/Rotate/Scale, planar shadow matrix, mirror (scale -1) reflections,
                         wheel spin, camera rail, billboards
      3 Colour & light : Gouraud shading, 7 lights, specular materials, fog, procedural textures,
                         sphere-map reflections, stencil-masked shadows and wet-road reflections
      4 Bezier curves  : car roofs + wheel tyre profile, lathe tower, lamp arms, palm trunks/fronds,
                         park paths, turn arrows, bus-shelter roof, camera rail
      5 Cohen-Sutherland: box-junction hatching, minimap sensor rays / camera frustum
    """
    import os
    import sys
    import math
    import random
    import time
    from collections import deque

    import OpenGL
    if not os.environ.get("URBANFLOW_DEBUG"):
        OpenGL.ERROR_CHECKING = False      # much faster display-list building
        OpenGL.ERROR_LOGGING = False
    from OpenGL.GL import *
    from OpenGL.GLU import *
    from OpenGL.GLUT import *

    # =====================================================================
    #  CONFIG
    # =====================================================================
    WIN_W, WIN_H = 1280, 780

    # road cross-section (metres, measured from the centre line of each arm)
    MEDIAN_HALF = 1.4        # raised median / planted divider
    LANE = 3.2               # centre of the simulated through-lane
    ROAD_HALF = 8.4          # kerb line
    WALK_OUT = 13.0          # outer edge of the sidewalk
    SIDEWALK_H = 0.16
    SHADOW_Y = 0.19
    CORNER_R = 5.0           # kerb return radius
    DRIVE_LEFT = True        # Bangladesh drives on the left. False = right-hand traffic.
    LS = -1.0 if DRIVE_LEFT else 1.0
    STOP_P = -14.6           # stop line (front bumper), along travel direction
    ZEB0, ZEB1 = 10.0, 13.4  # zebra crossing distance from the centre
    CROSS_C = 0.5 * (ZEB0 + ZEB1)
    ROAD_END = 125.0
    SPAWN_P = -ROAD_END
    FLY_Z, FLY_Y = -60.0, 10.5   # flyover axis (parallel to X) and deck height

    # approach: 0 eastbound(+x) 1 westbound(-x) 2 "southbound"(+z) 3 "northbound"(-z)
    APP = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    APP_NAME = ["Eastbound", "Westbound", "Southbound", "Northbound"]

    ACC, COMF, BRAKE, MIN_GAP = 3.2, 3.0, 7.0, 2.0
    YELLOW_T, ALLRED_T = 2.5, 1.6
    MIN_GREEN, MAX_GREEN, FIXED_GREEN = 6.0, 16.0, 9.0
    PED_SPEED = 2.6

    PALETTE = [(0.78, 0.10, 0.10), (0.10, 0.28, 0.72), (0.92, 0.72, 0.10), (0.08, 0.52, 0.30),
               (0.82, 0.82, 0.86), (0.07, 0.07, 0.09), (0.90, 0.42, 0.06), (0.35, 0.36, 0.40)]

    # per-kind data: L length, W width, v speed range, r wheel radius, wheels (x), lights
    KIND = {
        "sedan": dict(L=4.55, W=1.82, v=(9.0, 12.0), r=0.33, wx=[1.42, -1.38], hl_x=2.27, hl_y=0.70, hl_z=0.62),
        "hatch": dict(L=3.95, W=1.76, v=(9.0, 12.0), r=0.31, wx=[1.22, -1.18], hl_x=1.97, hl_y=0.68, hl_z=0.60),
        "bus":   dict(L=11.0, W=2.55, v=(7.0, 9.0), r=0.52, wx=[3.55, -3.35], hl_x=5.5, hl_y=0.95, hl_z=0.95),
        "truck": dict(L=8.6, W=2.40, v=(7.5, 10.0), r=0.50, wx=[2.95, -1.55, -2.85], hl_x=4.3, hl_y=0.95, hl_z=0.85),
        "amb":   dict(L=5.9, W=2.10, v=(15.0, 17.0), r=0.40, wx=[1.95, -1.85], hl_x=2.95, hl_y=0.85, hl_z=0.78),
    }
    CAR_COLORS = {"sedan": 8, "hatch": 8, "bus": 4, "truck": 4, "amb": 1}


    # =====================================================================
    #  STATE / GLOBALS
    # =====================================================================
    class _State:
        pass


    S = _State()
    Q = None                                  # GLU quadric
    TEX = {}                                  # texture ids
    L = {}                                    # display lists by name
    VEH_LISTS = {}                            # (kind, colour index) -> list id
    VEH_GLASS = {}                            # kind -> glass-only list
    VEH_MASS = {}                             # kind -> list (same as body, for shadows)
    LAMPS = []                                # junction lamp heads that act as GL lights
    LAMPS_ALL = []                            # every street-lamp head (bulbs, light pools)
    SIG_HEADS = []                            # (x, y, z, theta) per approach (lamp sets)
    BUILD_BOXES = []                          # (x0, z0, x1, z1, h) for camera collision
    PARKED = []                               # static parked vehicles
    FLY_CARS = []                             # ghost traffic on the flyover
    TREES = []                                # (list id, x, z, scale, y) for shadow blobs
    BILLBOARDS = []                           # animated emissive screens
    QUALITY_NAMES = ["LOW", "MEDIUM", "HIGH"]
    # =====================================================================
    #  SMALL MATH HELPERS
    # =====================================================================
    def lerp(a, b, t):
        return a + (b - a) * t


    def lerp3(a, b, t):
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


    def smooth(a, b, x):
        t = max(0.0, min(1.0, (x - a) / (b - a)))
        return t * t * (3 - 2 * t)


    def world(ap, p, lat):
        """(progress along approach, lateral offset to the driver's right) -> world (x, z)"""
        dx, dz = APP[ap]
        return dx * p - dz * lat, dz * p + dx * lat


    def heading_deg(dx, dz):
        return math.degrees(math.atan2(-dz, dx))


    # ---- Bezier (technique 4) -------------------------------------------
    def bezier(p0, p1, p2, p3, n=12):
        pts = []
        for i in range(n + 1):
            t = i / n
            m = 1 - t
            x = m ** 3 * p0[0] + 3 * m * m * t * p1[0] + 3 * m * t * t * p2[0] + t ** 3 * p3[0]
            y = m ** 3 * p0[1] + 3 * m * m * t * p1[1] + 3 * m * t * t * p2[1] + t ** 3 * p3[1]
            pts.append((x, y))
        return pts


    # ---- Cohen-Sutherland (technique 5) ---------------------------------
    def _oc(x, y, x0, x1, y0, y1):
        c = 0
        if x < x0:
            c |= 1
        elif x > x1:
            c |= 2
        if y < y0:
            c |= 4
        elif y > y1:
            c |= 8
        return c


    def cs_clip(x0, y0, x1, y1, bx0, bx1, by0, by1):
        c0 = _oc(x0, y0, bx0, bx1, by0, by1)
        c1 = _oc(x1, y1, bx0, bx1, by0, by1)
        while True:
            if not (c0 | c1):
                return x0, y0, x1, y1
            if c0 & c1:
                return None
            co = c0 if c0 else c1
            if co & 8:
                x = x0 + (x1 - x0) * (by1 - y0) / (y1 - y0 + 1e-9)
                y = float(by1)
            elif co & 4:
                x = x0 + (x1 - x0) * (by0 - y0) / (y1 - y0 + 1e-9)
                y = float(by0)
            elif co & 2:
                y = y0 + (y1 - y0) * (bx1 - x0) / (x1 - x0 + 1e-9)
                x = float(bx1)
            else:
                y = y0 + (y1 - y0) * (bx0 - x0) / (x1 - x0 + 1e-9)
                x = float(bx0)
            if co == c0:
                x0, y0 = x, y
                c0 = _oc(x0, y0, bx0, bx1, by0, by1)
            else:
                x1, y1 = x, y
                c1 = _oc(x1, y1, bx0, bx1, by0, by1)


    # =====================================================================
    #  3D PRIMITIVES  (technique 1)
    # =====================================================================
    def box(x0, y0, z0, x1, y1, z1):
        glBegin(GL_QUADS)
        glNormal3f(0, 0, 1)
        glVertex3f(x0, y0, z1); glVertex3f(x1, y0, z1); glVertex3f(x1, y1, z1); glVertex3f(x0, y1, z1)
        glNormal3f(0, 0, -1)
        glVertex3f(x1, y0, z0); glVertex3f(x0, y0, z0); glVertex3f(x0, y1, z0); glVertex3f(x1, y1, z0)
        glNormal3f(1, 0, 0)
        glVertex3f(x1, y0, z1); glVertex3f(x1, y0, z0); glVertex3f(x1, y1, z0); glVertex3f(x1, y1, z1)
        glNormal3f(-1, 0, 0)
        glVertex3f(x0, y0, z0); glVertex3f(x0, y0, z1); glVertex3f(x0, y1, z1); glVertex3f(x0, y1, z0)
        glNormal3f(0, 1, 0)
        glVertex3f(x0, y1, z1); glVertex3f(x1, y1, z1); glVertex3f(x1, y1, z0); glVertex3f(x0, y1, z0)
        glNormal3f(0, -1, 0)
        glVertex3f(x0, y0, z0); glVertex3f(x1, y0, z0); glVertex3f(x1, y0, z1); glVertex3f(x0, y0, z1)
        glEnd()


    def vquad_z(x0, x1, y0, y1, z, nz):
        glNormal3f(0, 0, nz)
        glBegin(GL_QUADS)
        glVertex3f(x0, y0, z); glVertex3f(x1, y0, z); glVertex3f(x1, y1, z); glVertex3f(x0, y1, z)
        glEnd()


    def vquad_x(z0, z1, y0, y1, x, nx):
        glNormal3f(nx, 0, 0)
        glBegin(GL_QUADS)
        glVertex3f(x, y0, z0); glVertex3f(x, y0, z1); glVertex3f(x, y1, z1); glVertex3f(x, y1, z0)
        glEnd()


    def flat(x0, z0, x1, z1, y):
        glNormal3f(0, 1, 0)
        glBegin(GL_QUADS)
        glVertex3f(x0, y, z1); glVertex3f(x1, y, z1); glVertex3f(x1, y, z0); glVertex3f(x0, y, z0)
        glEnd()


    def wquad(ap, p0, p1, l0, l1, y):
        """flat quad given in approach coordinates"""
        a = world(ap, p0, l0)
        b = world(ap, p1, l0)
        c = world(ap, p1, l1)
        d = world(ap, p0, l1)
        glNormal3f(0, 1, 0)
        glBegin(GL_QUADS)
        for q in (a, b, c, d):
            glVertex3f(q[0], y, q[1])
        glEnd()


    def vcyl(x, y, z, r, h, slices=12):
        glPushMatrix()
        glTranslatef(x, y, z)
        glRotatef(-90, 1, 0, 0)
        gluCylinder(Q, r, r, h, slices, 1)
        glPopMatrix()


    def sphere_at(x, y, z, r):
        glPushMatrix()
        glTranslatef(x, y, z)
        glScalef(r, r, r)
        glCallList(SPH)
        glPopMatrix()


    def tube(a, b, r, sl=8):
        vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        L = math.sqrt(vx * vx + vy * vy + vz * vz)
        if L < 1e-6:
            return
        glPushMatrix()
        glTranslatef(a[0], a[1], a[2])
        ax, ay = -vy, vx
        ang = math.degrees(math.acos(max(-1.0, min(1.0, vz / L))))
        if abs(ax) + abs(ay) > 1e-9:
            glRotatef(ang, ax, ay, 0)
        elif vz < 0:
            glRotatef(180, 1, 0, 0)
        gluCylinder(Q, r, r, L, sl, 1)
        glPopMatrix()


    def emit(c, k=1.0):
        glMaterialfv(GL_FRONT_AND_BACK, GL_EMISSION, (c[0] * k, c[1] * k, c[2] * k, 1.0))




    # =====================================================================
    #  PROCEDURAL TEXTURES  (pure Python, generated at start-up)
    # =====================================================================
    SPH = None


    class Img:
        def __init__(self, w, h, fill=(0, 0, 0), alpha=False):
            self.w, self.h, self.ch = w, h, (4 if alpha else 3)
            self.b = bytearray(bytes(fill if not alpha else tuple(fill) + (255,)) * (w * h))

        def rect(self, x0, y0, x1, y1, c):
            x0 = max(0, int(x0)); x1 = min(self.w, int(x1)); y0 = max(0, int(y0)); y1 = min(self.h, int(y1))
            if x1 <= x0 or y1 <= y0:
                return
            c = tuple(max(0, min(255, int(v))) for v in c)
            row = bytes(c) * (x1 - x0)
            n = len(row)
            for y in range(y0, y1):
                o = (y * self.w + x0) * 3
                self.b[o:o + n] = row

        def vgrad(self, x0, y0, x1, y1, c0, c1):
            n = max(1, int(y1) - int(y0))
            for i, y in enumerate(range(int(y0), int(y1))):
                t = i / n
                self.rect(x0, y, x1, y + 1, tuple(c0[k] + (c1[k] - c0[k]) * t for k in range(3)))

        def noise(self, amp, seed=1):
            rng = random.Random(seed)
            b = self.b
            rb = rng.randbytes(self.w * self.h) if hasattr(rng, "randbytes") else bytes(rng.getrandbits(8) for _ in range(self.w * self.h))
            for i in range(self.w * self.h):
                d = (rb[i] - 128) * amp // 128
                o = i * 3
                for k in (0, 1, 2):
                    v = b[o + k] + d
                    b[o + k] = 0 if v < 0 else (255 if v > 255 else v)

        def blot(self, cx, cy, r, c, a):
            for y in range(int(cy - r), int(cy + r) + 1):
                if not 0 <= y < self.h:
                    continue
                for x in range(int(cx - r), int(cx + r) + 1):
                    if not 0 <= x < self.w:
                        continue
                    d = ((x - cx) ** 2 + (y - cy) ** 2) / (r * r)
                    if d < 1:
                        k = a * (1 - d)
                        o = (y * self.w + x) * 3
                        for i in (0, 1, 2):
                            self.b[o + i] = int(self.b[o + i] * (1 - k) + c[i] * k)


    def upload(img, mip=True, repeat=True):
        tid = int(glGenTextures(1))
        glBindTexture(GL_TEXTURE_2D, tid)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
        wrap = GL_REPEAT if repeat else GL_CLAMP_TO_EDGE
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, wrap)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, wrap)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        fmt = GL_RGBA if img.ch == 4 else GL_RGB
        if mip:
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
            try:
                glTexParameterf(GL_TEXTURE_2D, 0x84FE, 8.0)       # anisotropic filtering if present
            except Exception:
                pass
            gluBuild2DMipmaps(GL_TEXTURE_2D, img.ch, img.w, img.h, fmt, GL_UNSIGNED_BYTE, bytes(img.b))
        else:
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexImage2D(GL_TEXTURE_2D, 0, img.ch, img.w, img.h, 0, fmt, GL_UNSIGNED_BYTE, bytes(img.b))
        return tid


    def sc(c, k):
        return tuple(max(0, min(255, int(v * k))) for v in c)


    def tex_glass(seed):
        rng = random.Random(seed)
        d = Img(256, 256, (58, 64, 72))
        e = Img(256, 256)
        for f in range(4):
            for b in range(4):
                x0, y0 = b * 64, f * 64
                t = rng.randint(-14, 14)
                d.vgrad(x0 + 3, y0 + 17, x0 + 61, y0 + 62, (34 + t // 2, 64 + t // 2, 92 + t // 2), (84 + t, 132 + t, 166 + t))
                d.rect(x0 + 3, y0 + 2, x0 + 61, y0 + 15, (50, 62, 76))
                d.rect(x0 + 3, y0 + 15, x0 + 61, y0 + 17, (150, 160, 170))
                d.rect(x0 + 10, y0 + 24, x0 + 15, y0 + 58, (118 + t, 160 + t, 184 + t))
                if rng.random() < 0.40:
                    e.rect(x0 + 3, y0 + 17, x0 + 61, y0 + 62, sc((255, 224, 152), rng.uniform(0.55, 1.0)))
        return d, e


    def tex_res(seed):
        rng = random.Random(seed)
        d = Img(256, 256, (214, 196, 170))
        d.noise(10, seed)
        e = Img(256, 256)
        lights = [(255, 214, 140), (255, 238, 196), (186, 216, 255)]
        for f in range(4):
            y0 = f * 64
            d.rect(0, y0, 256, y0 + 5, (160, 150, 136))
            d.rect(0, y0 + 5, 256, y0 + 7, (190, 178, 158))
            for b in range(4):
                x0 = b * 64
                d.rect(x0 + 13, y0 + 15, x0 + 51, y0 + 55, (238, 234, 224))
                d.vgrad(x0 + 16, y0 + 18, x0 + 48, y0 + 52, (28, 44, 62), (86, 118, 146))
                d.rect(x0 + 31, y0 + 18, x0 + 33, y0 + 52, (232, 228, 218))
                d.rect(x0 + 11, y0 + 12, x0 + 53, y0 + 15, (150, 142, 130))
                if rng.random() < 0.45:
                    e.rect(x0 + 16, y0 + 18, x0 + 48, y0 + 52, sc(rng.choice(lights), rng.uniform(0.6, 1.0)))
        return d, e


    def tex_office(seed):
        rng = random.Random(seed)
        d = Img(256, 256, (178, 180, 178))
        d.noise(9, seed)
        e = Img(256, 256)
        for f in range(4):
            y0 = f * 64
            d.vgrad(0, y0 + 14, 256, y0 + 52, (38, 66, 92), (96, 142, 170))
            for m in range(0, 256, 32):
                d.rect(m, y0 + 14, m + 3, y0 + 52, (122, 128, 132))
            d.rect(0, y0 + 52, 256, y0 + 56, (118, 122, 124))
            d.rect(0, y0 + 10, 256, y0 + 14, (104, 108, 110))
            for s in range(8):
                if rng.random() < 0.48:
                    e.rect(s * 32 + 3, y0 + 14, s * 32 + 32, y0 + 52, sc((255, 232, 172), rng.uniform(0.6, 1.0)))
        return d, e


    def tex_shop(seed):
        rng = random.Random(seed)
        d = Img(256, 128, (72, 68, 64))
        e = Img(256, 128)
        d.rect(0, 0, 256, 10, (50, 48, 48))
        for p in range(4):
            x0 = p * 64
            d.rect(x0, 10, x0 + 64, 92, (28, 28, 32))
            d.vgrad(x0 + 3, 12, x0 + 61, 90, (96, 124, 146), (156, 190, 210))
            e.rect(x0 + 3, 12, x0 + 61, 90, sc((255, 232, 190), rng.uniform(0.5, 0.9)))
        cols = [(196, 40, 40), (40, 110, 190), (230, 170, 30), (40, 150, 90)]
        sg = rng.choice(cols)
        d.rect(0, 94, 256, 126, sc(sg, 0.8))
        d.rect(6, 98, 250, 122, sg)
        for k in range(6):
            d.rect(14 + k * 40, 104, 40 + k * 40, 116, (245, 245, 240))
            e.rect(14 + k * 40, 104, 40 + k * 40, 116, (255, 255, 250))
        e.rect(6, 98, 250, 104, sc(sg, 0.9))
        e.rect(6, 116, 250, 122, sc(sg, 0.9))
        return d, e


    def tex_brick(seed):
        rng = random.Random(seed)
        d = Img(128, 128, (196, 186, 176))
        e = Img(128, 128)
        for r in range(16):
            off = (r % 2) * 8
            for c in range(-1, 9):
                sh = rng.randint(-14, 14)
                d.rect(c * 16 + off + 1, r * 8 + 1, c * 16 + off + 15, r * 8 + 7, (160 + sh, 84 + sh // 2, 62 + sh // 2))
        for b in range(2):
            x0 = b * 64
            d.rect(x0 + 6, 30, x0 + 16, 98, (52, 98, 70))
            d.rect(x0 + 48, 30, x0 + 58, 98, (52, 98, 70))
            d.rect(x0 + 15, 32, x0 + 49, 100, (232, 228, 216))
            d.vgrad(x0 + 18, 36, x0 + 46, 96, (28, 40, 56), (92, 124, 150))
            d.rect(x0 + 31, 36, x0 + 33, 96, (232, 228, 216))
            d.rect(x0 + 12, 26, x0 + 52, 30, (150, 144, 134))
            if rng.random() < 0.6:
                e.rect(x0 + 18, 36, x0 + 46, 96, sc((255, 214, 140), rng.uniform(0.6, 1.0)))
        return d, e


    def tex_asphalt(seed, tracks=True):
        rng = random.Random(seed)
        d = Img(256, 256, (50, 51, 54) if tracks else (60, 61, 64))
        d.noise(16, seed)
        for _ in range(26):
            d.blot(rng.randint(0, 255), rng.randint(0, 255), rng.randint(6, 26), (28, 28, 30) if rng.random() < 0.6 else (78, 78, 80), rng.uniform(0.10, 0.28))
        if tracks:
            for cu in (37, 95, 157, 216):
                for x in range(cu - 14, cu + 15):
                    k = 1 - abs(x - cu) / 14.0
                    d.rect(x, 0, x + 1, 256, (int(50 - 16 * k), int(51 - 16 * k), int(54 - 16 * k)))
            for _ in range(6):
                d.blot(rng.choice((37, 95, 157, 216)) + rng.randint(-6, 6), rng.randint(0, 255), rng.randint(5, 9), (14, 14, 14), 0.5)
        x, y = rng.randint(0, 255), rng.randint(0, 255)
        for _ in range(40):                                       # hairline cracks
            d.rect(x, y, x + 2, y + 1, (30, 30, 32))
            x = (x + rng.randint(-1, 3)) % 256
            y = (y + rng.randint(-2, 2)) % 256
        for _ in range(300):
            x, y = rng.randint(0, 255), rng.randint(0, 255)
            d.rect(x, y, x + 1, y + 1, (96, 96, 98))
        return d


    def tex_paving(seed):
        rng = random.Random(seed)
        d = Img(128, 128, (112, 110, 106))
        for r in range(8):
            for c in range(4):
                sh = rng.randint(-14, 14)
                x0 = c * 32 + (r % 2) * 16
                d.rect(x0 + 1, r * 16 + 1, x0 + 31, r * 16 + 15, (170 + sh, 162 + sh, 150 + sh))
                if x0 + 32 > 128:
                    d.rect(0, r * 16 + 1, x0 + 31 - 128, r * 16 + 15, (170 + sh, 162 + sh, 150 + sh))
        d.noise(8, seed)
        return d


    def tex_grass(seed):
        rng = random.Random(seed)
        d = Img(128, 128, (58, 120, 46))
        d.noise(22, seed)
        for _ in range(220):
            x, y = rng.randint(0, 127), rng.randint(0, 120)
            c = (30 + rng.randint(0, 25), 90 + rng.randint(0, 50), 28 + rng.randint(0, 20))
            d.rect(x, y, x + 1, y + rng.randint(3, 7), c)
        for _ in range(10):
            d.blot(rng.randint(0, 127), rng.randint(0, 127), rng.randint(8, 18), (80, 138, 52), 0.25)
        return d


    def tex_concrete(seed):
        d = Img(128, 128, (168, 168, 163))
        d.noise(14, seed)
        for y in (0, 32, 64, 96):
            d.rect(0, y, 128, y + 1, (128, 128, 124))
        rng = random.Random(seed)
        for _ in range(8):
            d.blot(rng.randint(0, 127), rng.randint(0, 127), rng.randint(6, 16), (110, 108, 100), 0.25)
        return d


    def tex_roof(seed):
        rng = random.Random(seed)
        d = Img(128, 128, (170, 86, 60))
        for r in range(16):
            sh = rng.randint(-12, 12)
            d.rect(0, r * 8, 128, r * 8 + 7, (176 + sh, 90 + sh // 2, 62 + sh // 2))
            d.rect(0, r * 8 + 7, 128, r * 8 + 8, (90, 44, 32))
            for c in range(0, 128, 12):
                d.rect(c, r * 8, c + 1, r * 8 + 7, (130, 64, 46))
        return d


    def tex_ad(seed):
        rng = random.Random(seed)
        d = Img(128, 64, (30, 30, 60))
        d.vgrad(0, 0, 128, 64, (20, 40, 110), (230, 90, 60))
        for _ in range(7):
            d.blot(rng.randint(0, 127), rng.randint(0, 63), rng.randint(8, 22), rng.choice([(255, 220, 80), (80, 220, 255), (255, 255, 255)]), 0.6)
        d.rect(10, 40, 118, 46, (250, 250, 250))
        d.rect(10, 50, 80, 54, (250, 250, 250))
        return d


    def tex_env():
        """sphere-map environment: sky gradient above the horizon, dark ground below"""
        n = 128
        d = Img(n, n, (0, 0, 0))
        for y in range(n):
            for x in range(n):
                nx, ny = (x + 0.5) / n * 2 - 1, (y + 0.5) / n * 2 - 1
                r2 = nx * nx + ny * ny
                if r2 > 1.0:
                    continue
                nz = math.sqrt(1 - r2)
                ry = 2 * nz * ny
                if ry > 0:
                    t = min(1.0, ry)
                    c = (int(210 - 110 * t), int(225 - 80 * t), int(245 - 30 * t))
                    if 0.30 < nx < 0.62 and 0.42 < ny < 0.76:
                        c = (255, 250, 235)
                else:
                    t = min(1.0, -ry)
                    c = (int(120 - 70 * t), int(124 - 70 * t), int(120 - 74 * t))
                o = (y * n + x) * 3
                d.b[o:o + 3] = bytes(c)
        return d


    def tex_cloud():
        d = Img(128, 128, (255, 255, 255), alpha=True)
        rng = random.Random(7)
        blobs = [(64 + rng.uniform(-30, 30), 62 + rng.uniform(-9, 9), rng.uniform(14, 26)) for _ in range(9)]
        for y in range(128):
            for x in range(128):
                a = 0.0
                for (bx, by, br) in blobs:
                    dd = ((x - bx) ** 2 + (y - by) ** 2) / (br * br)
                    if dd < 4:
                        a += math.exp(-dd * 1.3)
                a = min(1.0, a)
                sh = 255 - int(55 * (1 - y / 128.0))
                o = (y * 128 + x) * 4
                d.b[o:o + 4] = bytes((sh, sh, min(255, sh + 6), int(a * 235)))
        return d


    def build_textures():
        for name, fn, seed in (("glass", tex_glass, 11), ("res", tex_res, 12), ("office", tex_office, 13),
                               ("shop", tex_shop, 14), ("brick", tex_brick, 15)):
            d, e = fn(seed)
            TEX[name] = upload(d)
            TEX[name + "_e"] = upload(e)
        d, e = tex_shop(21)
        TEX["shop2"], TEX["shop2_e"] = upload(d), upload(e)
        d, e = tex_shop(34)
        TEX["shop3"], TEX["shop3_e"] = upload(d), upload(e)
        d, e = tex_glass(41)
        TEX["glass2"], TEX["glass2_e"] = upload(d), upload(e)
        d, e = tex_res(52)
        TEX["res2"], TEX["res2_e"] = upload(d), upload(e)
        TEX["asphalt"] = upload(tex_asphalt(1))
        TEX["junction"] = upload(tex_asphalt(2, tracks=False))
        TEX["paving"] = upload(tex_paving(3))
        TEX["grass"] = upload(tex_grass(4))
        TEX["concrete"] = upload(tex_concrete(5))
        TEX["roof"] = upload(tex_roof(6))
        TEX["ad"] = upload(tex_ad(8))
        TEX["env"] = upload(tex_env(), mip=False, repeat=False)
        TEX["cloud"] = upload(tex_cloud(), mip=False, repeat=False)


    # =====================================================================
    #  MESH HELPERS
    # =====================================================================
    def mat(spec=0.0, shin=10.0, col=None):
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (spec, spec, spec, 1.0) if col is None else (col[0], col[1], col[2], 1.0))
        glMaterialf(GL_FRONT_AND_BACK, GL_SHININESS, shin)


    def vsub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


    def vcross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


    def vnorm(a):
        l = math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)
        return (a[0] / l, a[1] / l, a[2] / l) if l > 1e-9 else (0.0, 1.0, 0.0)


    def interp(tbl, t):
        if t <= tbl[0][0]:
            return tbl[0][1]
        for i in range(len(tbl) - 1):
            a, b = tbl[i], tbl[i + 1]
            if t <= b[0]:
                u = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0.0
                return a[1] + (b[1] - a[1]) * u
        return tbl[-1][1]


    def wall(ax, az, bx, bz, y0, y1, nx, nz, tw, th, uo=0.0):
        """textured vertical wall from A to B with outward normal (nx,nz); v follows world height"""
        ln = math.hypot(bx - ax, bz - az)
        u1 = uo + ln / tw
        glNormal3f(nx, 0, nz)
        glBegin(GL_QUADS)
        glTexCoord2f(uo, y0 / th); glVertex3f(ax, y0, az)
        glTexCoord2f(u1, y0 / th); glVertex3f(bx, y0, bz)
        glTexCoord2f(u1, y1 / th); glVertex3f(bx, y1, bz)
        glTexCoord2f(uo, y1 / th); glVertex3f(ax, y1, az)
        glEnd()


    def box_walls(x0, z0, x1, z1, y0, y1, tw, th, uo=0.0):
        wall(x0, z1, x1, z1, y0, y1, 0, 1, tw, th, uo)
        wall(x1, z0, x0, z0, y0, y1, 0, -1, tw, th, uo)
        wall(x1, z1, x1, z0, y0, y1, 1, 0, tw, th, uo)
        wall(x0, z0, x0, z1, y0, y1, -1, 0, tw, th, uo)


    def ring_wall(cx, cz, rx, rz, y0, y1, seg, tw, th):
        u = 0.0
        glBegin(GL_QUADS)
        for i in range(seg):
            a0, a1 = 2 * math.pi * i / seg, 2 * math.pi * (i + 1) / seg
            p0 = (cx + rx * math.cos(a0), cz + rz * math.sin(a0))
            p1 = (cx + rx * math.cos(a1), cz + rz * math.sin(a1))
            du = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) / tw
            glNormal3f(math.cos(a0), 0, math.sin(a0)); glTexCoord2f(u, y0 / th); glVertex3f(p0[0], y0, p0[1])
            glNormal3f(math.cos(a1), 0, math.sin(a1)); glTexCoord2f(u + du, y0 / th); glVertex3f(p1[0], y0, p1[1])
            glNormal3f(math.cos(a1), 0, math.sin(a1)); glTexCoord2f(u + du, y1 / th); glVertex3f(p1[0], y1, p1[1])
            glNormal3f(math.cos(a0), 0, math.sin(a0)); glTexCoord2f(u, y1 / th); glVertex3f(p0[0], y1, p0[1])
            u += du
        glEnd()


    def lathe(profile, cx, cz, seg, tw=None, th=None):
        """surface of revolution; profile = [(radius, y), ...] (Bezier-sampled by the caller)"""
        n = len(profile)
        nrm = []
        for i in range(n):
            a, b = profile[max(i - 1, 0)], profile[min(i + 1, n - 1)]
            dr, dy = b[0] - a[0], b[1] - a[1]
            l = math.hypot(dr, dy) or 1.0
            nrm.append((dy / l, -dr / l))
        glBegin(GL_QUADS)
        for k in range(seg):
            a0, a1 = 2 * math.pi * k / seg, 2 * math.pi * (k + 1) / seg
            c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
            for i in range(n - 1):
                (r0, y0), (r1, y1) = profile[i], profile[i + 1]
                for (r, y, cc, ss, ang, ii) in ((r0, y0, c0, s0, a0, i), (r0, y0, c1, s1, a1, i), (r1, y1, c1, s1, a1, i + 1), (r1, y1, c0, s0, a0, i + 1)):
                    nr, ny = nrm[ii]
                    glNormal3f(nr * cc, ny, nr * ss)
                    if tw:
                        glTexCoord2f(ang * max(r0, 1.0) / tw, y / th)
                    glVertex3f(cx + r * cc, y, cz + r * ss)
        glEnd()


    def tapered(x, y0, z, r0, r1, h, slices=10):
        glPushMatrix()
        glTranslatef(x, y0, z)
        glRotatef(-90, 1, 0, 0)
        gluCylinder(Q, r0, r1, h, slices, 1)
        glPopMatrix()


    def disc_up(cx, y, cz, r, seg=20):
        glNormal3f(0, 1, 0)
        glBegin(GL_TRIANGLE_FAN)
        glVertex3f(cx, y, cz)
        for i in range(seg + 1):
            a = 2 * math.pi * i / seg
            glVertex3f(cx + r * math.cos(a), y, cz + r * math.sin(a))
        glEnd()


    def tflat(x0, z0, x1, z1, y, tw, th, uo=0.0, vo=0.0):
        glNormal3f(0, 1, 0)
        glBegin(GL_QUADS)
        glTexCoord2f(uo + x0 / tw, vo + z1 / th); glVertex3f(x0, y, z1)
        glTexCoord2f(uo + x1 / tw, vo + z1 / th); glVertex3f(x1, y, z1)
        glTexCoord2f(uo + x1 / tw, vo + z0 / th); glVertex3f(x1, y, z0)
        glTexCoord2f(uo + x0 / tw, vo + z0 / th); glVertex3f(x0, y, z0)
        glEnd()


    def ribbon(pts, width, y, col=None, tw=None):
        """flat ribbon along a polyline (used for Bezier park paths and arrows)"""
        glNormal3f(0, 1, 0)
        glBegin(GL_QUAD_STRIP)
        run = 0.0
        for i, (x, z) in enumerate(pts):
            a, b = pts[max(i - 1, 0)], pts[min(i + 1, len(pts) - 1)]
            dx, dz = b[0] - a[0], b[1] - a[1]
            l = math.hypot(dx, dz) or 1.0
            nx, nz = -dz / l * width / 2, dx / l * width / 2
            if i:
                run += math.hypot(x - pts[i - 1][0], z - pts[i - 1][1])
            if tw:
                glTexCoord2f(0, run / tw); glVertex3f(x + nx, y, z + nz)
                glTexCoord2f(1, run / tw); glVertex3f(x - nx, y, z - nz)
            else:
                glVertex3f(x + nx, y, z + nz); glVertex3f(x - nx, y, z - nz)
        glEnd()


    def bez2(p0, p1, p2, p3, n=14):
        return bezier(p0, p1, p2, p3, n)


    def stroke_text(s, x, y, z, h, yaw=0.0, col=(1, 1, 1), width=2.0):
        glPushMatrix()
        glTranslatef(x, y, z)
        glRotatef(yaw, 0, 1, 0)
        sc_ = h / 119.0
        try:
            w = glutStrokeLength(GLUT_STROKE_ROMAN, s.encode())
        except Exception:
            w = 80 * len(s)
        glScalef(sc_, sc_, sc_)
        glTranslatef(-w / 2.0, 0, 0)
        glDisable(GL_LIGHTING)
        glColor3f(*col)
        glLineWidth(width)
        for ch in s:
            glutStrokeCharacter(GLUT_STROKE_ROMAN, ord(ch))
        glLineWidth(1.0)
        glEnable(GL_LIGHTING)
        glPopMatrix()


    # ---- loft: the core "procedural mesh" tool used by every vehicle -------------
    def loft(xs, ringfn, colfn, mode, cap_front=None, cap_back=None):
        """Sweep a symmetric half-ring (z>=0, bottom->top) along x.  colfn(i, seg, side, xm) -> (rgb, kind).
        kinds: P paint, G glass, T trim, C chrome, R red lens.  mode 'glass' emits only G."""
        rings = []
        for i, x in enumerate(xs):
            half = ringfn(i, x)
            rings.append(half + [(-z, y) for (z, y) in reversed(half)][1:-1])
        H = len(ringfn(0, xs[0]))
        n = len(rings[0])
        m = len(xs)
        P = [[(xs[i], rings[i][j][1], rings[i][j][0]) for j in range(n)] for i in range(m)]
        N = [[None] * n for _ in range(m)]
        for i in range(m):
            i0, i1 = max(i - 1, 0), min(i + 1, m - 1)
            for j in range(n):
                a = vsub(P[i1][j], P[i0][j])
                b = vsub(P[i][(j + 1) % n], P[i][(j - 1) % n])
                N[i][j] = vnorm(vcross(a, b))
        groups = {}
        for i in range(m - 1):
            xm = 0.5 * (xs[i] + xs[i + 1])
            for j in range(n):
                if j < H - 1:
                    side, seg = 1, j
                else:
                    side, seg = -1, 2 * H - 3 - j
                col, kind = colfn(i, seg, side, xm)
                if mode == "glass" and kind != "G":
                    continue
                groups.setdefault(kind, []).append((i, j, col))
        for kind, quads in groups.items():
            if kind == "P":
                mat(0.75, 90)
            elif kind == "G":
                mat(1.0, 120)
            elif kind == "C":
                mat(1.0, 100)
            elif kind == "R":
                mat(0.5, 40)
            else:
                mat(0.06, 8)
            glBegin(GL_QUADS)
            for (i, j, col) in quads:
                glColor3f(*col)
                j1 = (j + 1) % n
                for (ii, jj) in ((i, j), (i + 1, j), (i + 1, j1), (i, j1)):
                    glNormal3f(*N[ii][jj])
                    glVertex3f(*P[ii][jj])
            glEnd()
        mat(0.0, 10)
        for idx, cap in ((m - 1, cap_front), (0, cap_back)):
            if cap is None or mode == "glass":
                continue
            col, kind = cap
            glColor3f(*col)
            glNormal3f(1 if idx else -1, 0, 0)
            glBegin(GL_TRIANGLE_FAN)
            cy = sum(p[1] for p in P[idx]) / n
            glVertex3f(xs[idx], cy, 0)
            order = range(n) if idx else range(n - 1, -1, -1)
            for j in list(order) + [list(order)[0]]:
                glVertex3f(*P[idx][j])
            glEnd()


    # =====================================================================
    #  VEHICLE MODELS  (lofted meshes; compiled to display lists)
    # =====================================================================
    TRIM = (0.07, 0.07, 0.08)
    CHROME = (0.80, 0.82, 0.86)
    GLASSC = (0.10, 0.16, 0.22)


    def paint(c):
        mat(0.75, 90)
        glColor3f(*c)


    def part_box(c, x0, y0, z0, x1, y1, z1, spec=0.3, shin=30):
        mat(spec, shin)
        glColor3f(*c)
        box(x0, y0, z0, x1, y1, z1)


    def arch_disc(x, r, z, rad):
        glNormal3f(0, 0, 1 if z > 0 else -1)
        glColor3f(0.02, 0.02, 0.025)
        glBegin(GL_TRIANGLE_FAN)
        glVertex3f(x, r, z)
        for i in range(21):
            a = 2 * math.pi * i / 20
            glVertex3f(x + rad * math.cos(a), r + rad * math.sin(a), z)
        glEnd()


    def wheel_arches(kind, hw, rad_extra=0.10):
        sp = KIND[kind]
        r = sp["r"]
        for wx in sp["wx"]:
            for s in (-1, 1):
                arch_disc(wx, r, s * (hw * 0.99), r + rad_extra)


    CAR = {
        "sedan": dict(hw=0.91, top=[(0, 0.82), (0.03, 0.95), (0.15, 0.99), (0.32, 0.97), (0.70, 0.97), (0.80, 0.95), (0.92, 0.86), (1.0, 0.78)],
                      wid=[(0, 0.78), (0.08, 0.88), (0.2, 0.91), (0.8, 0.91), (0.92, 0.86), (1.0, 0.78)],
                      cab=((-1.22, 0.96), (-0.95, 1.52), (0.35, 1.55), (1.02, 0.96)), rear_zone=4, front_zone=5),
        "hatch": dict(hw=0.88, top=[(0, 0.90), (0.04, 0.96), (0.2, 0.98), (0.76, 0.96), (0.90, 0.87), (1.0, 0.76)],
                      wid=[(0, 0.84), (0.08, 0.87), (0.2, 0.88), (0.8, 0.88), (0.92, 0.84), (1.0, 0.76)],
                      cab=((-1.82, 0.96), (-1.75, 1.54), (0.30, 1.58), (0.90, 0.96)), rear_zone=3, front_zone=5),
    }


    def car_model(kind, col, mode):
        P = CAR[kind]
        Lc = KIND[kind]["L"]
        hw = P["hw"]
        sc_ = Lc / 4.55
        xs = [-Lc / 2 + Lc * f for f in (0, 0.03, 0.08, 0.16, 0.26, 0.36)]
        for s in (-0.96, -0.93, -0.20, -0.17, 0.60, 0.64):
            xs.append(s * sc_)
        xs += [-Lc / 2 + Lc * f for f in (0.72, 0.82, 0.90, 0.96, 0.985, 1.0)]
        xs = sorted(set(round(x, 4) for x in xs))
        top, wid = P["top"], P["wid"]

        def ring(i, x):
            f = (x + Lc / 2) / Lc
            yt = interp(top, f)
            w = interp(wid, f) * hw / 0.91
            yb = 0.30 + (0.06 if (f < 0.03 or f > 0.97) else 0.0)
            return [(0, yb), (w * 0.90, yb), (w * 0.985, yb + 0.08), (w, yb + 0.30), (w * 0.995, yt - 0.22),
                    (w * 0.90, yt - 0.07), (w * 0.62, yt), (0, yt + 0.015)]

        def colf(i, seg, side, xm):
            f = (xm + Lc / 2) / Lc
            if seg <= 1:
                return TRIM, "T"
            if (xs[i + 1] - xs[i]) < 0.045 and 2 <= seg <= 5:
                return (0.04, 0.04, 0.05), "T"
            if seg == 2 and (f > 0.94 or f < 0.05):
                return TRIM, "T"
            return col, "P"

        loft(xs, ring, colf, mode, cap_front=(TRIM, "T"), cap_back=(col, "P"))
        # greenhouse: Bezier roof profile swept along x
        pts = bezier(P["cab"][0], P["cab"][1], P["cab"][2], P["cab"][3], 14)
        cxs = [p[0] for p in pts]
        nrz, nfz = P["rear_zone"], P["front_zone"]

        def cring(i, x):
            yr = pts[i][1]
            h = max(yr - 0.95, 0.0)
            wb = hw * 0.86
            return [(wb, 0.95), (wb * 0.985, 0.95 + 0.10 * h), (wb * 0.93, 0.95 + 0.88 * h), (wb * 0.80, 0.95 + 0.985 * h),
                    (wb * 0.45, yr), (0, yr + 0.01)]

        n = len(pts)

        def ccol(i, seg, side, xm):
            rear, front = i < nrz, i >= n - 1 - nfz
            if seg == 0:
                return TRIM, "T"
            if seg == 1:
                if rear or front or (-0.28 < xm < -0.04):
                    return col, "P"
                return GLASSC, "G"
            if seg in (2, 3, 4):
                if (rear or front) and seg >= 2:
                    return GLASSC, "G"
                return col, "P"
            return col, "P"

        loft(cxs, cring, ccol, mode, None, None)
        if mode == "glass":
            return
        wheel_arches(kind, hw)
        L2 = Lc / 2
        part_box(TRIM, -L2 + 0.35, 0.16, -0.72, L2 - 0.35, 0.40, 0.72, 0.0, 5)
        # grille, lens housings, plates
        part_box(TRIM, L2 - 0.06, 0.40, -0.52, L2 + 0.01, 0.70, 0.52)
        for k in range(3):
            part_box(CHROME, L2 - 0.05, 0.47 + k * 0.08, -0.50, L2 + 0.02, 0.50 + k * 0.08, 0.50, 1.0, 80)
        for s in (-1, 1):
            part_box((0.88, 0.92, 0.96), L2 - 0.20, 0.62, s * 0.62 - 0.19 + 0.0, L2 + 0.01, 0.80, s * 0.62 + 0.19, 1.0, 100)
            part_box((0.50, 0.03, 0.03), -L2 - 0.01, 0.66, s * 0.62 - 0.19, -L2 + 0.18, 0.84, s * 0.62 + 0.19, 0.8, 60)
        part_box((0.93, 0.93, 0.90), L2 + 0.012, 0.36, -0.26, L2 + 0.02, 0.48, 0.26)
        part_box((0.93, 0.93, 0.90), -L2 - 0.02, 0.38, -0.26, -L2 - 0.012, 0.50, 0.26)
        part_box(TRIM, -L2 - 0.03, 0.30, -0.80, -L2 + 0.05, 0.42, 0.80)
        part_box(TRIM, L2 - 0.05, 0.30, -0.80, L2 + 0.04, 0.40, 0.80)
        for s in (-1, 1):                                             # mirrors + door handles
            paint(col)
            box(0.78, 0.99, s * (hw + 0.02) - 0.07 + (0.07 if s > 0 else -0.07) * 0, 0.92, 1.08, s * (hw + 0.17) + 0.07)
            part_box(TRIM, 0.80, 1.0, s * (hw - 0.02), 0.86, 1.04, s * (hw + 0.03))
            for hx in (0.28 * sc_, -0.55 * sc_):
                part_box(CHROME, hx, 0.86, s * hw * 0.99 - 0.01, hx + 0.14, 0.89, s * hw * 0.99 + 0.025, 1.0, 90)
        part_box(TRIM, P["cab"][1][0] + 0.3, 1.50, -0.02, P["cab"][1][0] + 0.55, 1.62, 0.02)     # shark-fin antenna


    def build_wheel():
        lid = glGenLists(1)
        glNewList(lid, GL_COMPILE)
        hw = 0.33
        side = bezier((0.62, -hw), (0.74, -hw * 1.12), (0.95, -hw * 1.05), (0.995, -hw * 0.62), 8)     # Bezier tyre sidewall
        glPushMatrix()
        glRotatef(90, 1, 0, 0)
        mat(0.08, 8)
        glColor3f(0.05, 0.05, 0.055)
        lathe(side, 0, 0, 22)
        lathe([(p[0], -p[1]) for p in reversed(side)], 0, 0, 22)
        for k, (a, b) in enumerate(((-0.46, -0.24), (-0.18, 0.0), (0.0, 0.18), (0.24, 0.46))):
            glColor3f(0.03, 0.03, 0.035) if k % 2 == 0 else glColor3f(0.07, 0.07, 0.075)
            lathe([(1.0, a * hw / 0.46), (1.0, b * hw / 0.46)], 0, 0, 22)
        glColor3f(0.05, 0.05, 0.055)
        lathe([(1.0, -hw * 0.62), (1.0, -hw * 0.46)], 0, 0, 22)
        glPopMatrix()
        for sgn in (1, -1):
            glPushMatrix()
            glScalef(1, 1, sgn)
            mat(0.2, 20)
            glColor3f(0.03, 0.03, 0.035)
            glNormal3f(0, 0, 1)
            glPushMatrix(); glTranslatef(0, 0, hw * 0.60); gluDisk(Q, 0, 0.62, 24, 1); glPopMatrix()
            glColor3f(0.50, 0.40, 0.36)                                                      # brake rotor
            mat(0.6, 50)
            glPushMatrix(); glTranslatef(0, 0, hw * 0.66); gluDisk(Q, 0.24, 0.52, 24, 1); glPopMatrix()
            mat(1.0, 110)
            glColor3f(0.74, 0.76, 0.80)                                                      # alloy rim lip + spokes
            glPushMatrix(); glTranslatef(0, 0, hw * 0.80); gluDisk(Q, 0.56, 0.66, 24, 1); glPopMatrix()
            for k in range(5):
                glPushMatrix()
                glRotatef(k * 72, 0, 0, 1)
                glNormal3f(0, 0, 1)
                glBegin(GL_QUADS)
                glVertex3f(0.16, -0.05, hw * 0.84); glVertex3f(0.60, -0.095, hw * 0.84)
                glVertex3f(0.60, 0.095, hw * 0.84); glVertex3f(0.16, 0.05, hw * 0.84)
                glEnd()
                glPopMatrix()
            glColor3f(0.86, 0.88, 0.92)
            glPushMatrix(); glTranslatef(0, 0, hw * 0.87); gluDisk(Q, 0, 0.17, 16, 1); glPopMatrix()
            glColor3f(0.2, 0.2, 0.22)
            for k in range(5):
                a = math.radians(k * 72 + 36)
                glPushMatrix(); glTranslatef(0.11 * math.cos(a), 0.11 * math.sin(a), hw * 0.875); gluDisk(Q, 0, 0.022, 8, 1); glPopMatrix()
            glPopMatrix()
        mat(0.0, 10)
        glEndList()
        return lid


    def bus_model(col, mode):
        Lb, w = 11.0, 1.275
        xs = [-5.5, -5.45, -5.3, -5.0]
        pill = [-4.4 + k * 1.4 for k in range(7)]
        for px in pill:
            xs += [px - 0.07, px + 0.07]
        xs += [4.6, 4.95, 5.3, 5.45, 5.5]
        xs = sorted(set(round(x, 3) for x in xs))
        taper = [(-5.5, 0.86), (-5.3, 0.97), (-5.0, 1.0), (5.0, 1.0), (5.3, 0.97), (5.5, 0.86)]
        white = (0.90, 0.90, 0.92)

        def ring(i, x):
            k = interp(taper, x) * w
            return [(0, 0.45), (k * 0.93, 0.45), (k, 0.60), (k, 1.30), (k, 2.60), (k * 0.97, 2.95), (k * 0.62, 3.14), (0, 3.17)]

        def colf(i, seg, side, xm):
            thin = (xs[i + 1] - xs[i]) < 0.16
            if seg <= 1:
                return TRIM, "T"
            if seg == 2:
                return col, "P"
            if seg == 3:
                if thin:
                    return white, "P"
                if side == -1 and 3.3 < xm < 4.8:
                    return (0.07, 0.10, 0.12), "G"
                return GLASSC, "G"
            if seg == 4:
                return col, "P"
            return white, "P"

        loft(xs, ring, colf, mode, cap_front=(col, "P"), cap_back=(col, "P"))
        if mode == "glass":
            glNormal3f(1, 0, 0)
            glColor3f(*GLASSC)
            for s in (-1, 1):
                glBegin(GL_QUADS)
                glVertex3f(5.503, 1.45, s * 1.1); glVertex3f(5.503, 1.45, s * 0.04)
                glVertex3f(5.503, 2.9, s * 0.04); glVertex3f(5.503, 2.9, s * 1.1)
                glEnd()
            return
        wheel_arches("bus", w + 0.02, 0.12)
        part_box(TRIM, 5.49, 0.42, -1.18, 5.62, 0.98, 1.18)
        part_box(TRIM, -5.62, 0.42, -1.18, -5.49, 0.98, 1.18)
        part_box(white, -2.6, 3.14, -0.8, 0.8, 3.42, 0.8, 0.4, 40)
        part_box((0.07, 0.07, 0.08), 5.45, 2.95, -0.95, 5.56, 3.12, 0.95)
        part_box((1.0, 0.62, 0.1), 5.5, 2.98, -0.85, 5.58, 3.09, 0.85, 0.2, 10)
        for s in (-1, 1):
            part_box(TRIM, 5.15, 2.25, s * 1.5, 5.3, 2.9, s * 1.58)
            part_box((0.88, 0.92, 0.96), 5.42, 0.72, s * 0.95 - 0.2, 5.56, 0.92, s * 0.95 + 0.2, 1.0, 100)
            part_box((0.5, 0.03, 0.03), -5.58, 0.75, s * 0.95 - 0.2, -5.45, 0.95, s * 0.95 + 0.2, 0.8, 60)
        part_box((0.93, 0.93, 0.9), 5.51, 0.5, -0.3, 5.56, 0.62, 0.3)
        part_box(TRIM, -5.52, 1.0, -0.7, -5.46, 2.5, 0.7)
        part_box(TRIM, -5.58, 1.05, -0.7, -5.5, 2.4, -0.68)


    def truck_model(col, mode):
        hwc = 1.15
        xs = [2.0, 2.1, 2.6, 3.2, 3.8, 4.1, 4.25, 4.3]
        top = [(2.0, 2.72), (3.6, 2.78), (4.15, 2.72), (4.3, 2.55)]
        wd = [(2.0, 1.15), (4.0, 1.15), (4.3, 1.05)]

        def ring(i, x):
            w = interp(wd, x)
            yt = interp(top, x)
            return [(0, 0.9), (w * 0.9, 0.9), (w, 1.0), (w, 1.55), (w, 2.5), (w * 0.93, yt - 0.08), (w * 0.6, yt), (0, yt + 0.01)]

        def colf(i, seg, side, xm):
            if seg <= 1:
                return TRIM, "T"
            if seg == 4 and 2.3 < xm < 3.7:
                return GLASSC, "G"
            return col, "P"

        loft(xs, ring, colf, mode, cap_front=(col, "P"), cap_back=(col, "P"))
        if mode == "glass":
            glNormal3f(1, 0, 0)
            glColor3f(*GLASSC)
            glBegin(GL_QUADS)
            glVertex3f(4.303, 1.65, -1.0); glVertex3f(4.303, 1.65, 1.0); glVertex3f(4.303, 2.5, 1.0); glVertex3f(4.303, 2.5, -1.0)
            glEnd()
            return
        wheel_arches("truck", 1.14, 0.11)
        part_box(TRIM, -4.3, 0.55, -0.75, 4.1, 0.85, 0.75, 0.1, 10)
        white = (0.88, 0.88, 0.90)
        part_box(white, -4.3, 0.98, -1.2, 1.85, 3.45, 1.2, 0.5, 50)
        part_box(TRIM, -4.3, 0.90, -1.22, 1.85, 1.0, 1.22)
        for k in range(13):
            x = -4.2 + k * 0.5
            part_box((0.78, 0.78, 0.8), x, 1.05, -1.235, x + 0.06, 3.4, -1.2)
            part_box((0.78, 0.78, 0.8), x, 1.05, 1.2, x + 0.06, 3.4, 1.235)
        part_box(col, -4.3, 1.85, -1.24, 1.85, 2.35, -1.2)
        part_box(col, -4.3, 1.85, 1.2, 1.85, 2.35, 1.24)
        part_box((0.5, 0.5, 0.52), -4.32, 1.0, -0.02, -4.29, 3.4, 0.02)
        part_box(TRIM, -4.34, 0.55, -1.2, -4.25, 0.95, 1.2)
        part_box(TRIM, 4.25, 0.5, -1.15, 4.5, 1.0, 1.15)
        part_box(TRIM, 4.28, 1.05, -0.8, 4.32, 1.55, 0.8)
        for k in range(3):
            part_box(CHROME, 4.3, 1.1 + k * 0.14, -0.78, 4.34, 1.16 + k * 0.14, 0.78, 1.0, 90)
        for s in (-1, 1):
            part_box((0.88, 0.92, 0.96), 4.2, 0.95, s * 0.85 - 0.22, 4.33, 1.15, s * 0.85 + 0.22, 1.0, 100)
            part_box((0.5, 0.03, 0.03), -4.36, 0.75, s * 0.9 - 0.2, -4.28, 0.95, s * 0.9 + 0.2, 0.8, 60)
            part_box(TRIM, 3.7, 1.6, s * 1.35, 3.85, 2.4, s * 1.42)
            part_box(TRIM, -3.1, 0.4, s * 1.0, -2.6, 0.9, s * 1.02)
            mat(1.0, 100)
            glColor3f(*CHROME)
            tube((-0.4, 0.72, s * 0.95), (1.2, 0.72, s * 0.95), 0.27, 10)
        mat(1.0, 100)
        glColor3f(*CHROME)
        tube((1.92, 0.9, 1.15), (1.92, 3.3, 1.15), 0.08, 8)
        part_box(TRIM, 4.25, 0.3, -1.1, 4.45, 0.55, 1.1)


    def amb_model(mode):
        w = 1.05
        xs = [-2.95, -2.9, -2.7, -2.2, -1.6, -1.0, -0.4, 0.2, 0.8, 1.0, 1.2, 1.4, 1.65, 1.9, 2.2, 2.5, 2.8, 2.9, 2.95]
        top = [(-2.95, 2.45), (-2.8, 2.55), (1.0, 2.55), (1.35, 2.45), (1.9, 1.78), (2.2, 1.52), (2.55, 1.42), (2.9, 1.20), (2.95, 1.05)]
        wd = [(-2.95, 0.94), (-2.8, 1.0), (-2.5, 1.05), (2.5, 1.05), (2.8, 1.0), (2.95, 0.92)]
        white = (0.96, 0.96, 0.98)
        red = (0.80, 0.08, 0.08)

        def ring(i, x):
            k, yt = interp(wd, x), interp(top, x)
            l1 = 0.62
            l2 = min(1.05, yt - 0.42)
            l3 = max(l2 + 0.02, min(1.45, yt - 0.27))
            l4 = max(l3 + 0.02, yt - 0.12)
            return [(0, 0.45), (k * 0.92, 0.45), (k, l1), (k, l2), (k, l3), (k, l4), (k * 0.6, yt), (0, yt + 0.01)]

        def colf(i, seg, side, xm):
            if seg <= 1:
                return TRIM, "T"
            if seg == 3:
                return red, "P"
            if seg == 4 and xm > 1.5:
                return GLASSC, "G"
            if seg >= 5 and 1.0 < xm < 1.95:
                return GLASSC, "G"
            return white, "P"

        loft(xs, ring, colf, mode, cap_front=(white, "P"), cap_back=(white, "P"))
        if mode == "glass":
            return
        wheel_arches("amb", w + 0.02, 0.11)
        part_box(TRIM, 2.9, 0.4, -1.02, 3.04, 0.82, 1.02)
        part_box(TRIM, -3.04, 0.4, -1.02, -2.9, 0.82, 1.02)
        part_box((0.5, 0.5, 0.52), -2.96, 0.9, -0.02, -2.93, 2.45, 0.02)
        part_box(TRIM, 2.93, 0.95, -0.6, 2.97, 1.12, 0.6)
        for s in (-1, 1):
            part_box((0.88, 0.92, 0.96), 2.84, 0.85, s * 0.78 - 0.2, 2.97, 1.0, s * 0.78 + 0.2, 1.0, 100)
            part_box((0.5, 0.03, 0.03), -2.99, 0.8, s * 0.78 - 0.2, -2.9, 1.0, s * 0.78 + 0.2, 0.8, 60)
            part_box(TRIM, 1.95, 1.3, s * 1.1, 2.1, 1.75, s * 1.2)
            zf = s * (w + 0.012)
            for (cx, cy) in ((-1.0, 1.82), ):
                part_box(red, cx - 0.5, cy - 0.12, zf - 0.005, cx + 0.5, cy + 0.12, zf + 0.005, 0.2, 10)
                part_box(red, cx - 0.12, cy - 0.5, zf - 0.005, cx + 0.12, cy + 0.5, zf + 0.005, 0.2, 10)
            stroke_text("AMBULANCE", -1.3 if s > 0 else -1.3, 1.15, zf + 0.003 * s, 0.36, 0.0 if s > 0 else 180.0, (0.95, 0.95, 0.95), 2.0)
        part_box(red, -2.97, 1.8, -0.5, -2.93, 2.0, 0.5, 0.2, 10)
        part_box(red, -2.97, 1.55, -0.12, -2.93, 2.3, 0.12, 0.2, 10)
        part_box(red, 0.4, 2.55, -0.7, 0.4 + 0.01, 2.56, 0.7)
        part_box(TRIM, 0.4, 2.55, -0.8, 1.0, 2.66, 0.8, 0.5, 50)


    def build_vehicle_list(kind, ci, mode="body"):
        lid = glGenLists(1)
        glNewList(lid, GL_COMPILE)
        col = PALETTE[ci]
        if kind in ("sedan", "hatch"):
            car_model(kind, col, mode)
        elif kind == "bus":
            bus_model(col, mode)
        elif kind == "truck":
            truck_model(col, mode)
        else:
            amb_model(mode)
        mat(0.0, 10)
        glEndList()
        return lid


    def build_vehicle_lists():
        for kind, cnt in CAR_COLORS.items():
            for ci in range(cnt):
                if kind == "bus":
                    cidx = (2, 5, 1, 0)[ci]
                elif kind == "truck":
                    cidx = (0, 1, 3, 6)[ci]
                elif kind == "amb":
                    cidx = 4
                else:
                    cidx = ci
                VEH_LISTS[(kind, ci)] = build_vehicle_list(kind, cidx)
            VEH_GLASS[kind] = build_vehicle_list(kind, 0, "glass")


    # =====================================================================
    #  VEGETATION
    # =====================================================================
    def blob(cx, cy, cz, rx, ry, rz, rng, base, rings=5, seg=9, jit=0.2):
        """noise-displaced ellipsoid with per-vertex shading (not a plain sphere)"""
        V = []
        for i in range(rings + 1):
            phi = math.pi * i / rings
            row = []
            for j in range(seg):
                th = 2 * math.pi * j / seg
                x, y, z = math.sin(phi) * math.cos(th), math.cos(phi), math.sin(phi) * math.sin(th)
                r = 1.0 if i in (0, rings) else 1 + rng.uniform(-jit, jit)
                shade = 0.58 + 0.42 * (y * 0.5 + 0.5) + rng.uniform(-0.07, 0.07)
                row.append(((cx + x * rx * r, cy + y * ry * r, cz + z * rz * r), (x, y, z), shade))
            V.append(row)
        glBegin(GL_TRIANGLES)
        for i in range(rings):
            for j in range(seg):
                j2 = (j + 1) % seg
                a, b, c, d = V[i][j], V[i][j2], V[i + 1][j2], V[i + 1][j]
                for q in (a, b, c, a, c, d):
                    glColor3f(base[0] * q[2], base[1] * q[2], base[2] * q[2])
                    glNormal3f(*q[1])
                    glVertex3f(*q[0])
        glEnd()


    def cone_layer(y0, h, r, rng, col, seg=11):
        glBegin(GL_TRIANGLES)
        rs = [r * (1 + rng.uniform(-0.12, 0.12)) for _ in range(seg)]
        for j in range(seg):
            j2 = (j + 1) % seg
            a0, a1 = 2 * math.pi * j / seg, 2 * math.pi * j2 / seg
            sl = r / h
            for (a, rr, yy, sh) in ((a0, rs[j], y0, 0.7), (a1, rs[j2], y0, 0.7), (0, 0, y0 + h, 1.05)):
                glColor3f(col[0] * sh, col[1] * sh, col[2] * sh)
                glNormal3f(math.cos(a) * h, r, math.sin(a) * h)
                glVertex3f(rr * math.cos(a), yy, rr * math.sin(a)) if rr else glVertex3f(0, yy, 0)
            glColor3f(col[0] * 0.45, col[1] * 0.45, col[2] * 0.45)
            glNormal3f(0, -1, 0)
            glVertex3f(0, y0, 0); glVertex3f(rs[j2] * math.cos(a1), y0, rs[j2] * math.sin(a1)); glVertex3f(rs[j] * math.cos(a0), y0, rs[j] * math.sin(a0))
        glEnd()


    def build_tree_broad(seed):
        rng = random.Random(seed)
        lid = glGenLists(1)
        glNewList(lid, GL_COMPILE)
        mat(0, 5)
        glColor3f(0.30, 0.19, 0.09)
        tapered(0, 0, 0, 0.32, 0.15, 3.4, 8)
        for k in range(3):
            a = rng.uniform(0, 6.28)
            tube((0, 2.8, 0), (math.cos(a) * 1.3, 4.3 + rng.uniform(0, 0.6), math.sin(a) * 1.3), 0.09, 6)
        greens = [(0.20, 0.50, 0.16), (0.27, 0.58, 0.20), (0.16, 0.44, 0.15), (0.34, 0.60, 0.20)]
        g0 = rng.choice(greens)
        for k in range(8):
            a = 2 * math.pi * k / 8 + rng.uniform(-0.3, 0.3)
            rad = rng.uniform(0.9, 1.7) if k else 0.0
            blob(math.cos(a) * rad, 4.3 + rng.uniform(-0.4, 1.4), math.sin(a) * rad, rng.uniform(1.3, 2.0), rng.uniform(1.0, 1.6), rng.uniform(1.3, 2.0), rng, rng.choice([g0, rng.choice(greens)]))
        glEndList()
        return lid


    def build_tree_conifer(seed):
        rng = random.Random(seed)
        lid = glGenLists(1)
        glNewList(lid, GL_COMPILE)
        mat(0, 5)
        glColor3f(0.28, 0.18, 0.08)
        tapered(0, 0, 0, 0.26, 0.12, 2.0, 8)
        col = rng.choice([(0.10, 0.36, 0.16), (0.14, 0.42, 0.20)])
        for i in range(6):
            cone_layer(1.3 + i * 1.35, 2.3, 2.3 - 0.36 * i, rng, col)
        glEndList()
        return lid


    def build_palm(seed):
        rng = random.Random(seed)
        lid = glGenLists(1)
        glNewList(lid, GL_COMPILE)
        mat(0, 5)
        bend = rng.uniform(0.6, 1.4)
        pts = bezier((0, 0), (0.1, 3.0), (bend * 0.9, 5.6), (bend * 1.4, 8.4), 8)
        glColor3f(0.42, 0.34, 0.24)
        for i in range(len(pts) - 1):
            r0, r1 = 0.28 - 0.015 * i, 0.28 - 0.015 * (i + 1)
            glPushMatrix()
            a, b = (pts[i][0], pts[i][1], 0), (pts[i + 1][0], pts[i + 1][1], 0)
            vx, vy = b[0] - a[0], b[1] - a[1]
            glTranslatef(a[0], a[1], 0)
            glRotatef(math.degrees(math.atan2(vx, vy)), 0, 0, -1)
            glRotatef(-90, 1, 0, 0)
            gluCylinder(Q, max(r0, 0.08), max(r1, 0.07), math.hypot(vx, vy) * 1.02, 8, 1)
            glPopMatrix()
        top = (pts[-1][0], pts[-1][1], 0)
        for k in range(10):
            a = 2 * math.pi * k / 10 + rng.uniform(-0.15, 0.15)
            L_ = rng.uniform(3.6, 4.6)
            fr = bezier((0, 0), (L_ * 0.35, 1.5), (L_ * 0.75, 1.5), (L_, -rng.uniform(0.3, 1.3)), 10)
            glColor3f(0.14 + rng.uniform(0, 0.06), 0.42 + rng.uniform(0, 0.1), 0.14)
            ca, sa = math.cos(a), math.sin(a)
            glBegin(GL_TRIANGLE_STRIP)
            for i, (rr, yy) in enumerate(fr):
                wdt = 0.55 * math.sin(math.pi * min(1.0, (i + 0.5) / len(fr))) + 0.04
                glNormal3f(0, 1, 0)
                glVertex3f(top[0] + rr * ca - wdt * sa, top[1] + yy, rr * sa + wdt * ca)
                glVertex3f(top[0] + rr * ca + wdt * sa, top[1] + yy, rr * sa - wdt * ca)
            glEnd()
        glColor3f(0.35, 0.22, 0.08)
        for k in range(4):
            sphere_at(top[0] + 0.25 * math.cos(k * 1.6), top[1] - 0.3, 0.25 * math.sin(k * 1.6), 0.2)
        glEndList()
        return lid


    def build_shrub(seed):
        rng = random.Random(seed)
        lid = glGenLists(1)
        glNewList(lid, GL_COMPILE)
        mat(0, 5)
        col = rng.choice([(0.18, 0.46, 0.18), (0.24, 0.52, 0.20), (0.14, 0.40, 0.16)])
        for k in range(4):
            blob(rng.uniform(-0.6, 0.6), 0.5, rng.uniform(-0.6, 0.6), rng.uniform(0.6, 0.9), rng.uniform(0.5, 0.8), rng.uniform(0.6, 0.9), rng, col, 4, 8, 0.25)
        glEndList()
        return lid


    def build_veg_lists():
        L["tree"] = [build_tree_broad(s) for s in (1, 2, 3, 4)]
        L["conifer"] = [build_tree_conifer(s) for s in (5, 6)]
        L["palm"] = [build_palm(s) for s in (7, 8, 9)]
        L["shrub"] = [build_shrub(s) for s in (10, 11, 12)]


    def place(lid, x, z, s=1.0, yaw=0.0, y=SIDEWALK_H):
        TREES.append((lid, x, z, s, y))
        glPushMatrix()
        glTranslatef(x, y, z)
        glRotatef(yaw, 0, 1, 0)
        glScalef(s, s, s)
        glCallList(lid)
        glPopMatrix()


    def hedge(x0, z0, x1, z1, rng, h=0.9, w=0.7, y=SIDEWALK_H):
        L_ = math.hypot(x1 - x0, z1 - z0)
        n = max(1, int(L_ / 1.1))
        mat(0, 5)
        for i in range(n):
            t = (i + 0.5) / n
            blob(x0 + (x1 - x0) * t, y + h * 0.55, z0 + (z1 - z0) * t, L_ / n * 0.62, h * 0.55, w, rng, (0.14, 0.40, 0.15), 4, 8, 0.12)


    def flowerbed(cx, cz, w, d, rng, y=SIDEWALK_H):
        mat(0, 5)
        glColor3f(0.30, 0.20, 0.12)
        box(cx - w / 2, y, cz - d / 2, cx + w / 2, y + 0.25, cz + d / 2)
        cols = [(0.9, 0.2, 0.3), (0.95, 0.8, 0.2), (0.7, 0.3, 0.8), (0.95, 0.5, 0.2), (1.0, 1.0, 1.0)]
        for _ in range(int(w * d * 2.2)):
            x, z = cx + rng.uniform(-w / 2 + 0.15, w / 2 - 0.15), cz + rng.uniform(-d / 2 + 0.15, d / 2 - 0.15)
            c = rng.choice(cols)
            blob(x, y + 0.32, z, 0.16, 0.14, 0.16, rng, c, 3, 6, 0.1)


    # =====================================================================
    #  BUILDINGS   (mode 0 = lit diffuse, 1 = emissive windows/signs, 2 = glass reflection geometry)
    # =====================================================================
    def tex_on(name, mode, tint=(1, 1, 1)):
        if mode == 2:
            return
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, TEX[name + ("_e" if mode == 1 else "")])
        glColor3f(*(tint if mode == 0 else (1, 1, 1)))


    def tex_off(mode):
        if mode != 2:
            glDisable(GL_TEXTURE_2D)


    def solid(mode, col, spec=0.0, shin=10):
        if mode == 0:
            mat(spec, shin)
            glColor3f(*col)


    def sbox(mode, col, x0, y0, z0, x1, y1, z1, spec=0.0, shin=10):
        if mode == 0:
            solid(mode, col, spec, shin)
            box(x0, y0, z0, x1, y1, z1)


    def roof_gear(mode, rng, x0, z0, x1, z1, y, n=4, tank=True):
        if mode != 0:
            return
        sbox(mode, (0.55, 0.55, 0.58), x0 - 0.3, y, z0 - 0.3, x1 + 0.3, y + 0.9, z0, 0.1)
        sbox(mode, (0.55, 0.55, 0.58), x0 - 0.3, y, z1, x1 + 0.3, y + 0.9, z1 + 0.3, 0.1)
        sbox(mode, (0.55, 0.55, 0.58), x0 - 0.3, y, z0, x0, y + 0.9, z1, 0.1)
        sbox(mode, (0.55, 0.55, 0.58), x1, y, z0, x1 + 0.3, y + 0.9, z1, 0.1)
        for _ in range(n):
            w, d = rng.uniform(1.5, 3.6), rng.uniform(1.5, 3.2)
            cx = rng.uniform(x0 + 1 + w / 2, max(x0 + 1.1 + w / 2, x1 - 1 - w / 2))
            cz = rng.uniform(z0 + 1 + d / 2, max(z0 + 1.1 + d / 2, z1 - 1 - d / 2))
            sbox(mode, rng.choice([(0.70, 0.70, 0.72), (0.62, 0.64, 0.66), (0.78, 0.78, 0.80)]), cx - w / 2, y, cz - d / 2, cx + w / 2, y + rng.uniform(0.9, 2.2), cz + d / 2, 0.3, 30)
            if rng.random() < 0.5:
                glColor3f(0.2, 0.2, 0.22)
                tapered(cx, y + 2.2, cz, 0.55, 0.55, 0.06, 12)
        if tank:
            cx, cz = (x0 + x1) / 2 + rng.uniform(-2, 2), (z0 + z1) / 2 + rng.uniform(-2, 2)
            glColor3f(0.4, 0.4, 0.42)
            for dx in (-1, 1):
                for dz in (-1, 1):
                    tapered(cx + dx * 0.9, y, cz + dz * 0.9, 0.08, 0.08, 1.6, 6)
            glColor3f(0.30, 0.50, 0.65)
            mat(0.5, 40)
            tapered(cx, y + 1.6, cz, 1.3, 1.3, 1.6, 14)
            glColor3f(0.34, 0.54, 0.68)
            disc_up(cx, y + 3.2, cz, 1.3, 14)
        # antenna mast
        if rng.random() < 0.6:
            glColor3f(0.6, 0.6, 0.62)
            mat(0.8, 80)
            tapered((x0 + x1) / 2, y, (z0 + z1) / 2, 0.15, 0.04, rng.uniform(4, 9), 6)


    def gen_tower_glass(sp, mode):
        rng = random.Random(sp["seed"])
        x0, z0, x1, z1 = sp["box"]
        h = sp["h"]
        base = SIDEWALK_H
        tiers = rng.choice([1, 2, 2, 3])
        tex = sp.get("tex", "glass")
        tint = sp["tint"]
        # podium (storefront / lobby)
        px0, pz0, px1, pz1 = x0 - 1.5, z0 - 1.5, x1 + 1.5, z1 + 1.5
        pod = 6.4
        tex_on("shop", mode)
        if mode != 2:
            glColor3f(1, 1, 1)
        mat(0.4, 40) if mode == 0 else None
        box_walls(px0, pz0, px1, pz1, base, base + pod, 12.8, pod)
        tex_off(mode)
        sbox(mode, (0.35, 0.36, 0.40), px0 - 1.4, base + pod, pz0 - 1.4, px1 + 1.4, base + pod + 0.35, pz1 + 1.4, 0.3, 30)
        sbox(mode, (0.20, 0.20, 0.22), px0 - 1.4, base + pod - 0.5, pz0 - 1.4, px1 + 1.4, base + pod, pz1 + 1.4)
        cur = [x0, z0, x1, z1]
        y = base + pod + 0.35
        top = base + h
        for t in range(tiers):
            ht = (top - y) if t == tiers - 1 else (top - y) * rng.uniform(0.5, 0.65)
            ht = max(6.0, ht)
            tex_on(tex, mode, tint)
            if mode == 0:
                mat(0.85, 80)
            box_walls(cur[0], cur[1], cur[2], cur[3], y, y + ht, 12.8, 14.4, rng.random())
            tex_off(mode)
            if mode == 0:
                mat(0, 10)
                for (cx, cz) in ((cur[0], cur[1]), (cur[2], cur[1]), (cur[0], cur[3]), (cur[2], cur[3])):
                    sbox(mode, (0.16, 0.17, 0.19), cx - 0.3, y, cz - 0.3, cx + 0.3, y + ht, cz + 0.3, 0.6, 60)
                sbox(mode, (0.20, 0.21, 0.24), cur[0] - 0.25, y + ht, cur[1] - 0.25, cur[2] + 0.25, y + ht + 0.55, cur[3] + 0.25, 0.4, 40)
            y += ht
            inset = rng.uniform(2.5, 4.0)
            cur = [cur[0] + inset, cur[1] + inset, cur[2] - inset, cur[3] - inset]
            if cur[2] - cur[0] < 6 or cur[3] - cur[1] < 6:
                break
        cur = [cur[0] - inset, cur[1] - inset, cur[2] + inset, cur[3] + inset]
        roof_gear(mode, rng, cur[0] + 0.5, cur[1] + 0.5, cur[2] - 0.5, cur[3] - 0.5, y + 0.55, 3, False)
        if mode == 0 and rng.random() < 0.7:
            glColor3f(0.75, 0.75, 0.78)
            mat(0.9, 90)
            tapered((cur[0] + cur[2]) / 2, y + 0.55, (cur[1] + cur[3]) / 2, 0.45, 0.04, rng.uniform(9, 18), 8)
        BUILD_BOXES.append((px0, pz0, px1, pz1, base + h)) if mode == 0 and not sp.get("_reg") else None


    def gen_tower_res(sp, mode):
        rng = random.Random(sp["seed"])
        x0, z0, x1, z1 = sp["box"]
        h = sp["h"]
        base = SIDEWALK_H
        tex = sp.get("tex", "res")
        tint = sp["tint"]
        lob = 5.0
        tex_on("shop2", mode)
        if mode == 0:
            mat(0.4, 40)
        box_walls(x0, z0, x1, z1, base, base + lob, 12.8, lob)
        tex_off(mode)
        tex_on(tex, mode, tint)
        box_walls(x0, z0, x1, z1, base + lob, base + h, 12.8, 14.4, 0.0)
        tex_off(mode)
        if mode == 0:
            mat(0, 10)
            floors = int((h - lob) // 3.6)
            sbox(mode, (0.30, 0.30, 0.33), x0 - 1.2, base + lob, z0 - 1.2, x1 + 1.2, base + lob + 0.3, z1 + 1.2)
            for f in range(1, floors):
                yb = base + lob + f * 3.6 - 0.05 + 0.0
                nb = int((x1 - x0) // 3.2)
                for k in range(nb):
                    if rng.random() < 0.82:
                        bx = x0 + 3.2 * k + 0.45
                        sbox(mode, (0.78, 0.76, 0.72), bx, yb, z1, bx + 2.3, yb + 0.16, z1 + 1.5)
                        sbox(mode, (0.30, 0.45, 0.52), bx, yb + 0.16, z1 + 1.44, bx + 2.3, yb + 1.15, z1 + 1.5, 0.9, 90)
                    if rng.random() < 0.82:
                        bx = x1 - 3.2 * k - 2.75
                        sbox(mode, (0.78, 0.76, 0.72), bx, yb, z0 - 1.5, bx + 2.3, yb + 0.16, z0)
                        sbox(mode, (0.30, 0.45, 0.52), bx, yb + 0.16, z0 - 1.5, bx + 2.3, yb + 1.15, z0 - 1.44, 0.9, 90)
            sbox(mode, (0.55, 0.52, 0.5), x0 - 0.4, base + h, z0 - 0.4, x1 + 0.4, base + h + 0.8, z1 + 0.4)
            roof_gear(mode, rng, x0, z0, x1, z1, base + h + 0.8, 3, True)
            sbox(mode, (0.30, 0.31, 0.34), x0 - 2.0, base + lob - 0.4, z1, x1 + 2.0, base + lob, z1 + 3.2, 0.3, 30)
        BUILD_BOXES.append((x0, z0, x1, z1, base + h)) if mode == 0 else None


    def gen_office(sp, mode):
        rng = random.Random(sp["seed"])
        x0, z0, x1, z1 = sp["box"]
        h = sp["h"]
        base = SIDEWALK_H
        tint = sp["tint"]
        tex_on("shop3", mode)
        if mode == 0:
            mat(0.4, 40)
        box_walls(x0, z0, x1, z1, base, base + 5.0, 12.8, 5.0)
        tex_off(mode)
        tex_on("office", mode, tint)
        box_walls(x0, z0, x1, z1, base + 5.0, base + h, 12.8, 14.4, 0.0)
        tex_off(mode)
        if mode == 0:
            mat(0.2, 20)
            n = int((x1 - x0) // 3.2)
            for k in range(n + 1):
                x = x0 + k * 3.2
                sbox(mode, (0.74, 0.74, 0.72), x - 0.15, base + 5.0, z1, x + 0.15, base + h, z1 + 0.7)
                sbox(mode, (0.74, 0.74, 0.72), x - 0.15, base + 5.0, z0 - 0.7, x + 0.15, base + h, z0)
            sbox(mode, (0.30, 0.30, 0.33), x0 - 2.5, base + 5.0 - 0.3, z1, x1 + 2.5, base + 5.0, z1 + 3.5, 0.3, 30)
            sbox(mode, (0.80, 0.80, 0.78), x0 - 0.3, base + h, z0 - 0.3, x1 + 0.3, base + h + 0.7, z1 + 0.3)
            # roof terrace pergola + planting
            pz = (z0 + z1) / 2
            for k in range(5):
                sbox(mode, (0.35, 0.25, 0.15), x0 + 2 + k * 2.2, base + h + 0.7, pz - 3, x0 + 2.2 + k * 2.2, base + h + 3.2, pz - 2.8)
                sbox(mode, (0.35, 0.25, 0.15), x0 + 2 + k * 2.2, base + h + 0.7, pz + 2.8, x0 + 2.2 + k * 2.2, base + h + 3.2, pz + 3)
            sbox(mode, (0.35, 0.25, 0.15), x0 + 2, base + h + 3.2, pz - 3.1, x0 + 12.5, base + h + 3.4, pz + 3.1)
            sbox(mode, (0.22, 0.5, 0.2), x0 + 0.8, base + h + 0.7, z0 + 0.8, x1 - 0.8, base + h + 1.0, z0 + 3.0)
            roof_gear(mode, rng, x0 + 14, z0 + 1, x1 - 1, z1 - 1, base + h + 0.7, 2, False)
        BUILD_BOXES.append((x0, z0, x1, z1, base + h)) if mode == 0 else None


    def gen_mall(sp, mode):
        rng = random.Random(sp["seed"])
        x0, z0, x1, z1 = sp["box"]
        h = sp["h"]
        base = SIDEWALK_H
        tint = sp["tint"]
        tex_on("shop", mode)
        if mode == 0:
            mat(0.4, 40)
        box_walls(x0, z0, x1, z1, base, base + 6.4, 12.8, 6.4)
        tex_off(mode)
        tex_on("office", mode, tint)
        box_walls(x0, z0, x1, z1, base + 6.4, base + h, 12.8, 14.4, 0.0)
        tex_off(mode)
        if mode == 0:
            mat(0.2, 20)
            sbox(mode, (0.80, 0.30, 0.22), x0 - 2.2, base + 4.6, z1, x1 + 2.2, base + 4.9, z1 + 2.4, 0.3, 30)
            sbox(mode, (0.80, 0.30, 0.22), x0 - 2.2, base + 4.6, z0 - 2.4, x1 + 2.2, base + 4.9, z0, 0.3, 30)
            sbox(mode, (0.80, 0.30, 0.22), x1, base + 4.6, z0, x1 + 2.4, base + 4.9, z1, 0.3, 30)
            sbox(mode, (0.30, 0.30, 0.33), x0 - 0.3, base + h, z0 - 0.3, x1 + 0.3, base + h + 1.1, z1 + 0.3)
            sbox(mode, (0.8, 0.8, 0.82), x0 - 0.2, base + 6.4, z0 - 0.2, x1 + 0.2, base + 6.7, z1 + 0.2)
            # glass atrium dome (Bezier profile, lathe)
            cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
            prof = bezier((7.0, base + h + 1.1), (6.8, base + h + 4.5), (4.0, base + h + 7.2), (0.0, base + h + 7.6), 10)
            mat(1.0, 110)
            glColor3f(0.35, 0.55, 0.70)
            lathe(prof, cx, cz, 24)
            glColor3f(0.8, 0.82, 0.85)
            for k in range(8):
                a = math.pi * k / 4
                glBegin(GL_LINE_STRIP)
                for (r_, y_) in prof:
                    glVertex3f(cx + r_ * math.cos(a) * 1.01, y_ + 0.02, cz + r_ * math.sin(a) * 1.01)
                glEnd()
            for k, name in enumerate(("CAFE", "PHARMACY", "BANK", "MARKET", "BOOKS")):
                t = (k + 0.5) / 5
                stroke_text(name, x0 + (x1 - x0) * t, base + 5.5, z1 + 2.45, 0.7, 0, (1, 1, 1), 2.0)
            stroke_text("UrbanFlow Mall", cx, base + h + 1.6, z1 + 0.35, 2.6, 0, (1.0, 0.95, 0.8), 3.0)
            roof_gear(mode, rng, x0 + 1, z0 + 1, x0 + 14, z1 - 1, base + h + 1.1, 2, False)
        if mode == 1:
            glDisable(GL_TEXTURE_2D)
            glColor3f(1.0, 0.75, 0.4)
            box((x0 + x1) / 2 - 7.2, base + h + 2.0, z1 + 0.3, (x0 + x1) / 2 + 7.2, base + h + 4.4, z1 + 0.34) if False else None
            cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
            prof = bezier((6.9, base + h + 1.1), (6.7, base + h + 4.5), (3.9, base + h + 7.2), (0.0, base + h + 7.5), 10)
            glColor3f(0.3, 0.25, 0.14)
            lathe(prof, cx, cz, 24)
        BUILD_BOXES.append((x0, z0, x1, z1, base + h)) if mode == 0 else None


    def gen_lathe_tower(sp, mode):
        rng = random.Random(sp["seed"])
        x0, z0, x1, z1 = sp["box"]
        cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
        h = sp["h"]
        base = SIDEWALK_H
        r0 = min(x1 - x0, z1 - z0) * 0.42
        pod = 6.4
        tex_on("shop", mode)
        if mode == 0:
            mat(0.4, 40)
        ring_wall(cx, cz, r0 * 1.35, r0 * 1.35, base, base + pod, 28, 12.8, pod)
        tex_off(mode)
        if mode == 0:
            sbox(mode, (0.3, 0.3, 0.33), cx - r0 * 1.4, base + pod, cz - r0 * 1.4, cx + r0 * 1.4, base + pod + 0.3, cz + r0 * 1.4)
            glColor3f(0.3, 0.3, 0.33)
            tapered(cx, base + pod, cz, r0 * 1.4, r0 * 1.4, 0.3, 28)
            disc_up(cx, base + pod + 0.31, cz, r0 * 1.4, 28)
        # Bezier silhouette: bulge then taper
        top = base + h
        prof = bezier((r0, base + pod + 0.3), (r0 * 1.55, base + h * 0.32), (r0 * 0.45, base + h * 0.7), (r0 * 0.62, top), 22)
        tex_on("glass2", mode, sp["tint"])
        if mode == 0:
            mat(0.9, 90)
        lathe(prof, cx, cz, 32, 12.8, 14.4)
        tex_off(mode)
        if mode == 0:
            mat(0.6, 60)
            for yy in (0.25, 0.5, 0.75):
                rr = interp([(p[1], p[0]) for p in prof], base + h * yy)
                glColor3f(0.2, 0.2, 0.23)
                tapered(cx, base + h * yy, cz, rr + 0.35, rr + 0.35, 0.5, 32)
            glColor3f(0.2, 0.2, 0.23)
            disc_up(cx, top, cz, r0 * 0.62, 28)
            glColor3f(0.85, 0.86, 0.9)
            mat(0.9, 90)
            tapered(cx, top, cz, 0.5, 0.05, 22, 10)
            glColor3f(0.5, 0.52, 0.55)
            tapered(cx, top, cz, r0 * 0.62, r0 * 0.62, 0.8, 32)
        BUILD_BOXES.append((cx - r0 * 1.4, cz - r0 * 1.4, cx + r0 * 1.4, cz + r0 * 1.4, base + h)) if mode == 0 else None


    def gen_deco(sp, mode):
        rng = random.Random(sp["seed"])
        x0, z0, x1, z1 = sp["box"]
        h = sp["h"]
        base = SIDEWALK_H
        tint = sp["tint"]
        cur = [x0, z0, x1, z1]
        y = base
        tex_on("shop", mode)
        if mode == 0:
            mat(0.4, 40)
        box_walls(x0 - 1, z0 - 1, x1 + 1, z1 + 1, base, base + 6.4, 12.8, 6.4)
        tex_off(mode)
        y = base
    steps = 4
    for t in range(steps):
        ht = (h - 6.4) / steps * (1.35 if t == 0 else 0.88)
        tex_on("office" if t % 2 == 0 else "res", mode, tint)
        if mode == 0:
            mat(0.3, 30)
        box_walls(cur[0], cur[1], cur[2], cur[3], y, y + ht, 12.8, 14.4, 0.0)
        tex_off(mode)
        if mode == 0:
            for (cx, cz) in ((cur[0], cur[1]), (cur[2], cur[1]), (cur[0], cur[3]), (cur[2], cur[3])):
                sbox(mode, (0.78, 0.74, 0.66), cx - 0.7, y, cz - 0.7, cx + 0.7, y + ht + 0.6, cz + 0.7, 0.2, 20)
            sbox(mode, (0.78, 0.74, 0.66), cur[0] - 0.4, y + ht, cur[1] - 0.4, cur[2] + 0.4, y + ht + 0.7, cur[3] + 0.4)
        if mode == 1 and t == steps - 1:
            glColor3f(1.0, 0.8, 0.45)
            box(cur[0] - 0.42, y + ht - 0.02, cur[1] - 0.42, cur[2] + 0.42, y + ht + 0.25, cur[3] + 0.42)
        y += ht + 0.7
        k = 3.2
        cur = [cur[0] + k, cur[1] + k, cur[2] - k, cur[3] - k]
    if mode == 0:
        cx, cz = (cur[0] + cur[2]) / 2, (cur[1] + cur[3]) / 2
        glColor3f(0.82, 0.78, 0.68)
        mat(0.6, 60)
        tapered(cx, y, cz, 2.0, 0.5, 5.0, 10)
        glColor3f(0.9, 0.9, 0.94)
        mat(1.0, 100)
        tapered(cx, y + 5.0, cz, 0.35, 0.03, 14.0, 8)
    BUILD_BOXES.append((x0 - 1, z0 - 1, x1 + 1, z1 + 1, base + h)) if mode == 0 else None


def gen_lowrise(sp, mode):
    rng = random.Random(sp["seed"])
    x0, z0, x1, z1 = sp["box"]
    h = sp["h"]
    base = SIDEWALK_H
    tint = sp["tint"]
    shop = sp.get("shop", True)
    gh = 5.0
    wall_h = base + h
    if shop:
        tex_on(sp.get("shoptex", "shop"), mode)
        if mode == 0:
            mat(0.4, 40)
        box_walls(x0, z0, x1, z1, base, base + gh, 12.8, gh)
        tex_off(mode)
        low = base + gh
    else:
        low = base
    tex_on("brick", mode, tint)
    box_walls(x0, z0, x1, z1, low, wall_h, 6.4, 6.4)
    tex_off(mode)
    gable = sp.get("gable", True)
    if mode == 0:
        mat(0, 10)
        sbox(mode, (0.80, 0.78, 0.72), x0 - 0.2, wall_h - 0.4, z0 - 0.2, x1 + 0.2, wall_h, z1 + 0.2)
        if shop:
            sbox(mode, (rng.choice([0.7, 0.2, 0.2]), 0.25, 0.2), x0 - 0.2, base + gh - 0.15, z1, x1 + 0.2, base + gh + 0.05, z1 + 1.8)
            stroke_text(rng.choice(["TEA", "SWEETS", "TAILOR", "FLORIST", "GIFTS", "STUDIO"]), (x0 + x1) / 2, base + gh - 0.9, z1 + 1.85, 0.6, 0, (1, 1, 1), 2.0)
        if gable:
            # gable roof, ridge along the longer axis
            along_x = (x1 - x0) >= (z1 - z0)
            rh = 3.0
            tex_on("roof", 0)
            mat(0.05, 10)
            glColor3f(1, 1, 1)
            glEnable(GL_TEXTURE_2D)
            if along_x:
                zm = (z0 + z1) / 2
                for (za, zb, nz) in ((z0 - 0.5, zm, -1), (z1 + 0.5, zm, 1)):
                    glNormal3f(0, 0.8, 0.6 * nz)
                    glBegin(GL_QUADS)
                    glTexCoord2f(0, 0); glVertex3f(x0 - 0.5, wall_h, za)
                    glTexCoord2f((x1 - x0) / 3.2, 0); glVertex3f(x1 + 0.5, wall_h, za)
                    glTexCoord2f((x1 - x0) / 3.2, 2.2); glVertex3f(x1 + 0.5, wall_h + rh, zm)
                    glTexCoord2f(0, 2.2); glVertex3f(x0 - 0.5, wall_h + rh, zm)
                    glEnd()
                glDisable(GL_TEXTURE_2D)
                glColor3f(0.78, 0.7, 0.6)
                for xx, nx in ((x0, -1), (x1, 1)):
                    glNormal3f(nx, 0, 0)
                    glBegin(GL_TRIANGLES)
                    glVertex3f(xx, wall_h, z0); glVertex3f(xx, wall_h, z1); glVertex3f(xx, wall_h + rh, zm)
                    glEnd()
            else:
                xm = (x0 + x1) / 2
                for (xa, nx) in ((x0 - 0.5, -1), (x1 + 0.5, 1)):
                    glNormal3f(0.6 * nx, 0.8, 0)
                    glBegin(GL_QUADS)
                    glTexCoord2f(0, 0); glVertex3f(xa, wall_h, z0 - 0.5)
                    glTexCoord2f((z1 - z0) / 3.2, 0); glVertex3f(xa, wall_h, z1 + 0.5)
                    glTexCoord2f((z1 - z0) / 3.2, 2.2); glVertex3f(xm, wall_h + rh, z1 + 0.5)
                    glTexCoord2f(0, 2.2); glVertex3f(xm, wall_h + rh, z0 - 0.5)
                    glEnd()
                glDisable(GL_TEXTURE_2D)
                glColor3f(0.78, 0.7, 0.6)
                for zz, nz in ((z0, -1), (z1, 1)):
                    glNormal3f(0, 0, nz)
                    glBegin(GL_TRIANGLES)
                    glVertex3f(x0, wall_h, zz); glVertex3f(x1, wall_h, zz); glVertex3f(xm, wall_h + rh, zz)
                    glEnd()
            sbox(mode, (0.5, 0.3, 0.25), x0 + 2, wall_h + 1.0, z0 + 2, x0 + 3.2, wall_h + 4.6, z0 + 3.2)
        else:
            roof_gear(mode, rng, x0, z0, x1, z1, wall_h, 2, False)
    BUILD_BOXES.append((x0, z0, x1, z1, wall_h + (3.0 if gable else 1.0))) if mode == 0 else None


GENS = {"tower_glass": gen_tower_glass, "tower_res": gen_tower_res, "office": gen_office, "mall": gen_mall,
        "lathe": gen_lathe_tower, "deco": gen_deco, "lowrise": gen_lowrise}


def plan_city():
    rng = random.Random(77)
    specs, greens = [], []
    cols = [(15, 49), (55, 89), (95, 129), (135, 170)]
    tints = [(1.0, 1.0, 1.0), (1.0, 0.94, 0.86), (0.90, 0.96, 1.0), (1.0, 0.88, 0.80), (0.86, 0.92, 0.90)]
    for sx in (1, -1):
        for sz in (1, -1):
            for ci, (ca, cb) in enumerate(cols):
                for ri, (ra, rb) in enumerate(cols):
                    ring = max(ci, ri)
                    cell = (sx * ca, sz * ra, sx * cb, sz * rb)
                    if sz == -1 and ri == 1:
                        greens.append(cell)
                        continue
                    key = (sx, sz)
                    typ, h, w, d = None, 12, 22, 20
                    if key == (1, 1):
                        if ci == 0 and ri == 0:
                            greens.append(cell)
                            continue
                        if ring == 0:
                            typ, h, w, d = "lowrise", rng.uniform(8, 12), rng.uniform(22, 30), rng.uniform(14, 18)
                        elif ring == 1:
                            typ, h, w, d = rng.choice(["lowrise", "office"]), rng.uniform(11, 20), 24, 22
                        else:
                            typ, h, w, d = rng.choice(["tower_res", "office", "tower_res"]), rng.uniform(26, 44), 24, 22
                    elif key == (-1, 1):
                        if ci == 0 and ri == 0:
                            typ, h, w, d = "mall", 12.0, 30, 26
                        elif ring == 0:
                            typ, h, w, d = "lowrise", rng.uniform(8, 12), rng.uniform(22, 30), rng.uniform(14, 18)
                        elif ring == 1:
                            typ, h, w, d = "office", rng.uniform(20, 34), 26, 24
                        else:
                            typ, h, w, d = rng.choice(["tower_glass", "tower_glass", "office"]), rng.uniform(44, 80), 24, 24
                    elif key == (1, -1):
                        if ring == 0:
                            typ, h, w, d = "lowrise", rng.uniform(8, 12), rng.uniform(22, 30), rng.uniform(14, 18)
                        elif ring == 1:
                            typ, h, w, d = "tower_res", rng.uniform(30, 50), 24, 22
                        else:
                            typ, h, w, d = "tower_res", rng.uniform(46, 72), 24, 22
                    else:
                        if ring == 0:
                            typ, h, w, d = "lowrise", rng.uniform(8, 12), rng.uniform(22, 30), rng.uniform(14, 18)
                        elif ci == 1 and ri == 0:
                            typ, h, w, d = "lathe", 92.0, 28, 28
                        elif ring == 1:
                            typ, h, w, d = "tower_glass", rng.uniform(55, 82), 24, 24
                        else:
                            typ, h, w, d = rng.choice(["deco", "tower_glass", "lathe"]), rng.uniform(72, 125), 24, 24
                    if rng.random() < 0.08 and ring >= 1:
                        greens.append(cell)
                        continue
                    cw, cd = cb - ca, rb - ra
                    w, d = min(w, cw - 4), min(d, cd - 4)
                    ox, oz = rng.uniform(1, cw - w - 1), rng.uniform(1, cd - d - 1)
                    xa, xb = ca + ox, ca + ox + w
                    za, zb = ra + oz, ra + oz + d
                    bx = tuple(sorted((sx * xa, sx * xb))) + tuple(sorted((sz * za, sz * zb)))
                    box_ = (bx[0], bx[2], bx[1], bx[3])
                    specs.append(dict(type=typ, box=box_, h=h, seed=rng.randrange(1 << 30), tint=rng.choice(tints),
                                      tex=rng.choice(["glass", "glass2"]) if typ == "tower_glass" else rng.choice(["res", "res2"]),
                                      shop=rng.random() < 0.7, shoptex=rng.choice(["shop", "shop2", "shop3"]),
                                      gable=ring == 0 and rng.random() < 0.6, cell=cell))
    return specs, greens


def build_buildings(specs):
    BUILD_BOXES.clear()
    for mode, name in ((0, "build"), (1, "build_e"), (2, "build_g")):
        L[name] = glGenLists(1)
        glNewList(L[name], GL_COMPILE)
        for sp in specs:
            if mode == 2 and sp["type"] not in ("tower_glass", "lathe"):
                continue
            GENS[sp["type"]](sp, mode)
        mat(0, 10)
        glEndList()


# =====================================================================
#  ROADS, GROUND, FURNITURE, FLYOVER, WORLD ASSEMBLY
# =====================================================================
PED_SIGS = []      # (x, z, road_axis) pedestrian signal lamps
SMART_LEDS = []


def build_misc_lists():
    global SPH
    SPH = glGenLists(1)
    glNewList(SPH, GL_COMPILE)
    gluSphere(Q, 1.0, 16, 12)
    glEndList()
    L["disc"] = glGenLists(1)
    glNewList(L["disc"], GL_COMPILE)
    glBegin(GL_TRIANGLE_FAN)
    glNormal3f(0, 1, 0)
    glVertex3f(0, 0, 0)
    for i in range(25):
        a = 2 * math.pi * i / 24
        glVertex3f(math.cos(a), 0, math.sin(a))
    glEnd()
    glEndList()
    rng = random.Random(5)
    L["stars"] = glGenLists(1)
    glNewList(L["stars"], GL_COMPILE)
    glBegin(GL_POINTS)
    for _ in range(500):
        a = rng.uniform(0, 2 * math.pi)
        e = math.asin(rng.uniform(0.04, 1.0))
        glVertex3f(450 * math.cos(e) * math.cos(a), 450 * math.sin(e), 450 * math.cos(e) * math.sin(a))
    glEnd()
    glEndList()
    L["wheel"] = build_wheel()


def arm_quad(a, d0, d1, l0, l1, y, tex=None, tw=8.0, th=8.0):
    ax, az = a
    px, pz = -az, ax
    pts = [(d0, l0, 0, 0), (d1, l0, 0, 1), (d1, l1, 1, 1), (d0, l1, 1, 0)]
    glNormal3f(0, 1, 0)
    glBegin(GL_QUADS)
    for (d, l, u, v) in pts:
        if tex:
            glTexCoord2f(abs(l - l0) / tw * (1 if u else 0) if False else u * abs(l1 - l0) / tw, d / th)
        glVertex3f(ax * d + px * l, y, az * d + pz * l)
    glEnd()


def tri_arrow_head(pts, base_w, length, y):
    (x0, z0), (x1, z1) = pts[-2], pts[-1]
    dx, dz = x1 - x0, z1 - z0
    l = math.hypot(dx, dz) or 1.0
    dx, dz = dx / l, dz / l
    nx, nz = -dz, dx
    glNormal3f(0, 1, 0)
    glBegin(GL_TRIANGLES)
    glVertex3f(x1 + nx * base_w / 2, y, z1 + nz * base_w / 2)
    glVertex3f(x1 - nx * base_w / 2, y, z1 - nz * base_w / 2)
    glVertex3f(x1 + dx * length, y, z1 + dz * length)
    glEnd()


def road_arrow(ap, p0, lat, turn, y=0.013):
    """painted lane arrow: straight, or a Bezier-curved turn arrow bending toward the kerb side"""
    if turn:
        pl = bezier((p0, lat), (p0 + 2.4, lat), (p0 + 3.0, lat + LS * 0.1), (p0 + 4.2, lat + LS * 1.3), 12)
    else:
        pl = [(p0, lat), (p0 + 4.0, lat)]
    pts = [world(ap, p, l) for (p, l) in pl]
    ribbon(pts, 0.36, y)
    ext = [world(ap, pl[-1][0] + (pl[-1][0] - pl[-2][0]) * 3, pl[-1][1] + (pl[-1][1] - pl[-2][1]) * 3)]
    tri_arrow_head(pts[:-1] + [pts[-1]], 1.15, 1.0, y)


def build_road():
    L["road"] = glGenLists(1)
    glNewList(L["road"], GL_COMPILE)
    glEnable(GL_TEXTURE_2D)
    glColor3f(1, 1, 1)
    glBindTexture(GL_TEXTURE_2D, TEX["junction"])
    tflat(-13.4, -13.4, 13.4, 13.4, 0.0, 16.0, 16.0)
    glBindTexture(GL_TEXTURE_2D, TEX["asphalt"])
    for a in APP:
        for sgn in (1, -1):
            l0, l1 = sgn * MEDIAN_HALF, sgn * ROAD_HALF
            ax, az = a
            px, pz = -az, ax
            glNormal3f(0, 1, 0)
            glBegin(GL_QUADS)
            for (d, l, u) in ((13.3, l0, 0), (150, l0, 0), (150, l1, 1), (13.3, l1, 1)):
                glTexCoord2f(u, d / 8.0)
                glVertex3f(ax * d + px * l, 0.0, az * d + pz * l)
            glEnd()
        arm_quad(a, 13.3, 150, -MEDIAN_HALF, MEDIAN_HALF, 0.0, True, 2.8, 8.0)
    glDisable(GL_TEXTURE_2D)
    glEndList()

    L["mark"] = glGenLists(1)
    glNewList(L["mark"], GL_COMPILE)
    glEnable(GL_POLYGON_OFFSET_FILL)
    glPolygonOffset(-2, -2)
    Y = 0.012
    mat(0, 5)
    for ap in range(4):
        for (p0, p1) in ((-150, -ZEB0 - 4.5), (ZEB1 + 1.0, 150)):
            glColor3f(1.0, 0.82, 0.05)
            wquad(ap, p0, p1, LS * 1.45, LS * 1.62, Y)
            glColor3f(0.9, 0.9, 0.9)
            wquad(ap, p0, p1, LS * 7.95, LS * 8.12, Y)
        glColor3f(0.9, 0.9, 0.9)
        wquad(ap, -52.0, -ZEB0 - 4.5, LS * 4.93, LS * 5.1, Y)           # solid lane line in the turn pocket
        p = -150.0
        while p < -53.0:
            wquad(ap, p, p + 3.0, LS * 4.93, LS * 5.1, Y)
            p += 9.0
        p = ZEB1 + 6.0
        while p < 150.0:
            wquad(ap, p, p + 3.0, LS * 4.93, LS * 5.1, Y)
            p += 9.0
        glColor3f(0.95, 0.95, 0.95)
        wquad(ap, STOP_P - 0.55, STOP_P, LS * 1.7, LS * 8.0, Y)          # stop bar
        road_arrow(ap, -34.0, LS * LANE, False)
        road_arrow(ap, -40.0, LS * 6.5, True)
        road_arrow(ap, -26.0, LS * 6.5, True)
        glColor3f(0.9, 0.9, 0.9)
        p = -122.0                                                       # parking bays in the outer lane
        while p < -64.0:
            wquad(ap, p, p + 0.14, LS * 5.1, LS * 7.9, Y)
            p += 6.2
    for a in APP:                                                        # zebra crossings
        glColor3f(0.94, 0.94, 0.92)
        for sgn in (1, -1):
            l = 1.7
            while l < 7.9:
                arm_quad(a, ZEB0, ZEB1, sgn * l, sgn * (l + 0.6) if sgn > 0 else sgn * l - 0.6 * 1, Y)
                l += 1.2
    # box junction: Cohen-Sutherland clips the 45 degree hatch lines to the box
    glColor3f(1.0, 0.82, 0.05)
    bx = 6.9
    for (x0, z0, x1, z1) in ((-bx, -bx, bx, -bx + 0.18), (-bx, bx - 0.18, bx, bx), (-bx, -bx, -bx + 0.18, bx), (bx - 0.18, -bx, bx, bx)):
        flat(x0, z0, x1, z1, Y)
    c = -2 * bx
    while c <= 2 * bx:
        r = cs_clip(-30.0, -30.0 - c, 30.0, 30.0 - c, -bx, bx, -bx, bx)
        if r:
            ex, ez = r[2] - r[0], r[3] - r[1]
            l = math.hypot(ex, ez) or 1.0
            nx, nz = -ez / l * 0.08, ex / l * 0.08
            glNormal3f(0, 1, 0)
            glBegin(GL_QUADS)
            glVertex3f(r[0] + nx, Y, r[1] + nz); glVertex3f(r[2] + nx, Y, r[3] + nz)
            glVertex3f(r[2] - nx, Y, r[3] - nz); glVertex3f(r[0] - nx, Y, r[1] - nz)
            glEnd()
        c += 2.0
    for (mx, mz) in ((-30, 3.0), (44, -3.2), (3.2, -58), (-3.2, 71), (-61, -3.2), (82, 3.1)):      # manholes
        glColor3f(0.20, 0.20, 0.22)
        glPushMatrix(); glTranslatef(mx, Y + 0.003, mz); glScalef(0.45, 1, 0.45); glCallList(L["disc"]); glPopMatrix()
        glColor3f(0.30, 0.30, 0.32)
        glPushMatrix(); glTranslatef(mx, Y + 0.006, mz); glScalef(0.34, 1, 0.34); glCallList(L["disc"]); glPopMatrix()
    glDisable(GL_POLYGON_OFFSET_FILL)
    glEndList()


def sidewalk_quadrant(sx, sz):
    R = CORNER_R
    c = ROAD_HALF + R
    far = 300.0
    arc = [(c + R * math.cos(math.radians(-90 - 90 * i / 8)), c + R * math.sin(math.radians(-90 - 90 * i / 8))) for i in range(9)]
    ring = [(far, ROAD_HALF)] + arc + [(ROAD_HALF, far)]
    W_ = [(sx * u, sz * v) for (u, v) in ring]
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["paving"])
    glColor3f(1, 1, 1)
    glNormal3f(0, 1, 0)
    glBegin(GL_TRIANGLE_FAN)
    glTexCoord2f(sx * far / 6.4, sz * far / 6.4); glVertex3f(sx * far, SIDEWALK_H, sz * far)
    for (x, z) in W_:
        glTexCoord2f(x / 6.4, z / 6.4); glVertex3f(x, SIDEWALK_H, z)
    glEnd()
    glBindTexture(GL_TEXTURE_2D, TEX["concrete"])
    for i in range(len(W_) - 1):
        (ax_, az_), (bx_, bz_) = W_[i], W_[i + 1]
        if abs(ax_) > 100 and abs(bx_) > 100 and abs(az_) > 100 and abs(bz_) > 100:
            continue
        nx, nz = -(bz_ - az_), (bx_ - ax_)
        l = math.hypot(nx, nz) or 1.0
        nx, nz = nx / l, nz / l
        if (ax_ + bx_) * 0.5 * nx + (az_ + bz_) * 0.5 * nz > 0:
            nx, nz = -nx, -nz
        ln = math.hypot(bx_ - ax_, bz_ - az_) / 3.2
        glNormal3f(nx, 0, nz)
        glBegin(GL_QUADS)
        glTexCoord2f(0, 0); glVertex3f(ax_, 0.0, az_)
        glTexCoord2f(ln, 0); glVertex3f(bx_, 0.0, bz_)
        glTexCoord2f(ln, 0.05); glVertex3f(bx_, SIDEWALK_H, bz_)
        glTexCoord2f(0, 0.05); glVertex3f(ax_, SIDEWALK_H, az_)
        glEnd()
    glDisable(GL_TEXTURE_2D)


def lawn(x0, z0, x1, z1, y=SIDEWALK_H):
    x0, x1 = min(x0, x1), max(x0, x1)
    z0, z1 = min(z0, z1), max(z0, z1)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["grass"])
    glColor3f(1, 1, 1)
    tflat(x0, z0, x1, z1, y + 0.02, 6.4, 6.4)
    glDisable(GL_TEXTURE_2D)
    glColor3f(0.7, 0.7, 0.68)
    box(x0, y, z0, x1, y + 0.02, z0 + 0.12)
    box(x0, y, z1 - 0.12, x1, y + 0.02, z1)
    box(x0, y, z0, x0 + 0.12, y + 0.02, z1)
    box(x1 - 0.12, y, z0, x1, y + 0.02, z1)


def bench(x, z, yaw):
    glPushMatrix()
    glTranslatef(x, SIDEWALK_H, z)
    glRotatef(yaw, 0, 1, 0)
    mat(0.2, 20)
    glColor3f(0.48, 0.32, 0.16)
    box(-0.9, 0.42, -0.25, 0.9, 0.5, 0.25)
    box(-0.9, 0.62, -0.27, 0.9, 0.95, -0.2)
    glColor3f(0.12, 0.12, 0.14)
    for sx_ in (-0.8, 0.8):
        box(sx_ - 0.04, 0.0, -0.22, sx_ + 0.04, 0.42, 0.22)
        box(sx_ - 0.04, 0.42, -0.27, sx_ + 0.04, 0.95, -0.2)
    glPopMatrix()


def bin_at(x, z):
    mat(0.2, 20)
    glColor3f(0.10, 0.34, 0.20)
    tapered(x, SIDEWALK_H, z, 0.30, 0.34, 0.9, 12)
    glColor3f(0.08, 0.08, 0.10)
    tapered(x, SIDEWALK_H + 0.9, z, 0.36, 0.36, 0.08, 12)


def bollard(x, z):
    mat(1.0, 90)
    glColor3f(0.75, 0.76, 0.8)
    tapered(x, SIDEWALK_H, z, 0.09, 0.09, 0.8, 10)
    glColor3f(0.9, 0.7, 0.1)
    tapered(x, SIDEWALK_H + 0.55, z, 0.095, 0.095, 0.12, 10)


def hydrant(x, z):
    mat(0.3, 30)
    glColor3f(0.78, 0.10, 0.08)
    tapered(x, SIDEWALK_H, z, 0.16, 0.14, 0.7, 10)
    sphere_at(x, SIDEWALK_H + 0.72, z, 0.16)
    box(x - 0.25, SIDEWALK_H + 0.4, z - 0.07, x + 0.25, SIDEWALK_H + 0.54, z + 0.07)


def planter(x, z, rng):
    mat(0.0, 5)
    glColor3f(0.62, 0.60, 0.56)
    box(x - 0.8, SIDEWALK_H, z - 0.8, x + 0.8, SIDEWALK_H + 0.6, z + 0.8)
    glColor3f(0.22, 0.14, 0.08)
    box(x - 0.7, SIDEWALK_H + 0.6, z - 0.7, x + 0.7, SIDEWALK_H + 0.65, z + 0.7)
    place(rng.choice(L["shrub"]), x, z, 0.9, rng.uniform(0, 360), SIDEWALK_H + 0.6)


def smart_pole(x, z, yaw):
    mat(0.8, 80)
    glColor3f(0.35, 0.37, 0.4)
    tapered(x, SIDEWALK_H, z, 0.14, 0.09, 7.5, 10)
    glPushMatrix()
    glTranslatef(x, 0, z)
    glRotatef(yaw, 0, 1, 0)
    glColor3f(0.08, 0.10, 0.22)
    mat(1.0, 100)
    glPushMatrix(); glTranslatef(0.35, 7.3, 0); glRotatef(-25, 0, 0, 1); box(-0.5, 0, -0.45, 0.5, 0.05, 0.45); glPopMatrix()
    glColor3f(0.85, 0.85, 0.88)
    mat(0.5, 40)
    box(-0.25, 6.1, -0.15, 0.25, 6.7, 0.15)
    tapered(x, 7.5, z, 0.05, 0.02, 1.2, 6)
    glColor3f(0.2, 0.2, 0.24)
    box(0.0, 5.7, -0.15, 0.45, 6.0, 0.15)
    glColor3f(0.1, 0.1, 0.12)
    tapered(0.3, 5.75, 0, 0.1, 0.1, 0.12, 8) if False else None
    glPopMatrix()
    SMART_LEDS.append((x, 6.4, z))


def lamp_post(x, z, ux, uz, H=8.4, arm=4.4, junction=False):
    mat(0.7, 70)
    glColor3f(0.24, 0.25, 0.28)
    tapered(x, SIDEWALK_H, z, 0.17, 0.10, H - SIDEWALK_H, 10)
    pl = bezier((0, H), (0, H + 1.6), (arm * 0.35, H + 1.9), (arm, H + 0.55), 10)
    pts = [(x + ux * s, y, z + uz * s) for (s, y) in pl]
    for a, b in zip(pts[:-1], pts[1:]):
        tube(a, b, 0.07, 6)
    hx, hy, hz = pts[-1]
    glColor3f(0.30, 0.31, 0.34)
    box(hx - 0.55, hy - 0.22, hz - 0.30, hx + 0.55, hy, hz + 0.30)
    head = (hx, hy - 0.30, hz)
    LAMPS_ALL.append(head)
    if junction:
        LAMPS.append(head)


def signal_assembly(ap):
    dx, dz = APP[ap]
    th = heading_deg(-dx, -dz)
    px, pz = world(ap, STOP_P + 0.4, LS * 9.7)
    ex, ez = world(ap, STOP_P + 0.4, LS * LANE)
    mat(0.6, 60)
    glColor3f(0.20, 0.21, 0.24)
    tapered(px, SIDEWALK_H, pz, 0.16, 0.12, 6.4 - SIDEWALK_H, 10)
    tube((px, 6.1, pz), (px + (ex - px) * 0.5, 6.5, pz + (ez - pz) * 0.5), 0.09, 8)
    tube((px + (ex - px) * 0.5, 6.5, pz + (ez - pz) * 0.5), (ex, 6.1, ez), 0.09, 8)
    heads = [(px, pz, 3.75), (ex, ez, 4.55)]
    for (hx, hz, yb) in heads:
        glPushMatrix()
        glTranslatef(hx, 0, hz)
        glRotatef(th, 0, 1, 0)
        glColor3f(0.04, 0.04, 0.05)
        mat(0.4, 40)
        box(-0.30, yb - 0.1, -0.5, 0.30, yb + 2.0, 0.5)
        for k in range(3):
            glColor3f(0.03, 0.03, 0.04)
            box(0.2, yb + 0.2 + k * 0.72 + 0.34, -0.42, 0.62, yb + 0.2 + k * 0.72 + 0.42, 0.42)       # visor hood
        glPopMatrix()
        SIG_HEADS.append((ap, hx, hz, th, yb + 0.2))
    # pedestrian signal head on the same pole
    return


def bus_shelter(x, z, yaw, rng):
    glPushMatrix()
    glTranslatef(x, SIDEWALK_H, z)
    glRotatef(yaw, 0, 1, 0)
    mat(0.3, 30)
    glColor3f(0.5, 0.5, 0.52)
    box(-2.3, 0, -0.95, 2.3, 0.08, 1.0)
    mat(1.0, 100)
    glColor3f(0.12, 0.2, 0.26)
    box(-2.2, 0.35, -0.9, 2.2, 2.45, -0.86)                      # glass back
    box(-2.2, 0.35, -0.9, -2.16, 2.45, 0.9)
    glColor3f(0.65, 0.67, 0.7)
    for sx_ in (-2.2, 2.2):
        box(sx_ - 0.05, 0, -0.95, sx_ + 0.05, 2.55, -0.85)
        box(sx_ - 0.05, 0, 0.85, sx_ + 0.05, 2.55, 0.95)
    # curved Bezier roof profile, extruded along the shelter
    prof = bezier((-1.05, 2.4), (-1.05, 2.95), (1.0, 3.05), (1.35, 2.5), 10)
    glColor3f(0.78, 0.78, 0.82)
    mat(0.6, 60)
    glBegin(GL_QUAD_STRIP)
    for (zz, yy) in prof:
        glNormal3f(0, 1, 0.2)
        glVertex3f(-2.5, yy, zz); glVertex3f(2.5, yy, zz)
    glEnd()
    glColor3f(0.2, 0.22, 0.26)
    box(-2.5, 2.38, -1.05, 2.5, 2.46, 1.35)
    mat(0.2, 20)
    glColor3f(0.45, 0.3, 0.15)
    box(-1.5, 0.42, -0.7, 1.5, 0.5, -0.25)
    glColor3f(0.1, 0.1, 0.12)
    box(-1.45, 0.0, -0.65, -1.35, 0.42, -0.3)
    box(1.35, 0.0, -0.65, 1.45, 0.42, -0.3)
    glColor3f(0.2, 0.2, 0.24)
    box(2.4, 0.2, -0.5, 2.95, 2.0, -0.3)          # ad panel frame
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["ad"])
    glColor3f(1, 1, 1)
    glNormal3f(0, 0, 1)
    glBegin(GL_QUADS)
    glTexCoord2f(0, 0); glVertex3f(2.45, 0.3, -0.29); glTexCoord2f(1, 0); glVertex3f(2.9, 0.3, -0.29)
    glTexCoord2f(1, 1); glVertex3f(2.9, 1.9, -0.29); glTexCoord2f(0, 1); glVertex3f(2.45, 1.9, -0.29)
    glEnd()
    glDisable(GL_TEXTURE_2D)
    glColor3f(0.2, 0.3, 0.7)
    tapered(-3.1, 0, 0.3, 0.05, 0.05, 3.0, 8)
    glColor3f(0.1, 0.35, 0.8)
    glPushMatrix(); glTranslatef(-3.1, 3.0, 0.3); glScalef(0.4, 0.4, 0.05); glCallList(SPH); glPopMatrix()
    stroke_text("BUS", -3.1, 2.92, 0.36, 0.28, 0, (1, 1, 1), 2.0)
    glPopMatrix()


def sign_pole(x, z, yaw, kind):
    glPushMatrix()
    glTranslatef(x, SIDEWALK_H, z)
    glRotatef(yaw, 0, 1, 0)
    mat(0.5, 50)
    glColor3f(0.55, 0.57, 0.6)
    tapered(0, 0, 0, 0.045, 0.045, 2.6, 8)
    if kind == "speed":
        glColor3f(0.85, 0.1, 0.1)
        glPushMatrix(); glTranslatef(0, 2.6, 0.06); glScalef(0.4, 0.4, 0.03); glCallList(SPH); glPopMatrix()
        glColor3f(1, 1, 1)
        glPushMatrix(); glTranslatef(0, 2.6, 0.095); glScalef(0.3, 0.3, 0.02); glCallList(SPH); glPopMatrix()
        stroke_text("40", 0, 2.5, 0.13, 0.22, 0, (0, 0, 0), 2.5)
    elif kind == "park":
        glColor3f(0.1, 0.3, 0.75)
        box(-0.28, 2.3, 0.03, 0.28, 2.85, 0.09)
        stroke_text("P", 0, 2.45, 0.1, 0.34, 0, (1, 1, 1), 3.0)
    else:
        glColor3f(0.08, 0.35, 0.62)
        box(-1.3, 2.4, 0.04, 1.3, 2.95, 0.1)
        box(-1.3, 2.4, -0.1, 1.3, 2.95, -0.04)
        stroke_text(kind, 0, 2.55, 0.11, 0.3, 0, (1, 1, 1), 2.0)
        stroke_text(kind, 0, 2.55, -0.11, 0.3, 180, (1, 1, 1), 2.0)
    glPopMatrix()


def gantry(a, d, texts):
    ax, az = a
    px, pz = -az, ax
    yaw = heading_deg(az, -ax) if False else math.degrees(math.atan2(-az, ax)) - 90
    cx, cz = ax * d, az * d
    mat(0.6, 60)
    glColor3f(0.55, 0.57, 0.6)
    for sg in (-1, 1):
        tapered(cx + px * sg * 9.7, SIDEWALK_H, cz + pz * sg * 9.7, 0.3, 0.25, 7.2, 10)
    tube((cx - px * 9.7, 7.4, cz - pz * 9.7), (cx + px * 9.7, 7.4, cz + pz * 9.7), 0.2, 10)
    glPushMatrix()
    glTranslatef(cx, 0, cz)
    glRotatef(yaw + 90 - 90, 0, 1, 0)
    glPopMatrix()
    for k, (s, off) in enumerate(texts):
        sx_, sz_ = cx + px * off, cz + pz * off
        glPushMatrix()
        glTranslatef(sx_, 0, sz_)
        glRotatef(math.degrees(math.atan2(-pz, px)) - 90 + 90, 0, 1, 0)
        glRotatef(0, 0, 1, 0)
        glColor3f(0.04, 0.42, 0.24)
        mat(0.4, 40)
        box(-3.4, 5.4, -0.08, 3.4, 7.0, 0.08)
        glColor3f(1, 1, 1)
        box(-3.3, 5.5, 0.081, 3.3, 5.54, 0.1)
        glPopMatrix()
    # text faces the carriageway on both sides
    for k, (s, off) in enumerate(texts):
        sx_, sz_ = cx + px * off, cz + pz * off
        ang = math.degrees(math.atan2(-az, ax)) + 90
        stroke_text(s, sx_ + ax * 0.12, 6.0, sz_ + az * 0.12, 0.8, math.degrees(math.atan2(ax, az)), (1, 1, 1), 2.5)
        stroke_text(s, sx_ - ax * 0.12, 6.0, sz_ - az * 0.12, 0.8, math.degrees(math.atan2(-ax, -az)), (1, 1, 1), 2.5)


def billboard(x, z, yaw, w=9.0, h=4.5):
    glPushMatrix()
    glTranslatef(x, SIDEWALK_H, z)
    glRotatef(yaw, 0, 1, 0)
    mat(0.6, 60)
    glColor3f(0.35, 0.37, 0.4)
    tapered(-w * 0.28, 0, 0, 0.28, 0.22, 8.0, 10)
    tapered(w * 0.28, 0, 0, 0.28, 0.22, 8.0, 10)
    glColor3f(0.15, 0.16, 0.18)
    box(-w / 2 - 0.2, 8.0, -0.3, w / 2 + 0.2, 8.0 + h + 0.4, 0.05)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["ad"])
    glColor3f(1, 1, 1)
    glNormal3f(0, 0, 1)
    glBegin(GL_QUADS)
    glTexCoord2f(0, 0); glVertex3f(-w / 2, 8.2, 0.06); glTexCoord2f(1, 0); glVertex3f(w / 2, 8.2, 0.06)
    glTexCoord2f(1, 1); glVertex3f(w / 2, 8.2 + h, 0.06); glTexCoord2f(0, 1); glVertex3f(-w / 2, 8.2 + h, 0.06)
    glEnd()
    glDisable(GL_TEXTURE_2D)
    glPopMatrix()


def billboard_emissive(x, z, yaw, w=9.0, h=4.5):
    glPushMatrix()
    glTranslatef(x, SIDEWALK_H, z)
    glRotatef(yaw, 0, 1, 0)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["ad"])
    glColor3f(1, 1, 1)
    glBegin(GL_QUADS)
    glTexCoord2f(0, 0); glVertex3f(-w / 2, 8.2, 0.07); glTexCoord2f(1, 0); glVertex3f(w / 2, 8.2, 0.07)
    glTexCoord2f(1, 1); glVertex3f(w / 2, 8.2 + h, 0.07); glTexCoord2f(0, 1); glVertex3f(-w / 2, 8.2 + h, 0.07)
    glEnd()
    glDisable(GL_TEXTURE_2D)
    glPopMatrix()


def park_features(cell, rng):
    x0, z0, x1, z1 = cell
    sx, sz = (1 if x0 > 0 else -1), (1 if z0 > 0 else -1)
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    lawn(x0, z0, x1, z1)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["paving"])
    glColor3f(1, 1, 1)
    glNormal3f(0, 1, 0)
    cxn, czn = sx * 14.5, sz * 14.5
    for (a, b, c_, d) in (((sx * 15, sz * 15), (sx * 24, sz * 22), (sx * 28, sz * 31), (cx, cz)),
                          ((cx, cz), (sx * 40, sz * 34), (sx * 42, sz * 24), (sx * 47, sz * 15)),
                          ((cx, cz), (sx * 26, sz * 37), (sx * 22, sz * 42), (sx * 15, sz * 47)),
                          ((cx, cz), (sx * 38, sz * 40), (sx * 41, sz * 44), (sx * 47, sz * 47))):
        pts = bezier(a, b, c_, d, 16)
        ribbon(pts, 2.8, SIDEWALK_H + 0.045, None, 3.2)
    glDisable(GL_TEXTURE_2D)
    # fountain: concrete basin (lathe), water, Bezier jets
    mat(0.2, 20)
    glColor3f(0.72, 0.70, 0.66)
    lathe([(4.6, SIDEWALK_H), (4.6, SIDEWALK_H + 0.75), (4.2, SIDEWALK_H + 0.75), (4.2, SIDEWALK_H + 0.55)], cx, cz, 28)
    glColor3f(0.20, 0.42, 0.58)
    mat(1.0, 120)
    disc_up(cx, SIDEWALK_H + 0.56, cz, 4.2, 28)
    glColor3f(0.72, 0.70, 0.66)
    mat(0.2, 20)
    lathe([(0.9, SIDEWALK_H), (0.9, SIDEWALK_H + 1.4), (0.5, SIDEWALK_H + 1.7), (0.35, SIDEWALK_H + 2.6)], cx, cz, 16)
    glColor3f(0.75, 0.9, 1.0)
    mat(1.0, 100)
    for k in range(10):
        a = 2 * math.pi * k / 10
        jet = bezier((0.35, 2.6), (1.4, 5.8), (2.6, 5.4), (3.4, 0.7), 12)
        P = [(cx + r_ * math.cos(a), SIDEWALK_H + y_, cz + r_ * math.sin(a)) for (r_, y_) in jet]
        for p, q in zip(P[:-1], P[1:]):
            tube(p, q, 0.045, 5)
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        flowerbed(cx + 7.6 * math.cos(a), cz + 7.6 * math.sin(a), 3.2, 3.2, rng)
        bench(cx + 6.0 * math.cos(a + 0.35), cz + 6.0 * math.sin(a + 0.35), -math.degrees(a + 0.35) + 90)
    # pergola
    pgx, pgz = sx * 44.0, sz * 44.0
    mat(0.2, 20)
    glColor3f(0.9, 0.9, 0.88)
    for dx in (-2.2, 2.2):
        for dz in (-2.2, 2.2):
            tapered(pgx + dx, SIDEWALK_H, pgz + dz, 0.12, 0.12, 2.8, 8)
    for k in range(7):
        box(pgx - 2.6 + k * 0.85, SIDEWALK_H + 2.8, pgz - 2.6, pgx - 2.45 + k * 0.85, SIDEWALK_H + 3.0, pgz + 2.6)
    glColor3f(0.9, 0.9, 0.88)
    box(pgx - 2.6, SIDEWALK_H + 2.6, pgz - 2.6, pgx + 2.6, SIDEWALK_H + 2.8, pgz - 2.4)
    box(pgx - 2.6, SIDEWALK_H + 2.6, pgz + 2.4, pgx + 2.6, SIDEWALK_H + 2.8, pgz + 2.6)
    bench(pgx, pgz, 0)
    for k in range(6):
        hedge(sx * (16 + k * 5.2), sz * 14.2, sx * (18.5 + k * 5.2), sz * 14.2, rng)
        hedge(sx * 14.2, sz * (16 + k * 5.2), sx * 14.2, sz * (18.5 + k * 5.2), rng)


def build_ground(greens, specs, rng):
    L["ground"] = glGenLists(1)
    glNewList(L["ground"], GL_COMPILE)
    mat(0, 10)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["grass"])
    glColor3f(1, 1, 1)
    tflat(-700, -700, 700, 700, -0.05, 10.0, 10.0)
    glDisable(GL_TEXTURE_2D)
    for sx in (1, -1):
        for sz in (1, -1):
            sidewalk_quadrant(sx, sz)
    # tactile paving at the crossings + dropped-kerb tint
    glEnable(GL_POLYGON_OFFSET_FILL)
    glPolygonOffset(-1, -1)
    glColor3f(0.92, 0.75, 0.15)
    for a in APP:
        for sgn in (1, -1):
            arm_quad(a, ZEB0, ZEB1, sgn * ROAD_HALF, sgn * (ROAD_HALF + 1.1), SIDEWALK_H + 0.012)
    glDisable(GL_POLYGON_OFFSET_FILL)
    # raised planted medians
    for a in APP:
        ax, az = a
        px, pz = -az, ax
        glColor3f(0.72, 0.72, 0.70)
        mat(0, 10)
        d0, d1 = 16.0, 150.0
        corners = [(ax * d0 + px * MEDIAN_HALF, az * d0 + pz * MEDIAN_HALF), (ax * d1 + px * MEDIAN_HALF, az * d1 + pz * MEDIAN_HALF),
                   (ax * d1 - px * MEDIAN_HALF, az * d1 - pz * MEDIAN_HALF), (ax * d0 - px * MEDIAN_HALF, az * d0 - pz * MEDIAN_HALF)]
        xs_ = [c[0] for c in corners]; zs_ = [c[1] for c in corners]
        box(min(xs_), 0.0, min(zs_), max(xs_), SIDEWALK_H + 0.05, max(zs_))
        glColor3f(0.30, 0.55, 0.22)
        arm_quad(a, d0 + 0.2, d1, -MEDIAN_HALF + 0.2, MEDIAN_HALF - 0.2, SIDEWALK_H + 0.065)
        for k in range(0, 33):
            d = d0 + 0.8 + k * 4.0
            hedge(ax * d + px * 0.0, az * d, ax * (d + 3.0), az * (d + 3.0), rng, 0.6, 0.45, SIDEWALK_H + 0.05)
    # parks and green cells
    pk = 0
    for cell in greens:
        x0, z0, x1, z1 = cell
        if x0 > 0 and z0 > 0 and abs(x0) < 20 and abs(z0) < 20:
            park_features(cell, rng)
        else:
            lawn(x0, z0, x1, z1)
    # front gardens around lowrise buildings
    for sp in specs:
        if sp["type"] == "lowrise":
            bx0, bz0, bx1, bz1 = sp["box"]
    glEndList()


def build_veg(specs, greens, rng):
    L["veg"] = glGenLists(1)
    glNewList(L["veg"], GL_COMPILE)
    # street trees along the sidewalks, palms in the medians
    for a in APP:
        ax, az = a
        px, pz = -az, ax
        for sgn in (1, -1):
            k = 0
            d = 17.0
            while d < 130:
                lid = rng.choice(L["tree"]) if k % 2 else rng.choice(L["palm"])
                place(lid, ax * d + px * sgn * 12.0, az * d + pz * sgn * 12.0, rng.uniform(0.85, 1.1), rng.uniform(0, 360))
                d += 13.0
                k += 1
        d = 22.0
        while d < 130:
            place(rng.choice(L["palm"]), ax * d, az * d, rng.uniform(0.95, 1.15), rng.uniform(0, 360), SIDEWALK_H + 0.05)
            d += 15.0
    # cell vegetation
    for cell in greens:
        x0, z0, x1, z1 = cell
        xa, xb, za, zb = min(x0, x1), max(x0, x1), min(z0, z1), max(z0, z1)
        n = int((xb - xa) * (zb - za) / 90.0)
        for _ in range(n):
            x, z = rng.uniform(xa + 2, xb - 2), rng.uniform(za + 2, zb - 2)
            if abs(x - (xa + xb) / 2) < 8 and abs(z - (za + zb) / 2) < 8 and xa > 0 and za > 0 and xa < 20:
                continue
            r = rng.random()
            lid = rng.choice(L["tree"]) if r < 0.45 else (rng.choice(L["conifer"]) if r < 0.7 else (rng.choice(L["palm"]) if r < 0.85 else rng.choice(L["shrub"])))
            place(lid, x, z, rng.uniform(0.85, 1.3), rng.uniform(0, 360), SIDEWALK_H + 0.02)
    # around buildings
    for sp in specs:
        x0, z0, x1, z1 = sp["box"]
        for _ in range(rng.randint(3, 7)):
            side = rng.randint(0, 3)
            if side == 0:
                x, z = rng.uniform(x0, x1), z0 - rng.uniform(1.5, 3.5)
            elif side == 1:
                x, z = rng.uniform(x0, x1), z1 + rng.uniform(1.5, 3.5)
            elif side == 2:
                x, z = x0 - rng.uniform(1.5, 3.5), rng.uniform(z0, z1)
            else:
                x, z = x1 + rng.uniform(1.5, 3.5), rng.uniform(z0, z1)
            if min(abs(x), abs(z)) < 14.0:
                continue
            r = rng.random()
            lid = rng.choice(L["tree"]) if r < 0.4 else (rng.choice(L["shrub"]) if r < 0.75 else rng.choice(L["conifer"]))
            place(lid, x, z, rng.uniform(0.8, 1.2), rng.uniform(0, 360))
    glEndList()


def build_furniture(rng):
    L["furn"] = glGenLists(1)
    glNewList(L["furn"], GL_COMPILE)
    mat(0, 10)
    for sx in (1, -1):                                              # corner lamps with Bezier arms
        for sz in (1, -1):
            lamp_post(sx * 11.4, sz * 11.4, -sx / math.sqrt(2), -sz / math.sqrt(2), 8.6, 5.0, True)
    for ap in range(4):
        signal_assembly(ap)
    for a in APP:                                                   # median lamps, both carriageways
        ax, az = a
        px, pz = -az, ax
        d = 30.0
        while d < 125:
            for sg in (1, -1):
                lamp_post(ax * d + px * 0.0, az * d + pz * 0.0, px * sg, pz * sg, 9.0, 5.6)
            d += 28.0
    # sidewalk furniture near the junction
    for sx in (1, -1):
        for sz in (1, -1):
            bench(sx * 11.2, sz * 17.5, 90 if sx > 0 else -90)
            bench(sx * 17.5, sz * 11.2, 0 if sz > 0 else 180)
            bin_at(sx * 12.4, sz * 14.6)
            bin_at(sx * 14.6, sz * 12.4)
            hydrant(sx * 12.8, sz * 21.0)
            planter(sx * 9.8, sz * 19.8, rng)
            planter(sx * 19.8, sz * 9.8, rng)
            for k in range(4):
                bollard(sx * (9.2 + k * 1.0), sz * 9.1)
                bollard(sx * 9.1, sz * (9.2 + k * 1.0))
    smart_pole(9.3, 12.0, 0)
    smart_pole(-12.0, -9.3, 90)
    smart_pole(12.0, -9.3, 0)
    smart_pole(-9.3, 12.0, 90)
    for a, d, lat in ((APP[0], 32, 10.8), (APP[1], 34, -10.8), (APP[2], 33, -10.8), (APP[3], 36, 10.8)):
        ax, az = a
        px, pz = -az, ax
        yaw = heading_deg(ax, az) + (180 if lat > 0 else 0)
        bus_shelter(ax * d + px * lat, az * d + pz * lat, yaw, rng)
        sign_pole(ax * (d + 12) + px * lat, az * (d + 12) + pz * lat, heading_deg(ax, az) - 90, "speed")
        sign_pole(ax * (d + 20) + px * -lat, az * (d + 20) + pz * -lat, heading_deg(ax, az) - 90, "park")
    sign_pole(12.2, 12.2, 45, "UrbanFlow Ave")
    sign_pole(-12.2, -12.2, 225, "Station Rd")
    gantry((0, -1), 64.0, [("SYLHET 12 km", -4.2), ("AIRPORT 8 km", 4.2)])
    gantry((1, 0), 78.0, [("CITY CENTRE", -4.2), ("UNIVERSITY", 4.2)])
    billboard(-20.0, 14.9, 0)
    billboard(24.0, -15.0, 180)
    billboard(-14.5, -36.0, 90, 8.0, 4.0)
    glEndList()

    L["furn_e"] = glGenLists(1)
    glNewList(L["furn_e"], GL_COMPILE)
    billboard_emissive(-20.0, 14.9, 0)
    billboard_emissive(24.0, -15.0, 180)
    billboard_emissive(-14.5, -36.0, 90, 8.0, 4.0)
    glEndList()


def build_flyover(rng):
    L["fly"] = glGenLists(1)
    glNewList(L["fly"], GL_COMPILE)
    mat(0, 10)
    z0, z1 = FLY_Z - 7.5, FLY_Z + 7.5
    xe, xr = 110.0, 175.0
    glEnable(GL_TEXTURE_2D)
    glColor3f(1, 1, 1)
    glBindTexture(GL_TEXTURE_2D, TEX["concrete"])
    # concrete deck body (textured sides)
    for (za, zb, nz) in ((z0, z0, -1), (z1, z1, 1)):
        glNormal3f(0, 0, nz)
        glBegin(GL_QUADS)
        glTexCoord2f(-xe / 3.2, (FLY_Y - 1.5) / 3.2); glVertex3f(-xe, FLY_Y - 1.5, za)
        glTexCoord2f(xe / 3.2, (FLY_Y - 1.5) / 3.2); glVertex3f(xe, FLY_Y - 1.5, za)
        glTexCoord2f(xe / 3.2, FLY_Y / 3.2); glVertex3f(xe, FLY_Y, za)
        glTexCoord2f(-xe / 3.2, FLY_Y / 3.2); glVertex3f(-xe, FLY_Y, za)
        glEnd()
    glBindTexture(GL_TEXTURE_2D, TEX["asphalt"])
    glNormal3f(0, 1, 0)
    glBegin(GL_QUADS)
    glTexCoord2f(-xe / 8, 0); glVertex3f(-xe, FLY_Y + 0.01, z0)
    glTexCoord2f(xe / 8, 0); glVertex3f(xe, FLY_Y + 0.01, z0)
    glTexCoord2f(xe / 8, 1.9); glVertex3f(xe, FLY_Y + 0.01, z1)
    glTexCoord2f(-xe / 8, 1.9); glVertex3f(-xe, FLY_Y + 0.01, z1)
    glEnd()
    # ramps down to ground level at both ends
    for sg in (1, -1):
        glBindTexture(GL_TEXTURE_2D, TEX["asphalt"])
        glNormal3f(0, 1, 0)
        glBegin(GL_QUADS)
        glTexCoord2f(0, 0); glVertex3f(sg * xe, FLY_Y + 0.01, z0)
        glTexCoord2f(0, 1.9); glVertex3f(sg * xe, FLY_Y + 0.01, z1)
        glTexCoord2f(8, 1.9); glVertex3f(sg * xr, 0.02, z1)
        glTexCoord2f(8, 0); glVertex3f(sg * xr, 0.02, z0)
        glEnd()
        glBindTexture(GL_TEXTURE_2D, TEX["concrete"])
        for (zz, nz) in ((z0, -1), (z1, 1)):
            glNormal3f(0, 0, nz)
            glBegin(GL_TRIANGLES)
            glTexCoord2f(0, 0); glVertex3f(sg * xe, 0.0, zz)
            glTexCoord2f(10, 0); glVertex3f(sg * xr, 0.0, zz)
            glTexCoord2f(0, 3.3); glVertex3f(sg * xe, FLY_Y, zz)
            glEnd()
    glDisable(GL_TEXTURE_2D)
    glColor3f(0.30, 0.30, 0.32)
    for zz in (-5.4, -1.8, 1.8, 5.4):                                # girders under the deck
        box(-xe, FLY_Y - 2.3, FLY_Z + zz - 0.35, xe, FLY_Y - 1.5, FLY_Z + zz + 0.35)
    glColor3f(0.64, 0.64, 0.62)
    for sg in (-1, 1):                                               # parapets
        box(-xe, FLY_Y, FLY_Z + sg * 7.5 - 0.25, xe, FLY_Y + 1.1, FLY_Z + sg * 7.5 + 0.25)
    box(-xe, FLY_Y, FLY_Z - 0.3, xe, FLY_Y + 0.8, FLY_Z + 0.3)
    glColor3f(1.0, 0.82, 0.05)
    flat(-xe, FLY_Z - 0.55, xe, FLY_Z - 0.45, FLY_Y + 0.02)
    flat(-xe, FLY_Z + 0.45, xe, FLY_Z + 0.55, FLY_Y + 0.02)
    glColor3f(0.9, 0.9, 0.9)
    for sg in (-1, 1):
        flat(-xe, FLY_Z + sg * 6.6, xe, FLY_Z + sg * 6.72, FLY_Y + 0.02)
    # piers: tapered columns with hammerhead cross-beams
    for k in range(0, 6):
        for sg in (1, -1):
            x = sg * (16.0 + 22.0 * k)
            if abs(x) > xe - 4:
                continue
            glColor3f(0.62, 0.62, 0.60)
            for zz in (-3.6, 3.6):
                glBegin(GL_QUADS)
                bot, top = 1.1, 0.8
                hgt = FLY_Y - 2.3
                for (ax_, az_, bx_, bz_, nx, nz) in ((-1, 1, 1, 1, 0, 1), (1, 1, 1, -1, 1, 0), (1, -1, -1, -1, 0, -1), (-1, -1, -1, 1, -1, 0)):
                    glNormal3f(nx, 0.2, nz)
                    glVertex3f(x + ax_ * bot, SIDEWALK_H, FLY_Z + zz + az_ * bot); glVertex3f(x + bx_ * bot, SIDEWALK_H, FLY_Z + zz + bz_ * bot)
                    glVertex3f(x + bx_ * top, hgt, FLY_Z + zz + bz_ * top); glVertex3f(x + ax_ * top, hgt, FLY_Z + zz + az_ * top)
                glEnd()
            box(x - 1.0, FLY_Y - 2.9, FLY_Z - 6.8, x + 1.0, FLY_Y - 2.3, FLY_Z + 6.8)
    # lamp posts on the deck edge
    for k in range(-4, 5):
        x = k * 24.0
        for sg in (-1, 1):
            mat(0.7, 70)
            glColor3f(0.26, 0.27, 0.3)
            tapered(x, FLY_Y + 0.8, FLY_Z + sg * 7.0, 0.11, 0.07, 7.0, 8)
            pl = bezier((0, 7.8), (0, 9.2), (-sg * 1.5, 9.4), (-sg * 3.5, 8.3), 8)
            pts = [(x, FLY_Y + y, FLY_Z + sg * 7.0 + s) for (s, y) in [(a[0], a[1]) for a in pl]]
            for a, b in zip(pts[:-1], pts[1:]):
                tube(a, b, 0.05, 5)
            LAMPS_ALL.append((pts[-1][0], pts[-1][1] - 0.3, pts[-1][2]))
    for sg in (-1, 1):
        stroke_text("UrbanFlow Expressway", -45.0, FLY_Y - 0.8, FLY_Z + sg * 7.58, 0.9, 0 if sg > 0 else 180, (0.95, 0.95, 0.9), 2.0)
        stroke_text("UrbanFlow Expressway", 45.0, FLY_Y - 0.8, FLY_Z + sg * 7.58, 0.9, 0 if sg > 0 else 180, (0.95, 0.95, 0.9), 2.0)
    glEndList()


def build_far(rng):
    L["far"] = glGenLists(1)
    glNewList(L["far"], GL_COMPILE)
    mat(0, 5)
    # hills ring (Sylhet-style green ridges)
    seg, rings = 72, 3
    glBegin(GL_TRIANGLES)
    for i in range(seg):
        a0, a1 = 2 * math.pi * i / seg, 2 * math.pi * (i + 1) / seg
        for rr in range(rings):
            r0, r1 = 520 + rr * 70, 520 + (rr + 1) * 70
            def hgt(a, r):
                return max(0.0, (math.sin(a * 5) * 22 + math.sin(a * 11 + 1.3) * 14 + math.sin(a * 23) * 6 + 32) * (1.0 - (r - 520) / 260.0))
            P = [(r0 * math.cos(a0), hgt(a0, r0), r0 * math.sin(a0)), (r0 * math.cos(a1), hgt(a1, r0), r0 * math.sin(a1)),
                 (r1 * math.cos(a1), hgt(a1, r1), r1 * math.sin(a1)), (r1 * math.cos(a0), hgt(a0, r1), r1 * math.sin(a0))]
            for q in (P[0], P[1], P[2], P[0], P[2], P[3]):
                sh = 0.55 + 0.45 * min(1.0, q[1] / 50.0)
                glColor3f(0.12 * sh + 0.05, 0.30 * sh + 0.08, 0.16 * sh + 0.06)
                glNormal3f(0, 1, 0)
                glVertex3f(*q)
    glEnd()
    glEndList()
    L["far_b"] = glGenLists(1)
    L["far_be"] = glGenLists(1)
    boxes = []
    for _ in range(110):
        a = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(230, 420)
        w, d, h = rng.uniform(14, 30), rng.uniform(14, 30), rng.uniform(25, 120)
        boxes.append((r * math.cos(a), r * math.sin(a), w, d, h))
    for name, emis in (("far_b", False), ("far_be", True)):
        glNewList(L[name], GL_COMPILE)
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, TEX["office_e" if emis else "office"])
        glColor3f(1, 1, 1) if emis else glColor3f(0.72, 0.78, 0.86)
        for (x, z, w, d, h) in boxes:
            if min(abs(x), abs(z)) < 175 and abs(x) < 175 and abs(z) < 175:
                continue
            box_walls(x - w / 2, z - d / 2, x + w / 2, z + d / 2, 0.0, h, 14.0, 16.0)
        glDisable(GL_TEXTURE_2D)
        glEndList()


def build_world(progress=print):
    rng = random.Random(2026)
    LAMPS.clear(); LAMPS_ALL.clear(); SIG_HEADS.clear(); SMART_LEDS.clear(); BUILD_BOXES.clear(); TREES.clear(); PARKED.clear()
    progress("UrbanFlow 3D: generating procedural textures ...")
    build_textures()
    build_misc_lists()
    progress("UrbanFlow 3D: modelling vehicles ...")
    build_vehicle_lists()
    progress("UrbanFlow 3D: growing vegetation ...")
    build_veg_lists()
    progress("UrbanFlow 3D: planning and constructing the city ...")
    specs, greens = plan_city()
    build_buildings(specs)
    build_road()
    build_ground(greens, specs, rng)
    build_furniture(rng)
    build_flyover(rng)
    build_veg(specs, greens, rng)
    build_far(rng)
    build_shadow_lists()
    for k in range(10):                                         # parked vehicles in the outer lanes
        ap = rng.randrange(4)
        kind = rng.choice(["sedan", "hatch", "sedan", "hatch", "truck"])
        PARKED.append(dict(ap=ap, p=-64.0 - 5.6 * k - rng.uniform(0, 2.0), kind=kind, ci=rng.randrange(CAR_COLORS[kind])))
    progress("UrbanFlow 3D: ready.")
# =====================================================================
#  SIMULATION
# =====================================================================
class Vehicle:
    __slots__ = ("ap", "kind", "ci", "L", "vmax", "p", "v", "odo", "wait", "braking", "counted", "flash")

    def __init__(self, ap, kind, ci, p):
        spec = KIND[kind]
        self.ap = ap
        self.kind = kind
        self.ci = ci
        self.L = spec["L"]
        self.vmax = random.uniform(*spec["v"])
        self.p = p
        self.v = self.vmax * 0.85
        self.odo = random.uniform(0, 10)
        self.wait = 0.0
        self.braking = False
        self.counted = p > 0
        self.flash = random.random()


def light_state(axis):
    ph = S.phase
    if axis == 0:
        return "G" if ph == 0 else ("Y" if ph == 1 else "R")
    return "G" if ph == 3 else ("Y" if ph == 4 else "R")


def spawn_vehicle(ap, kind=None, p=SPAWN_P):
    if kind is None:
        kind = random.choices(["sedan", "hatch", "truck", "bus"], weights=[45, 30, 12, 13])[0]
    ci = 0 if kind == "amb" else random.randrange(CAR_COLORS[kind])
    v = Vehicle(ap, kind, ci, p)
    S.vehicles.append(v)
    return v


def approach_clear(ap, need=None):
    rear = 1e9
    for v in S.vehicles:
        if v.ap == ap:
            rear = min(rear, v.p - v.L / 2)
    return rear > SPAWN_P + (need or 26)


def demand(axis):
    c = 0
    for v in S.vehicles:
        if v.ap // 2 == axis and -60 < v.p and v.p + v.L / 2 <= STOP_P + 1.0:
            c += 1
    return c


def junction_clear():
    for v in S.vehicles:
        if v.p + v.L / 2 > -ROAD_HALF and v.p - v.L / 2 < ROAD_HALF:
            return False
    return True


def ambulance_axis():
    best = None
    for v in S.vehicles:
        if v.kind == "amb" and -70 < v.p < ROAD_HALF + 4:
            if best is None or v.p > best.p:
                best = v
    return None if best is None else best.ap // 2


PED_LAT = ROAD_HALF + 0.7


def ped_world(pd):
    """pedestrian position on its zebra crossing -> (x, z, dir_x, dir_z)"""
    c = pd["c"]
    sd = pd["side"]
    lat = sd * PED_LAT - sd * 2 * PED_LAT * pd["u"]
    along = pd["off"] * 1.2
    dirl = -sd
    if c < 2:
        cx = (CROSS_C if c == 0 else -CROSS_C) + along
        return cx, lat, 0.0, float(dirl)
    cz = (CROSS_C if c == 2 else -CROSS_C) + along
    return lat, cz, float(dirl), 0.0


def peds_crossing(axis):
    for pd in S.peds:
        if pd["state"] == "walk" and (0 if pd["c"] < 2 else 1) == axis:
            return True
    return False


def update_signal(dt):
    S.ptime += dt
    amb = ambulance_axis()
    if amb is not None and not S.preempt:
        S.msg("EMERGENCY VEHICLE - signal pre-emption (%s road)" % ("EW" if amb == 0 else "NS"))
    S.preempt = amb is not None
    ph = S.phase
    if ph in (0, 3):
        axis = 0 if ph == 0 else 1
        other = 1 - axis
        if S.adaptive:
            dg, do = demand(axis), demand(other)
            want = S.ptime >= MIN_GREEN and do > 0 and (dg == 0 or S.ptime >= MAX_GREEN)
        else:
            want = S.ptime >= FIXED_GREEN
        if amb is not None:
            if amb == axis:
                want = False
            elif S.ptime >= 2.0:
                want = True
        if want:
            S.phase = ph + 1
            S.ptime = 0.0
    elif ph in (1, 4):
        if S.ptime >= YELLOW_T:
            S.phase = (ph + 1) % 6
            S.ptime = 0.0
    else:
        nxt_axis = 1 if ph == 2 else 0
        if S.ptime >= ALLRED_T and junction_clear() and not peds_crossing(nxt_axis):
            S.phase = (ph + 1) % 6
            S.ptime = 0.0


def update_vehicles(dt):
    states = [light_state(0), light_state(1)]
    for ap in range(4):
        lst = sorted((v for v in S.vehicles if v.ap == ap), key=lambda q: -q.p)
        st = states[ap // 2]
        leader = None
        for v in lst:
            front = v.p + v.L / 2
            target = v.vmax
            if leader is not None:
                gap = leader.p - leader.L / 2 - front
                target = min(target, leader.v + math.sqrt(max(0.0, 2 * COMF * (gap - MIN_GAP))))
                if gap < MIN_GAP * 0.6:
                    target = min(target, leader.v * 0.6)
            if st != "G" and front <= STOP_P + 0.4:
                dist = STOP_P - front
                if st == "R" or dist > v.v * v.v / (2 * BRAKE) + 1.5:
                    target = min(target, math.sqrt(max(0.0, 2 * COMF * max(dist - 0.3, 0.0))))
            dv = max(-BRAKE * dt, min(ACC * dt * (1.8 if v.kind == "amb" else 1.0), target - v.v))
            v.braking = (target < v.v - 0.3) or v.v < 0.3
            v.v = max(0.0, v.v + dv)
            v.p += v.v * dt
            v.odo += v.v * dt
            if leader is not None:
                maxp = leader.p - leader.L / 2 - v.L / 2 - 0.4
                if v.p > maxp:
                    v.p = maxp
                    v.v = min(v.v, leader.v)
            if v.v < 0.5:
                v.wait += dt
            if not v.counted and v.p > 0:
                v.counted = True
                S.passed += 1
                S.pass_times.append(S.t)
            leader = v
    keep = []
    for v in S.vehicles:
        if v.p > ROAD_END:
            S.wait_sum += v.wait
            S.wait_n += 1
            if v is S.follow:
                S.follow = None
        else:
            keep.append(v)
    S.vehicles = keep
    while S.pass_times and S.t - S.pass_times[0] > 60.0:
        S.pass_times.popleft()


def update_spawns(dt):
    for ap in range(4):
        S.spawn_t[ap] -= dt
        if S.spawn_t[ap] <= 0:
            if approach_clear(ap):
                spawn_vehicle(ap)
            S.spawn_t[ap] = random.uniform(0.7, 1.4) * 14.0 / S.density


def ped_may_start(c):
    ax = 0 if c < 2 else 1
    return S.phase == (3 if ax == 0 else 0) and S.ptime < 2.5


def update_peds(dt):
    for pd in S.peds:
        st = pd["state"]
        if st == "idle":
            pd["t"] -= dt
            if pd["t"] <= 0:
                pd["state"] = "wait"
        elif st == "wait":
            if ped_may_start(pd["c"]):
                pd["state"] = "walk"
                pd["u"] = 0.0
        else:
            pd["u"] += dt * PED_SPEED / (2 * PED_LAT)
            pd["anim"] += dt * 7.0
            if pd["u"] >= 1.0:
                pd["u"] = 0.0
                pd["side"] *= -1
                pd["state"] = "idle"
                pd["t"] = random.uniform(2, 7)
                S.peds_crossed += 1


def update_time(dt):
    if S.auto_cycle:
        S.hour = (S.hour + dt * 0.55) % 24
    elif S.hour_moving:
        diff = (S.target_hour - S.hour) % 24
        step = min(diff, 4.0 * dt)
        S.hour = (S.hour + step) % 24
        if diff < 1e-3:
            S.hour_moving = False


def update_weather(dt):
    tgt = 1.0 if S.rain else 0.0
    S.rain_amt += max(-0.5 * dt, min(0.5 * dt, tgt - S.rain_amt))
    S.flash = max(0.0, S.flash - dt * 3.5)
    if S.rain:
        S.lightning_t -= dt
        if S.lightning_t <= 0:
            S.flash = 1.0
            S.lightning_t = random.uniform(6, 16)
    if S.rain_amt > 0.02:
        for d in S.drops:
            d[1] -= 38.0 * dt
            if d[1] < 0:
                d[1] = random.uniform(30, 45)


def compute_sky():
    a = (S.hour - 6.0) / 12.0 * math.pi
    S.sun_h = math.sin(a)
    vx, vy, vz = math.cos(a), math.sin(a), 0.35
    l = math.sqrt(vx * vx + vy * vy + vz * vz)
    S.sun_vec = (vx / l, vy / l, vz / l)
    S.day = smooth(-0.12, 0.18, S.sun_h)
    S.warm = max(0.0, 1 - abs(S.sun_h) / 0.35) * 0.8 if S.sun_h > -0.25 else 0.0
    d = S.day
    zen = lerp3((0.01, 0.015, 0.06), (0.25, 0.50, 0.90), d)
    hor = lerp3((0.04, 0.06, 0.14), (0.70, 0.85, 0.98), d)
    hor = lerp3(hor, (0.98, 0.58, 0.28), S.warm * 0.65)
    zen = lerp3(zen, (0.45, 0.35, 0.55), S.warm * 0.25)
    g = lerp3((0.02, 0.02, 0.04), (0.50, 0.53, 0.58), d)
    zen = lerp3(zen, g, 0.75 * S.rain_amt)
    hor = lerp3(hor, g, 0.75 * S.rain_amt)
    f = S.flash * 0.6
    S.zen = tuple(min(1.0, c + f) for c in zen)
    S.hor = tuple(min(1.0, c + f) for c in hor)


# ---- camera ---------------------------------------------------------
CAM_NAMES = ["HERO", "AERIAL", "STREET", "FOLLOW", "CINEMATIC"]
CAM_FOV = [44.0, 42.0, 62.0, 58.0, 46.0]
CAM_PRESET = {0: (38.0, 25.0, 98.0), 1: (22.0, 58.0, 205.0), 2: (28.0, 4.5, 30.0)}
RAIL = [  # Bezier camera rail (cinematic): (eye) control points, 3 chained cubic segments
    [(62, 9, 62), (30, 3, 40), (22, 4, 14), (30, 5, -6)],
    [(30, 5, -6), (38, 6, -28), (6, 14, -34), (-30, 12, -30)],
    [(-30, 12, -30), (-70, 10, -26), (-70, 18, 40), (-38, 22, 58)],
    [(-38, 22, 58), (-10, 26, 74), (46, 30, 80), (62, 9, 62)],
]


def bez3(P, t):
    m = 1 - t
    return tuple(m ** 3 * P[0][i] + 3 * m * m * t * P[1][i] + 3 * m * t * t * P[2][i] + t ** 3 * P[3][i] for i in range(3))


def pick_follow():
    if S.vehicles:
        cand = [v for v in S.vehicles if -90 < v.p < 60]
        S.follow = random.choice(cand or S.vehicles)
    else:
        S.follow = None


def camera_collide(eye, look):
    """pull the eye toward the look-at point until it is outside every building volume"""
    ex, ey, ez = eye
    for _ in range(24):
        hit = False
        for (x0, z0, x1, z1, h) in BUILD_BOXES:
            if x0 - 1.2 < ex < x1 + 1.2 and z0 - 1.2 < ez < z1 + 1.2 and ey < h + 1.5:
                hit = True
                break
        if not hit:
            break
        ex += (look[0] - ex) * 0.12
        ey += (look[1] - ey) * 0.12
        ez += (look[2] - ez) * 0.12
    return (ex, max(ey, 1.3), ez)


def desired_cam():
    m = S.cam_mode
    if m == 3:
        if S.follow is None or S.follow not in S.vehicles:
            pick_follow()
        v = S.follow
        if v is not None:
            x, z = world(v.ap, v.p, LS * LANE)
            dx, dz = APP[v.ap]
            hh = {"bus": 6.4, "truck": 6.2, "amb": 5.4}.get(v.kind, 3.7)
            back = 8.0 + v.L * 1.0
            return (x - dx * back + (-dz) * 1.4, hh, z - dz * back + dx * 1.4), (x + dx * 12, 1.3, z + dz * 12)
    if m == 4:
        u = (S.clock * 0.012) % 4.0
        seg = int(u)
        eye = bez3(RAIL[seg], u - seg)
        return eye, (0.0, 4.0 + 3.0 * math.sin(S.clock * 0.2), -6.0)
    yaw = math.radians(S.yaw)
    pit = math.radians(S.pitch)
    tx, ty, tz = S.target
    eye = (tx + S.dist * math.cos(pit) * math.sin(yaw), ty + S.dist * math.sin(pit),
           tz + S.dist * math.cos(pit) * math.cos(yaw))
    return eye, (tx, ty, tz)


def set_cam_mode(m, quiet=False):
    S.from_eye, S.from_look, S.from_fov = S.eye, S.look, S.fov
    S.trans = 0.0
    S.trans_len = 2.4
    S.cam_mode = m
    if m in CAM_PRESET:
        S.yaw, S.pitch, S.dist = CAM_PRESET[m]
        S.target = [(0.0, 3.0, 0.0), (0.0, 0.0, -14.0), (0.0, 1.8, 0.0)][m]
    elif m == 3:
        pick_follow()
    if not quiet:
        S.msg("Camera: " + CAM_NAMES[m])


def update_camera(dt):
    eye, look = desired_cam()
    fov = CAM_FOV[S.cam_mode]
    if S.trans < 1.0:
        S.trans = min(1.0, S.trans + dt / S.trans_len)
        t = S.trans * S.trans * (3 - 2 * S.trans)
        S.eye = tuple(lerp(S.from_eye[i], eye[i], t) for i in range(3))
        S.look = tuple(lerp(S.from_look[i], look[i], t) for i in range(3))
        S.fov = lerp(S.from_fov, fov, t)
    else:
        k = 1 - math.exp(-(5.0 if S.cam_mode == 3 else 14.0) * dt)
        S.eye = tuple(lerp(S.eye[i], eye[i], k) for i in range(3))
        S.look = tuple(lerp(S.look[i], look[i], k) for i in range(3))
        S.fov = lerp(S.fov, fov, k)
    if S.cam_mode != 3:
        S.eye = camera_collide(S.eye, S.look)
    if S.eye[1] < 1.2:
        S.eye = (S.eye[0], 1.2, S.eye[2])


def update_fly(dt):
    for c in S.fly:
        c["x"] += c["v"] * dt * c["dir"]
        if abs(c["x"]) > 112:
            c["x"] = -c["x"] * 0.999


def update(dt):
    S.clock += dt
    if not S.paused:
        S.t += dt
        update_time(dt)
        update_weather(dt)
        update_signal(dt)
        update_vehicles(dt)
        update_spawns(dt)
        update_peds(dt)
        update_fly(dt)
    compute_sky()
    update_camera(dt)
    if S.msg_t > 0:
        S.msg_t -= dt


def seed_traffic():
    S.vehicles = []
    for ap in range(4):
        p = -22.0 - random.uniform(0, 8)
        for _ in range(4):
            kind = random.choices(["sedan", "hatch", "truck", "bus"], weights=[45, 30, 12, 13])[0]
            ci = random.randrange(CAR_COLORS[kind])
            v = Vehicle(ap, kind, ci, p)
            S.vehicles.append(v)
            p -= v.L + random.uniform(10, 22)


def reset_world():
    S.vehicles = []
    S.follow = None
    S.phase = 0
    S.ptime = 0.0
    S.t = 0.0
    S.passed = 0
    S.pass_times = deque()
    S.wait_sum = 0.0
    S.wait_n = 0
    S.peds_crossed = 0
    S.spawn_t = [random.uniform(1, 4) for _ in range(4)]
    S.preempt = False
    seed_traffic()
    S.fly = []
    for k in range(9):
        d = 1 if k % 2 == 0 else -1
        kind = random.choice(["sedan", "hatch", "sedan", "bus", "truck"])
        S.fly.append(dict(x=random.uniform(-100, 100), dir=d, v=random.uniform(9, 14), kind=kind,
                          ci=random.randrange(CAR_COLORS[kind]), odo=0.0,
                          z=FLY_Z + (3.4 if d < 0 else -3.4) + (0.0 if kind in ("sedan", "hatch") else 0.0)))
    S.peds = []
    shirts = [(0.85, 0.2, 0.2), (0.2, 0.5, 0.85), (0.95, 0.8, 0.2), (0.3, 0.75, 0.4), (0.8, 0.4, 0.8), (0.95, 0.55, 0.15)]
    for c in range(4):
        for _ in range(2):
            S.peds.append(dict(c=c, off=random.uniform(-1.0, 1.0), side=random.choice((-1, 1)), state="idle",
                               t=random.uniform(0.5, 8), u=0.0, anim=random.uniform(0, 6),
                               col=random.choice(shirts)))


def init_state():
    S.win_w, S.win_h = WIN_W, WIN_H
    S.clock = 0.0
    S.paused = False
    S.adaptive = True
    S.density = 3
    S.hour = 11.0
    S.target_hour = 11.0
    S.hour_moving = False
    S.auto_cycle = False
    S.rain = False
    S.rain_amt = 0.0
    S.flash = 0.0
    S.lightning_t = 5.0
    S.drops = [[random.uniform(-45, 45), random.uniform(0, 45), random.uniform(-45, 45)] for _ in range(520)]
    S.show_map = True
    S.show_help = True
    S.fly = []
    S.cam_mode = 0
    S.yaw, S.pitch, S.dist = CAM_PRESET[0]
    S.target = (0.0, 3.0, 0.0)
    S.trans = 0.0
    S.trans_len = 5.0                     # intro crane shot
    S.eye = (118.0, 100.0, 150.0)
    S.look = (0.0, 6.0, -10.0)
    S.fov = 60.0
    S.from_eye, S.from_look, S.from_fov = S.eye, S.look, S.fov
    S.quality = 2
    S.msg_text = ""
    S.msg_t = 0.0
    S.fps = 60.0
    S.last = time.perf_counter()
    S.dragging = False
    S.mx = S.my = 0

    def _msg(text):
        S.msg_text = text
        S.msg_t = 3.0
    S.msg = _msg
    reset_world()
    compute_sky()




# =====================================================================
#  RENDERER: sky, lights, shadows, reflections, dynamic objects
# =====================================================================
LAMP_COL = {"R": (1.0, 0.15, 0.12), "Y": (1.0, 0.78, 0.1), "G": (0.15, 1.0, 0.35)}
CLOUDS = []
MOON_SKIN = (0.93, 0.93, 0.88)


def veh_palette(kind, ci):
    if kind == "bus":
        return (2, 5, 1, 0)[ci]
    if kind == "truck":
        return (0, 1, 3, 6)[ci]
    if kind == "amb":
        return 4
    return ci


def signal_lamp_on(axis, which):
    return light_state(axis) == which


def build_render_assets():
    """glow sprite, cloud layout, shadow volumes - everything the frame loop needs besides the city"""
    n = 64
    buf = bytearray()
    for j in range(n):
        for i in range(n):
            d = math.hypot((i + 0.5) / n * 2 - 1, (j + 0.5) / n * 2 - 1)
            a = max(0.0, 1.0 - d)
            a = a * a * (3 - 2 * a)
            core = max(0.0, 1.0 - d * 2.2)
            buf += bytes((255, 255, 255, int(255 * min(1.0, a * 0.85 + core * 0.6))))
    TEX["glow"] = glGenTextures(1)
    glBindTexture(GL_TEXTURE_2D, TEX["glow"])
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, n, n, 0, GL_RGBA, GL_UNSIGNED_BYTE, bytes(buf))
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
    rng = random.Random(77)
    CLOUDS.clear()
    for _ in range(22):
        CLOUDS.append(dict(az=rng.uniform(0, 6.283), el=rng.uniform(0.10, 0.62), w=rng.uniform(220, 430), k=rng.uniform(0.7, 1.0)))
    S.cr = (1.0, 0.0, 0.0)
    S.cu = (0.0, 1.0, 0.0)
    S.glows = []
    S.beams = []


def build_shadow_lists():
    L["sh_b"] = glGenLists(1)
    glNewList(L["sh_b"], GL_COMPILE)
    for (x0, z0, x1, z1, h) in BUILD_BOXES:
        box(x0, 0.0, z0, x1, h, z1)
    box(-110, FLY_Y - 1.6, FLY_Z - 7.5, 110, FLY_Y + 1.0, FLY_Z + 7.5)
    for k in range(0, 6):
        for sg in (1, -1):
            x = sg * (16.0 + 22.0 * k)
            for zz in (-3.6, 3.6):
                box(x - 1, 0, FLY_Z + zz - 1, x + 1, FLY_Y - 2, FLY_Z + zz + 1)
    glEndList()
    L["sh_t"] = glGenLists(1)
    glNewList(L["sh_t"], GL_COMPILE)
    shrubs = set(L["shrub"])
    for (lid, x, z, s, y) in TREES:
        if lid in shrubs:
            continue
        if lid in L["tree"]:
            rr, hh, cy = 2.6, 4.0, 4.6
        elif lid in L["conifer"]:
            rr, hh, cy = 1.5, 4.5, 3.2
        else:
            rr, hh, cy = 2.0, 1.4, 6.5
        glPushMatrix()
        glTranslatef(x, y + cy * s, z)
        glScalef(rr * s, hh * s, rr * s)
        glCallList(SPH)
        glPopMatrix()
        box(x - 0.2 * s, y, z - 0.2 * s, x + 0.2 * s, y + cy * s, z + 0.2 * s)
    glEndList()
    for kind, sp in KIND.items():
        VEH_MASS[kind] = glGenLists(1)
        glNewList(VEH_MASS[kind], GL_COMPILE)
        Lh, W = sp["L"] / 2.0, sp["W"] / 2.0
        if kind == "bus":
            box(-Lh, 0.3, -W, Lh, 3.1, W)
        elif kind == "truck":
            box(-Lh, 0.4, -W, Lh * 0.35, 3.2, W)
            box(Lh * 0.4, 0.4, -W, Lh, 2.8, W)
        elif kind == "amb":
            box(-Lh, 0.4, -W, Lh * 0.45, 2.55, W)
            box(Lh * 0.45, 0.4, -W, Lh, 1.5, W)
        else:
            box(-Lh, 0.3, -W, Lh, 0.95, W)
            box(-Lh * 0.4, 0.95, -W * 0.85, Lh * 0.35, 1.45, W * 0.85)
        glEndList()
    L["sh_ped"] = glGenLists(1)
    glNewList(L["sh_ped"], GL_COMPILE)
    box(-0.2, 0.0, -0.3, 0.2, 1.75, 0.3)
    glEndList()


# ---------------------------------------------------------------- lights
def _fv(r, g, b, a=1.0):
    return (r, g, b, a)


def setup_lights():
    d = S.day
    n = 1.0 - d
    rain = S.rain_amt
    sv = S.sun_vec
    sun_i = max(0.0, min(1.0, S.sun_h * 1.7)) * (1.0 - 0.7 * rain)
    sc = lerp3((1.0, 0.97, 0.90), (1.0, 0.62, 0.30), S.warm)
    glEnable(GL_LIGHTING)
    glEnable(GL_LIGHT0)
    glLightfv(GL_LIGHT0, GL_POSITION, (sv[0], sv[1], sv[2], 0.0))
    glLightfv(GL_LIGHT0, GL_AMBIENT, (0, 0, 0, 1))
    glLightfv(GL_LIGHT0, GL_DIFFUSE, _fv(sc[0] * sun_i * 1.15, sc[1] * sun_i * 1.15, sc[2] * sun_i * 1.1))
    glLightfv(GL_LIGHT0, GL_SPECULAR, _fv(sc[0] * sun_i, sc[1] * sun_i, sc[2] * sun_i))
    mv = (-sv[0], max(0.35, -sv[1]), -sv[2] + 0.2)
    mi = n * (1.0 - 0.6 * rain)
    glEnable(GL_LIGHT5)
    glLightfv(GL_LIGHT5, GL_POSITION, (mv[0], mv[1], mv[2], 0.0))
    glLightfv(GL_LIGHT5, GL_AMBIENT, (0, 0, 0, 1))
    glLightfv(GL_LIGHT5, GL_DIFFUSE, _fv(0.30 * mi, 0.36 * mi, 0.58 * mi))
    glLightfv(GL_LIGHT5, GL_SPECULAR, _fv(0.30 * mi, 0.34 * mi, 0.5 * mi))
    fl = S.flash * 0.5
    fz = S.zen
    glEnable(GL_LIGHT6)
    glLightfv(GL_LIGHT6, GL_POSITION, (0.15, 1.0, -0.1, 0.0))
    glLightfv(GL_LIGHT6, GL_AMBIENT, (0, 0, 0, 1))
    glLightfv(GL_LIGHT6, GL_DIFFUSE, _fv(fz[0] * 0.34 + fl, fz[1] * 0.34 + fl, fz[2] * 0.34 + fl))
    glLightfv(GL_LIGHT6, GL_SPECULAR, (0, 0, 0, 1))
    amb = lerp3((0.07, 0.08, 0.13), (0.27, 0.285, 0.31), d)
    glLightModelfv(GL_LIGHT_MODEL_AMBIENT, (amb[0] + fl * 0.4, amb[1] + fl * 0.4, amb[2] + fl * 0.4, 1.0))
    lamp_i = max(0.0, (n - 0.25) / 0.75) ** 1.1 * 2.3
    for i in range(4):
        lid = GL_LIGHT1 + i
        if lamp_i > 0.02 and i < len(LAMPS):
            glEnable(lid)
            x, y, z = LAMPS[i]
            glLightfv(lid, GL_POSITION, (x, y, z, 1.0))
            glLightfv(lid, GL_AMBIENT, (0, 0, 0, 1))
            glLightfv(lid, GL_DIFFUSE, _fv(1.0 * lamp_i, 0.72 * lamp_i, 0.42 * lamp_i))
            glLightfv(lid, GL_SPECULAR, _fv(1.0 * lamp_i, 0.8 * lamp_i, 0.55 * lamp_i))
            glLightf(lid, GL_CONSTANT_ATTENUATION, 1.0)
            glLightf(lid, GL_LINEAR_ATTENUATION, 0.045)
            glLightf(lid, GL_QUADRATIC_ATTENUATION, 0.006)
        else:
            glDisable(lid)


# ---------------------------------------------------------------- sky
def _norm(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def update_cam_vectors():
    f = _norm((S.look[0] - S.eye[0], S.look[1] - S.eye[1], S.look[2] - S.eye[2]))
    r = _norm((f[2], 0.0, -f[0]))
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    # cross(r,f) points up for a right-handed camera: flip if needed
    if u[1] < 0:
        u = (-u[0], -u[1], -u[2])
    S.cr, S.cu = r, u


SKY_RINGS = [-0.30, -0.06, 0.0, 0.04, 0.10, 0.20, 0.36, 0.58, 0.8, 1.0]
SKY_SEG = 28


def draw_sky():
    glDisable(GL_LIGHTING)
    glDisable(GL_DEPTH_TEST)
    glDisable(GL_FOG)
    glDisable(GL_TEXTURE_2D)
    glDepthMask(GL_FALSE)
    glPushMatrix()
    glTranslatef(S.eye[0], S.eye[1], S.eye[2])
    sv = S.sun_vec
    hor, zen = S.hor, S.zen
    d, w = S.day, S.warm
    gl_amt = (0.55 * w + 0.12 * d) * (1.0 - S.rain_amt)

    def col(el, ca, sa):
        if el >= 0:
            t = el ** 0.5
            c = lerp3(hor, zen, min(1.0, t))
        else:
            c = lerp3(hor, tuple(x * 0.8 for x in hor), min(1.0, -el * 4.0))
        dx, dy, dz = ca * math.sqrt(max(0.0, 1 - el * el)), el, sa * math.sqrt(max(0.0, 1 - el * el))
        sd = max(0.0, dx * sv[0] + dy * sv[1] + dz * sv[2])
        g = (sd ** 8) * gl_amt
        return (c[0] + 1.0 * g, c[1] + 0.62 * g, c[2] + 0.30 * g)

    R = 900.0
    for r in range(len(SKY_RINGS) - 1):
        e0, e1 = SKY_RINGS[r], SKY_RINGS[r + 1]
        glBegin(GL_QUAD_STRIP)
        for i in range(SKY_SEG + 1):
            a = 2 * math.pi * i / SKY_SEG
            ca, sa = math.cos(a), math.sin(a)
            for e in (e0, e1):
                c = col(e, ca, sa)
                glColor3f(min(1, c[0]), min(1, c[1]), min(1, c[2]))
                k = math.sqrt(max(0.0, 1 - e * e))
                glVertex3f(R * ca * k, R * e, R * sa * k)
        glEnd()
    # stars
    ns = (1.0 - d) * (1.0 - S.rain_amt)
    if ns > 0.05:
        glPointSize(1.0 + 0.8 * (S.win_h > 900))
        glColor4f(1, 1, 1, ns * 0.9)
        glCallList(L["stars"])
    glPopMatrix()
    glEnable(GL_BLEND)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["glow"])
    cr, cu = S.cr, S.cu
    ex, ey, ez = S.eye

    def sprite(px, py, pz, size, c, a):
        glColor4f(c[0], c[1], c[2], a)
        glBegin(GL_QUADS)
        for (sx, sy, tx, ty) in ((-1, -1, 0, 0), (1, -1, 1, 0), (1, 1, 1, 1), (-1, 1, 0, 1)):
            glTexCoord2f(tx, ty)
            glVertex3f(px + (cr[0] * sx + cu[0] * sy) * size, py + (cr[1] * sx + cu[1] * sy) * size,
                       pz + (cr[2] * sx + cu[2] * sy) * size)
        glEnd()

    if sv[1] > -0.15:
        sc = lerp3((1.0, 0.96, 0.82), (1.0, 0.55, 0.25), w)
        fade = (1.0 - S.rain_amt * 0.85)
        p = (ex + sv[0] * 700, ey + sv[1] * 700, ez + sv[2] * 700)
        sprite(*p, 230, sc, 0.55 * fade)
        sprite(*p, 62, (1, 1, 0.95), 1.0 * fade)
    if sv[1] < 0.2:
        m = _norm((-sv[0], max(0.1, -sv[1]), -sv[2]))
        mp_ = (ex + m[0] * 700, ey + m[1] * 700, ez + m[2] * 700)
        k = (1.0 - d) * (1.0 - S.rain_amt * 0.8)
        sprite(*mp_, 170, (0.45, 0.55, 0.85), 0.35 * k)
        # crescent: white disc with a sky-coloured disc offset in front of it
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glDisable(GL_TEXTURE_2D)
        glColor4f(MOON_SKIN[0], MOON_SKIN[1], MOON_SKIN[2], k)
        glBegin(GL_TRIANGLE_FAN)
        for i in range(33):
            a = 2 * math.pi * i / 32
            for_ = 38.0
            glVertex3f(mp_[0] + (cr[0] * math.cos(a) + cu[0] * math.sin(a)) * for_,
                       mp_[1] + (cr[1] * math.cos(a) + cu[1] * math.sin(a)) * for_,
                       mp_[2] + (cr[2] * math.cos(a) + cu[2] * math.sin(a)) * for_)
        glEnd()
        hc = lerp3(S.hor, S.zen, 0.5)
        glColor4f(hc[0], hc[1], hc[2], k)
        glBegin(GL_TRIANGLE_FAN)
        for i in range(33):
            a = 2 * math.pi * i / 32
            glVertex3f(mp_[0] + (cr[0] * (math.cos(a) * 33 + 17) + cu[0] * (math.sin(a) * 33 + 6)) * 1.0 - m[0] * 6,
                       mp_[1] + (cr[1] * (math.cos(a) * 33 + 17) + cu[1] * (math.sin(a) * 33 + 6)) * 1.0 - m[1] * 6,
                       mp_[2] + (cr[2] * (math.cos(a) * 33 + 17) + cu[2] * (math.sin(a) * 33 + 6)) * 1.0 - m[2] * 6)
        glEnd()
        glEnable(GL_TEXTURE_2D)
    # clouds
    glBindTexture(GL_TEXTURE_2D, TEX["cloud"])
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    cc = lerp3((0.10, 0.12, 0.20), (1.0, 1.0, 1.0), d)
    cc = lerp3(cc, (1.0, 0.62, 0.42), w * 0.6)
    cc = lerp3(cc, (0.42, 0.44, 0.48) if d > 0.5 else (0.06, 0.07, 0.10), S.rain_amt * 0.85)
    for c in CLOUDS:
        az = c["az"] + S.clock * 0.0006
        el = c["el"] * (1.0 - 0.25 * S.rain_amt)
        k = math.sqrt(1 - el * el)
        px, py, pz = ex + 800 * k * math.cos(az), ey + 800 * el, ez + 800 * k * math.sin(az)
        wd = c["w"]
        glColor4f(cc[0] * c["k"], cc[1] * c["k"], cc[2] * c["k"], 0.88 * c["k"] * (0.6 + 0.4 * S.rain_amt + 0.2 * d))
        glBegin(GL_QUADS)
        for (sx, sy, tx, ty) in ((-1, -0.4, 0, 0), (1, -0.4, 1, 0), (1, 0.4, 1, 1), (-1, 0.4, 0, 1)):
            glTexCoord2f(tx, ty)
            glVertex3f(px + (cr[0] * sx + cu[0] * sy * 1.2) * wd * 0.5, py + (cr[1] * sx + cu[1] * sy * 1.2) * wd * 0.5,
                       pz + (cr[2] * sx + cu[2] * sy * 1.2) * wd * 0.5)
        glEnd()
    glDisable(GL_TEXTURE_2D)
    glDepthMask(GL_TRUE)
    glEnable(GL_DEPTH_TEST)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)


# ---------------------------------------------------------------- helpers
def shadow_matrix(h):
    lx, ly, lz = S.sun_vec
    return [1, 0, 0, 0,
            -lx / ly, 0, -lz / ly, 0,
            0, 0, 1, 0,
            lx * h / ly, h, lz * h / ly, 1]


def add_glow(x, y, z, size, col, a=1.0):
    S.glows.append((x, y, z, size, col, a))


def flush_glows():
    if not S.glows:
        return
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["glow"])
    glBlendFunc(GL_SRC_ALPHA, GL_ONE)
    cr, cu = S.cr, S.cu
    glBegin(GL_QUADS)
    for (x, y, z, size, col, a) in S.glows:
        glColor4f(col[0], col[1], col[2], a)
        for (sx, sy, tx, ty) in ((-1, -1, 0, 0), (1, -1, 1, 0), (1, 1, 1, 1), (-1, 1, 0, 1)):
            glTexCoord2f(tx, ty)
            glVertex3f(x + (cr[0] * sx + cu[0] * sy) * size, y + (cr[1] * sx + cu[1] * sy) * size,
                       z + (cr[2] * sx + cu[2] * sy) * size)
    glEnd()
    S.glows = []


def draw_vehicle(kind, ci, x, z, fx, fz, odo, braking=False, y=0.0, siren=False, uid=0):
    sp = KIND[kind]
    hdg = heading_deg(fx, fz)
    r = sp["r"]
    glPushMatrix()
    glTranslatef(x, y, z)
    glRotatef(hdg, 0, 1, 0)
    glCallList(VEH_LISTS[(kind, ci)])
    ang = -math.degrees(odo / r)
    zo = sp["W"] / 2.0 - 0.12
    for wx in sp["wx"]:
        for sg in (1, -1):
            glPushMatrix()
            glTranslatef(wx, r, sg * zo)
            glScalef(1, 1, sg)
            glRotatef(ang, 0, 0, 1)
            glScalef(r, r, r)
            glCallList(L["wheel"])
            glPopMatrix()
    glPopMatrix()
    # lamp glows (world space)
    rx, rz = -fz, fx
    hx, hy, hz = sp["hl_x"], sp["hl_y"], sp["hl_z"]
    n = 1.0 - S.day
    head_i = 0.25 + 0.75 * max(n, S.rain_amt * 0.6)
    for sg in (1, -1):
        px, pz = x + fx * hx + rx * hz * sg, z + fz * hx + rz * hz * sg
        add_glow(px, y + hy, pz, 0.55 + 0.8 * n, (1.0, 0.95, 0.8), 0.35 + 0.65 * n)
        tx, tz = x - fx * hx + rx * hz * sg, z - fz * hx + rz * hz * sg
        bi = 0.30 + (0.7 if braking else 0.0) + 0.1 * n
        add_glow(tx, y + hy + 0.05, tz, 0.35 + (0.5 if braking else 0.15) + 0.2 * n, (1.0, 0.1, 0.06), min(1.0, bi))
    if n > 0.3 or S.rain_amt > 0.5:
        S.beams.append((x + fx * hx, z + fz * hx, fx, fz, y, n))
    if siren:
        ph = (S.clock * 3.0 + uid) % 1.0
        sx_, sz_ = x + fx * 0.3, z + fz * 0.3
        a = 1.0 if ph < 0.5 else 0.0
        add_glow(sx_ + rx * 0.7, y + 2.6, sz_ + rz * 0.7, 1.6, (1.0, 0.1, 0.1), a)
        add_glow(sx_ - rx * 0.7, y + 2.6, sz_ - rz * 0.7, 1.6, (0.15, 0.3, 1.0), 1.0 - a)


def draw_beams():
    if not S.beams:
        return
    glDisable(GL_TEXTURE_2D)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE)
    glBegin(GL_QUADS)
    for (x, z, fx, fz, y, n) in S.beams:
        rx, rz = -fz, fx
        a = 0.26 * max(n, 0.4)
        L0, L1 = 1.0, 17.0
        yy = y + 0.045
        glColor4f(1.0, 0.92, 0.7, a)
        glVertex3f(x + fx * L0 + rx * 0.9, yy, z + fz * L0 + rz * 0.9)
        glVertex3f(x + fx * L0 - rx * 0.9, yy, z + fz * L0 - rz * 0.9)
        glColor4f(1.0, 0.92, 0.7, 0.0)
        glVertex3f(x + fx * L1 - rx * 4.6, yy, z + fz * L1 - rz * 4.6)
        glVertex3f(x + fx * L1 + rx * 4.6, yy, z + fz * L1 + rz * 4.6)
    glEnd()
    S.beams = []


SKIN = [(0.93, 0.76, 0.62), (0.78, 0.58, 0.42), (0.58, 0.40, 0.28), (0.46, 0.30, 0.2)]
HAIR = [(0.08, 0.06, 0.05), (0.2, 0.12, 0.07), (0.05, 0.05, 0.06), (0.35, 0.25, 0.12)]


def draw_ped(pd, idx):
    x, z, dx, dz = ped_world(pd)
    walking = pd["state"] == "walk"
    sw = math.sin(pd["anim"]) * 0.55 if walking else 0.0
    glPushMatrix()
    glTranslatef(x, SIDEWALK_H if pd["state"] != "walk" or 0.02 < pd["u"] < 0.0 else 0.0, z)
    if dx == 0 and dz == 0:
        dx = 1.0
    glRotatef(heading_deg(dx, dz), 0, 1, 0)
    if pd["state"] != "walk":
        pass
    mat(0.1, 10)
    skin = SKIN[idx % 4]
    pants = [(0.15, 0.17, 0.25), (0.25, 0.22, 0.18), (0.1, 0.1, 0.12), (0.3, 0.32, 0.4)][idx % 4]
    for sg, ph in ((1, 1), (-1, -1)):
        glPushMatrix()
        glTranslatef(0, 0.92, sg * 0.11)
        glRotatef(math.degrees(sw) * ph, 0, 0, 1)
        glColor3f(*pants)
        tapered(0, -0.88, 0, 0.055, 0.085, 0.88, 8)
        glColor3f(0.08, 0.08, 0.08)
        box(-0.07, -0.92, -0.06, 0.17, -0.86, 0.06)
        glPopMatrix()
    glColor3f(*pd["col"])
    tapered(0, 0.88, 0, 0.19, 0.17, 0.62, 10)
    glPushMatrix()
    glScalef(1.0, 1.0, 1.0)
    for sg, ph in ((1, -1), (-1, 1)):
        glPushMatrix()
        glTranslatef(0, 1.42, sg * 0.24)
        glRotatef(math.degrees(sw) * ph, 0, 0, 1)
        glColor3f(*pd["col"])
        tapered(0, -0.34, 0, 0.04, 0.055, 0.34, 8)
        glColor3f(*skin)
        tapered(0, -0.6, 0, 0.035, 0.04, 0.26, 8)
        glPopMatrix()
    glPopMatrix()
    glColor3f(*skin)
    tapered(0, 1.5, 0, 0.05, 0.05, 0.08, 8)
    sphere_at(0, 1.64, 0, 0.115)
    glColor3f(*HAIR[idx % 4])
    glPushMatrix()
    glTranslatef(-0.02, 1.68, 0)
    glScalef(0.125, 0.105, 0.125)
    glCallList(SPH)
    glPopMatrix()
    glPopMatrix()
    mat(0.0, 10)


def draw_signal_lamps():
    glDisable(GL_LIGHTING)
    n = 1.0 - S.day
    for (ap, hx, hz, th, yb) in SIG_HEADS:
        st = light_state(ap // 2)
        dx, dz = APP[ap]
        for k, which in enumerate(("G", "Y", "R")):
            on = st == which
            c = LAMP_COL[which]
            y = yb + 0.12 + k * 0.72
            glPushMatrix()
            glTranslatef(hx, y, hz)
            glRotatef(th, 0, 1, 0)
            glTranslatef(0.31, 0.0, 0.0)
            glScalef(0.08, 0.26, 0.26)
            if on:
                glColor3f(min(1, c[0] * 1.2 + 0.2), min(1, c[1] * 1.2 + 0.2), min(1, c[2] * 1.2 + 0.2))
            else:
                glColor3f(c[0] * 0.10, c[1] * 0.10, c[2] * 0.10)
            glCallList(SPH)
            glPopMatrix()
            if on:
                add_glow(hx - dx * 0.4, y, hz - dz * 0.4, 1.25, c, 0.95)
                add_glow(hx - dx * 0.4, y, hz - dz * 0.4, 0.5, (1, 1, 1), 0.8)
    glEnable(GL_LIGHTING)


# ---------------------------------------------------------------- passes
def additive_scene(listnames, k, tex=None):
    """re-draw emissive geometry additively, scaled by k"""
    glDisable(GL_LIGHTING)
    glFogfv(GL_FOG_COLOR, (0, 0, 0, 1))
    glDepthMask(GL_FALSE)
    glEnable(GL_BLEND)
    glBlendFunc(GL_CONSTANT_COLOR, GL_ONE)
    glBlendColor(k, k, k, 1.0)
    glEnable(GL_POLYGON_OFFSET_FILL)
    glPolygonOffset(-2.0, -2.0)
    for n in listnames:
        glCallList(L[n])
    glDisable(GL_POLYGON_OFFSET_FILL)
    glDepthMask(GL_TRUE)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glFogfv(GL_FOG_COLOR, (S.hor[0], S.hor[1], S.hor[2], 1.0))
    glEnable(GL_LIGHTING)
    glDisable(GL_TEXTURE_2D)


def env_glass_pass(strength, tint):
    glDisable(GL_LIGHTING)
    glFogfv(GL_FOG_COLOR, (0, 0, 0, 1))
    glDepthMask(GL_FALSE)
    glEnable(GL_BLEND)
    glBlendFunc(GL_CONSTANT_COLOR, GL_ONE)
    glBlendColor(tint[0] * strength, tint[1] * strength, tint[2] * strength, 1.0)
    glEnable(GL_POLYGON_OFFSET_FILL)
    glPolygonOffset(-2.0, -2.0)
    glEnable(GL_TEXTURE_2D)
    glBindTexture(GL_TEXTURE_2D, TEX["env"])
    glTexGeni(GL_S, GL_TEXTURE_GEN_MODE, GL_SPHERE_MAP)
    glTexGeni(GL_T, GL_TEXTURE_GEN_MODE, GL_SPHERE_MAP)
    glEnable(GL_TEXTURE_GEN_S)
    glEnable(GL_TEXTURE_GEN_T)


def env_glass_end():
    glDisable(GL_TEXTURE_GEN_S)
    glDisable(GL_TEXTURE_GEN_T)
    glDisable(GL_TEXTURE_2D)
    glDisable(GL_POLYGON_OFFSET_FILL)
    glDepthMask(GL_TRUE)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glFogfv(GL_FOG_COLOR, (S.hor[0], S.hor[1], S.hor[2], 1.0))
    glEnable(GL_LIGHTING)


def draw_far():
    glCallList(L["far"])
    glCallList(L["far_b"])


def draw_mirrored_scene(q):
    glPushMatrix()
    glScalef(1.0, -1.0, 1.0)
    setup_lights()
    glCallList(L["build"])
    if q >= 2:
        glCallList(L["veg"])
        glCallList(L["furn"])
        glCallList(L["fly"])
    k = 1.0 - S.day
    if k > 0.03:
        additive_scene(["build_e"], k * 0.9)
    if q >= 2:
        for v in S.vehicles:
            if v.p > -75 and v.p < 70:
                x, z = world(v.ap, v.p, LS * LANE)
                dx, dz = APP[v.ap]
                glPushMatrix()
                glTranslatef(x, 0, z)
                glRotatef(heading_deg(dx, dz), 0, 1, 0)
                glCallList(VEH_LISTS[(v.kind, v.ci)])
                glPopMatrix()
    glPopMatrix()
    setup_lights()


def road_reflection(q, refl):
    glEnable(GL_STENCIL_TEST)
    glStencilMask(1)
    glStencilFunc(GL_ALWAYS, 1, 1)
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE)
    glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
    glDepthMask(GL_FALSE)
    glCallList(L["road"])
    glStencilMask(0)
    glStencilFunc(GL_EQUAL, 1, 1)
    glDepthMask(GL_TRUE)
    glDepthFunc(GL_ALWAYS)
    glDepthRange(1.0, 1.0)
    glCallList(L["road"])                       # push depth to far plane inside the road area only
    glDepthRange(0.0, 1.0)
    glDepthFunc(GL_LEQUAL)
    glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
    glEnable(GL_BLEND)
    glBlendFunc(GL_CONSTANT_ALPHA, GL_ONE_MINUS_CONSTANT_ALPHA)
    glBlendColor(0.0, 0.0, 0.0, refl)
    draw_mirrored_scene(q)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
    glDepthFunc(GL_ALWAYS)
    glCallList(L["road"])                       # restore the real road depth
    glDepthFunc(GL_LEQUAL)
    glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
    glStencilMask(0xFF)
    glDisable(GL_STENCIL_TEST)


def draw_shadows(strength):
    c = 1.0 - strength
    glDisable(GL_LIGHTING)
    glDisable(GL_TEXTURE_2D)
    glDisable(GL_FOG)
    glEnable(GL_BLEND)
    glBlendFunc(GL_ZERO, GL_CONSTANT_COLOR)
    glBlendColor(c, c * 0.97, c * 0.92 + 0.02, 1.0)
    glDepthMask(GL_FALSE)
    glEnable(GL_POLYGON_OFFSET_FILL)
    glPolygonOffset(-3.0, -3.0)
    glEnable(GL_STENCIL_TEST)
    glStencilMask(2)
    glStencilFunc(GL_NOTEQUAL, 2, 2)
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE)
    glColor3f(0, 0, 0)
    glPushMatrix()
    glMultMatrixf(shadow_matrix(SHADOW_Y))
    glCallList(L["sh_b"])
    glCallList(L["sh_t"])
    glPopMatrix()
    glPushMatrix()
    glMultMatrixf(shadow_matrix(0.035))
    for v in S.vehicles:
        x, z = world(v.ap, v.p, LS * LANE)
        dx, dz = APP[v.ap]
        glPushMatrix()
        glTranslatef(x, 0, z)
        glRotatef(heading_deg(dx, dz), 0, 1, 0)
        glCallList(VEH_MASS[v.kind])
        glPopMatrix()
    for pk in PARKED:
        x, z = world(pk["ap"], pk["p"], LS * 6.5)
        dx, dz = APP[pk["ap"]]
        glPushMatrix()
        glTranslatef(x, 0, z)
        glRotatef(heading_deg(dx, dz), 0, 1, 0)
        glCallList(VEH_MASS[pk["kind"]])
        glPopMatrix()
    for pd in S.peds:
        x, z, _, _ = ped_world(pd)
        glPushMatrix()
        glTranslatef(x, 0, z)
        glCallList(L["sh_ped"])
        glPopMatrix()
    glPopMatrix()
    glStencilMask(0xFF)
    glDisable(GL_STENCIL_TEST)
    glDisable(GL_POLYGON_OFFSET_FILL)
    glDepthMask(GL_TRUE)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glEnable(GL_FOG)
    glEnable(GL_LIGHTING)


def draw_rain():
    if S.rain_amt < 0.03:
        return
    glDisable(GL_LIGHTING)
    glDisable(GL_TEXTURE_2D)
    glEnable(GL_BLEND)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glLineWidth(1.0)
    glColor4f(0.75, 0.82, 0.95, 0.38 * S.rain_amt)
    cx, cz = S.eye[0], S.eye[2]
    glBegin(GL_LINES)
    for d in S.drops:
        x, y, z = cx + d[0], d[1], cz + d[2]
        glVertex3f(x, y, z)
        glVertex3f(x - 0.12, y + 1.1, z - 0.08)
    glEnd()
    glEnable(GL_LIGHTING)


def draw_world():
    q = S.quality
    d = S.day
    n = 1.0 - d
    rain = S.rain_amt
    hor = S.hor
    glEnable(GL_FOG)
    glFogfv(GL_FOG_COLOR, (hor[0], hor[1], hor[2], 1.0))
    glFogf(GL_FOG_DENSITY, 0.0013 + 0.0045 * rain + 0.0004 * n)
    setup_lights()
    glEnable(GL_LIGHTING)
    glColor3f(1, 1, 1)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    mat(0.0, 10)
    # --- far backdrop + ground + static city
    draw_far()
    glCallList(L["ground"])
    glCallList(L["build"])
    glCallList(L["fly"])
    glCallList(L["veg"])
    glCallList(L["furn"])
    # --- road (glossier when wet / at night)
    wet = rain
    mat(0.10 + 0.55 * wet + 0.12 * n, 24 + 70 * wet)
    glCallList(L["road"])
    mat(0.0, 10)
    refl = max(0.0, min(0.45, 0.05 + 0.40 * wet + 0.10 * n))
    if q >= 1 and (q >= 2 or wet > 0.1 or n > 0.4):
        road_reflection(q, refl)
    glCallList(L["mark"])
    # --- shadows
    sun_vis = S.sun_h
    if q >= 1 and sun_vis > 0.06:
        st = 0.50 * min(1.0, sun_vis * 3.0) * (1.0 - 0.85 * rain) * d
        if st > 0.02:
            draw_shadows(st)
    # --- emissive windows / signs at night, reflective glass
    k = n * (1.0 - 0.15 * rain) + S.flash * 0.0
    if k > 0.04:
        additive_scene(["build_e", "far_be", "furn_e"], k * (0.85 + 0.15 * math.sin(S.clock * 2.0)))
    if q >= 1:
        env_glass_pass((0.20 + 0.18 * wet) * (0.25 + 0.75 * d), lerp3((0.45, 0.55, 0.9), (0.85, 0.95, 1.0), d))
        glCallList(L["build_g"])
        env_glass_end()
    # --- dynamic objects
    S.glows = []
    S.beams = []
    for v in S.vehicles:
        x, z = world(v.ap, v.p, LS * LANE)
        dx, dz = APP[v.ap]
        draw_vehicle(v.kind, v.ci, x, z, dx, dz, v.odo, v.braking, 0.0, v.kind == "amb", int(v.flash * 10))
    for pk in PARKED:
        x, z = world(pk["ap"], pk["p"], LS * 6.5)
        dx, dz = APP[pk["ap"]]
        draw_vehicle(pk["kind"], pk["ci"], x, z, dx, dz, 3.0, False)
    for c in S.fly:
        draw_vehicle(c["kind"], c["ci"], c["x"], c["z"], float(c["dir"]), 0.0, c["x"], False, FLY_Y + 0.03)
    for i, pd in enumerate(S.peds):
        draw_ped(pd, i)
    if q >= 2:
        env_glass_pass(0.45 * (0.2 + 0.8 * d), (0.7, 0.85, 1.0))
        for v in S.vehicles:
            x, z = world(v.ap, v.p, LS * LANE)
            dx, dz = APP[v.ap]
            glPushMatrix()
            glTranslatef(x, 0, z)
            glRotatef(heading_deg(dx, dz), 0, 1, 0)
            glCallList(VEH_GLASS[v.kind])
            glPopMatrix()
        env_glass_end()
    draw_signal_lamps()
    # --- light effects
    glDisable(GL_LIGHTING)
    if n > 0.25:
        k = (n - 0.25) / 0.75
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE)
        glDepthMask(GL_FALSE)
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, TEX["glow"])
        glBegin(GL_QUADS)
        for (x, y, z) in LAMPS_ALL:
            gy = FLY_Y + 0.05 if y > FLY_Y - 1 else 0.2
            glColor4f(1.0, 0.68, 0.34, 0.55 * k)
            for (sx, sz, tx, ty) in ((-1, -1, 0, 0), (1, -1, 1, 0), (1, 1, 1, 1), (-1, 1, 0, 1)):
                glTexCoord2f(tx, ty)
                glVertex3f(x + sx * 9.5, gy, z + sz * 9.5)
        glEnd()
        glDepthMask(GL_TRUE)
        for (x, y, z) in LAMPS_ALL:
            add_glow(x, y, z, 1.9, (1.0, 0.75, 0.4), 0.9 * k)
        for (x, y, z) in SMART_LEDS:
            add_glow(x, y, z, 0.7, (0.4, 0.8, 1.0), 0.8 * k)
    glDepthMask(GL_FALSE)
    draw_beams()
    flush_glows()
    glDepthMask(GL_TRUE)
    draw_rain()
    glDisable(GL_TEXTURE_2D)
    glEnable(GL_LIGHTING)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)


# ---------------------------------------------------------------- frame
def display():
    w, h = S.win_w, S.win_h
    glViewport(0, 0, w, h)
    glClearColor(S.hor[0], S.hor[1], S.hor[2], 1.0)
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT)
    glMatrixMode(GL_PROJECTION)
    glLoadIdentity()
    gluPerspective(S.fov, w / float(max(h, 1)), 0.5, 1800.0)
    glMatrixMode(GL_MODELVIEW)
    glLoadIdentity()
    gluLookAt(S.eye[0], S.eye[1], S.eye[2], S.look[0], S.look[1], S.look[2], 0, 1, 0)
    update_cam_vectors()
    draw_sky()
    draw_world()
    draw_hud()
    glutSwapBuffers()

# =====================================================================
#  HUD  (2D overlay + minimap with Cohen-Sutherland clipping)
# =====================================================================
def begin_2d():
    glDisable(GL_DEPTH_TEST)
    glDisable(GL_LIGHTING)
    glDisable(GL_FOG)
    glMatrixMode(GL_PROJECTION)
    glPushMatrix()
    glLoadIdentity()
    gluOrtho2D(0, S.win_w, 0, S.win_h)
    glMatrixMode(GL_MODELVIEW)
    glPushMatrix()
    glLoadIdentity()


def end_2d():
    glMatrixMode(GL_PROJECTION)
    glPopMatrix()
    glMatrixMode(GL_MODELVIEW)
    glPopMatrix()
    glEnable(GL_DEPTH_TEST)


def panel(x0, y0, x1, y1, a=0.62):
    glColor4f(0.03, 0.04, 0.08, a)
    glBegin(GL_QUADS)
    glVertex2f(x0, y0); glVertex2f(x1, y0); glVertex2f(x1, y1); glVertex2f(x0, y1)
    glEnd()


def text2d(x, y, s, col=(1, 1, 1), font=None):
    if font is None:
        font = GLUT_BITMAP_HELVETICA_12
    glColor3f(*col)
    glRasterPos2f(x, y)
    for ch in s:
        glutBitmapCharacter(font, ord(ch))


def circle2d(cx, cy, r, col):
    glColor3f(*col)
    glBegin(GL_TRIANGLE_FAN)
    glVertex2f(cx, cy)
    for i in range(21):
        a = 2 * math.pi * i / 20
        glVertex2f(cx + r * math.cos(a), cy + r * math.sin(a))
    glEnd()


def draw_axis_lamps(x, y, axis):
    st = light_state(axis)
    for i, (which, c) in enumerate((("R", (1, 0.15, 0.15)), ("Y", (1, 0.8, 0.1)), ("G", (0.15, 1, 0.3)))):
        circle2d(x + i * 20, y, 7, c if st == which else (c[0] * 0.18, c[1] * 0.18, c[2] * 0.18))


def fmt_hour(h):
    return "%02d:%02d" % (int(h), int((h % 1) * 60))


def draw_hud():
    W, H = S.win_w, S.win_h
    begin_2d()
    glEnable(GL_BLEND)
    # ---- left panel
    panel(10, H - 190, 420, H - 10)
    text2d(20, H - 34, "UrbanFlow 3D - Smart City Traffic Visualizer", (0.95, 0.93, 0.88), GLUT_BITMAP_HELVETICA_18)
    text2d(20, H - 54, "Track C  |  Game & Graphics  |  CSE, LU", (0.65, 0.62, 0.58))
    text2d(20, H - 82, "EW", (0.9, 0.9, 0.9))
    draw_axis_lamps(52, H - 78, 0)
    text2d(140, H - 82, "NS", (0.9, 0.9, 0.9))
    draw_axis_lamps(172, H - 78, 1)
    names = {0: "EW GREEN", 1: "EW YELLOW", 2: "ALL RED", 3: "NS GREEN", 4: "NS YELLOW", 5: "ALL RED"}
    text2d(250, H - 82, "%s  %.1fs" % (names[S.phase], S.ptime), (0.9, 0.9, 0.6))
    text2d(20, H - 108, "Signals: %s%s" % ("ADAPTIVE (smart)" if S.adaptive else "FIXED TIMER",
                                          "   [EMERGENCY PRE-EMPTION]" if S.preempt else ""),
           (1.0, 0.45, 0.45) if S.preempt else (0.5, 0.95, 0.6))
    text2d(20, H - 128, "Time %s (%s)   Weather: %s   Traffic: %d/5" % (
        fmt_hour(S.hour), "DAY" if S.day > 0.5 else "NIGHT", "RAIN" if S.rain else "CLEAR", S.density),
        (0.85, 0.9, 1.0))
    text2d(20, H - 148, "Camera: %s   FPS: %d   Quality: %s%s" % (
        CAM_NAMES[S.cam_mode], S.fps, QUALITY_NAMES[S.quality], "   [PAUSED]" if S.paused else ""),
        (0.85, 0.9, 1.0))
    text2d(20, H - 172, "H = help   M = minimap   S = screenshot", (0.55, 0.55, 0.6))

    # ---- right stats panel
    avg_wait = S.wait_sum / S.wait_n if S.wait_n else 0.0
    q = [0, 0, 0, 0]
    for v in S.vehicles:
        if v.v < 1.0 and -60 < v.p <= STOP_P + 1.5:
            q[v.ap] += 1
    panel(W - 280, H - 190, W - 10, H - 10)
    text2d(W - 268, H - 34, "LIVE TRAFFIC STATS", (0.95, 0.93, 0.88), GLUT_BITMAP_HELVETICA_18)
    text2d(W - 268, H - 60, "Vehicles on road : %d" % len(S.vehicles))
    text2d(W - 268, H - 80, "Passed junction  : %d   (%d / min)" % (S.passed, len(S.pass_times)))
    text2d(W - 268, H - 100, "Avg waiting time : %.1f s" % avg_wait)
    text2d(W - 268, H - 120, "Queue  E:%d  W:%d  S:%d  N:%d" % (q[0], q[1], q[2], q[3]))
    text2d(W - 268, H - 140, "Pedestrians crossed: %d" % S.peds_crossed)
    text2d(W - 268, H - 160, "Drive side: %s-hand traffic" % ("LEFT" if DRIVE_LEFT else "RIGHT"), (0.65, 0.65, 0.7))

    # ---- toast message
    if S.msg_t > 0:
        s = S.msg_text
        panel(W / 2 - 8 - len(s) * 4.6, H - 70, W / 2 + 8 + len(s) * 4.6, H - 40, 0.7)
        text2d(W / 2 - len(s) * 4.2, H - 61, s, (1, 0.95, 0.6))

    # ---- help
    if S.show_help:
        lines = ["Mouse drag/arrows orbit | wheel zoom | 1-5 camera | TAB next car | Q quality",
                 "N day/night | T auto cycle | W rain | A adaptive signals",
                 "E ambulance | [ ] density | P pause | R reset | ESC quit"]
        panel(10, 10, 520, 18 + 18 * len(lines) + 6)
        for i, l in enumerate(lines):
            text2d(20, 18 + (len(lines) - 1 - i) * 18 + 4, l, (0.8, 0.85, 0.8))
    if S.show_map:
        draw_minimap()
    end_2d()


def draw_minimap():
    size = 220
    mg = 14
    x0 = S.win_w - size - mg
    y0 = mg
    x1 = x0 + size
    y1 = y0 + size
    R = 60.0

    def mp(wx, wz):
        return x0 + (wx + R) / (2 * R) * size, y1 - (wz + R) / (2 * R) * size

    panel(x0 - 4, y0 - 4, x1 + 4, y1 + 22, 0.75)
    text2d(x0, y1 + 6, "SENSOR MAP (Cohen-Sutherland clipped)", (0.8, 0.85, 0.9), GLUT_BITMAP_HELVETICA_10)
    glColor3f(0.08, 0.18, 0.08)
    glBegin(GL_QUADS)
    glVertex2f(x0, y0); glVertex2f(x1, y0); glVertex2f(x1, y1); glVertex2f(x0, y1)
    glEnd()
    # roads
    glColor3f(0.28, 0.28, 0.30)
    ax, ay = mp(-R, -ROAD_HALF)
    bx, by = mp(R, ROAD_HALF)
    glBegin(GL_QUADS)
    glVertex2f(ax, ay); glVertex2f(bx, ay); glVertex2f(bx, by); glVertex2f(ax, by)
    glEnd()
    ax, ay = mp(-ROAD_HALF, -R)
    bx, by = mp(ROAD_HALF, R)
    glBegin(GL_QUADS)
    glVertex2f(ax, ay); glVertex2f(bx, ay); glVertex2f(bx, by); glVertex2f(ax, by)
    glEnd()

    # vehicles + sensor rays (clipped with Cohen-Sutherland to the map window)
    glLineWidth(1.0)
    for v in S.vehicles:
        wx, wz = world(v.ap, v.p, LS * LANE)
        dx, dz = APP[v.ap]
        fx, fz = wx + dx * v.L / 2, wz + dz * v.L / 2
        sx, sy = mp(fx, fz)
        ex, ey = mp(fx + dx * 28, fz + dz * 28)
        r = cs_clip(sx, sy, ex, ey, x0, x1, y0, y1)
        if r:
            glColor4f(1.0, 0.9, 0.3, 0.55)
            glBegin(GL_LINES)
            glVertex2f(r[0], r[1]); glVertex2f(r[2], r[3])
            glEnd()
    for v in S.vehicles:
        wx, wz = world(v.ap, v.p, LS * LANE)
        px, py = mp(wx, wz)
        if x0 < px < x1 and y0 < py < y1:
            col = (1.0, 0.2, 0.2) if v.kind == "amb" else PALETTE[veh_palette(v.kind, v.ci)]
            glColor3f(*col)
            hl = max(2.0, v.L * size / (2 * R) / 2)
            if v.ap < 2:
                glBegin(GL_QUADS)
                glVertex2f(px - hl, py - 1.6); glVertex2f(px + hl, py - 1.6)
                glVertex2f(px + hl, py + 1.6); glVertex2f(px - hl, py + 1.6)
                glEnd()
            else:
                glBegin(GL_QUADS)
                glVertex2f(px - 1.6, py - hl); glVertex2f(px + 1.6, py - hl)
                glVertex2f(px + 1.6, py + hl); glVertex2f(px - 1.6, py + hl)
                glEnd()
    # signals + pedestrians
    for ap in range(4):
        wx, wz = world(ap, STOP_P, LS * 7.0)
        px, py = mp(wx, wz)
        st = light_state(ap // 2)
        circle2d(px, py, 3.2, LAMP_COL[st])
    for pd in S.peds:
        if pd["state"] == "walk":
            wx, wz, _, _ = ped_world(pd)
            px, py = mp(wx, wz)
            circle2d(px, py, 1.8, (1, 1, 1))
    # camera marker + frustum edges (clipped)
    ex_, ez_ = S.eye[0], S.eye[2]
    lx, lz = S.look[0] - ex_, S.look[2] - ez_
    ang = math.atan2(lz, lx)
    cpx, cpy = mp(ex_, ez_)
    for da in (-0.48, 0.48):
        tx, tz = ex_ + 160 * math.cos(ang + da), ez_ + 160 * math.sin(ang + da)
        tpx, tpy = mp(tx, tz)
        r = cs_clip(cpx, cpy, tpx, tpy, x0, x1, y0, y1)
        if r:
            glColor4f(0.4, 0.8, 1.0, 0.7)
            glBegin(GL_LINES)
            glVertex2f(r[0], r[1]); glVertex2f(r[2], r[3])
            glEnd()
    if x0 < cpx < x1 and y0 < cpy < y1:
        circle2d(cpx, cpy, 3.5, (0.4, 0.8, 1.0))


# =====================================================================
#  GLUT CALLBACKS
# =====================================================================
def tick(_=0):
    now = time.perf_counter()
    dt = min(0.05, now - S.last)
    S.last = now
    if dt > 0:
        S.fps = lerp(S.fps, 1.0 / dt, 0.05)
    update(dt)
    glutPostRedisplay()
    glutTimerFunc(16, tick, 0)


def reshape(w, h):
    S.win_w, S.win_h = max(w, 1), max(h, 1)


def screenshot():
    w, h = S.win_w, S.win_h
    glPixelStorei(GL_PACK_ALIGNMENT, 1)
    data = glReadPixels(0, 0, w, h, GL_RGB, GL_UNSIGNED_BYTE)
    if not isinstance(data, (bytes, bytearray)):
        data = data.tobytes()
    rows = [data[i * w * 3:(i + 1) * w * 3] for i in range(h)][::-1]
    raw = b"".join(rows)
    name = time.strftime("urbanflow_%Y%m%d_%H%M%S")
    try:
        from PIL import Image
        Image.frombytes("RGB", (w, h), raw).save(name + ".png")
        name += ".png"
    except Exception:
        name += ".ppm"
        with open(name, "wb") as f:
            f.write(b"P6\n%d %d\n255\n" % (w, h))
            f.write(raw)
    S.msg("Saved " + name)


def keyboard(key, x, y):
    try:
        k = key.decode("latin-1")
    except Exception:
        return
    kl = k.lower()
    if k == "\x1b":
        sys.exit(0)
    elif kl == "n":
        day_now = 6 < S.hour < 18
        S.target_hour = 0.0 if day_now else 12.0
        S.hour_moving = True
        S.auto_cycle = False
        S.msg("Switching to " + ("NIGHT" if day_now else "DAY"))
    elif kl == "t":
        S.auto_cycle = not S.auto_cycle
        S.msg("Auto day-night cycle: " + ("ON" if S.auto_cycle else "OFF"))
    elif kl == "w":
        S.rain = not S.rain
        S.msg("Rain: " + ("ON" if S.rain else "OFF"))
    elif kl == "a":
        S.adaptive = not S.adaptive
        S.msg("Signals: " + ("ADAPTIVE (sensor based)" if S.adaptive else "FIXED TIMER"))
    elif kl == "e":
        order = list(range(4))
        random.shuffle(order)
        for ap in order:
            if approach_clear(ap, 40):
                spawn_vehicle(ap, "amb")
                S.msg("Ambulance dispatched - %s" % APP_NAME[ap])
                break
        else:
            S.msg("Roads busy - try again")
    elif kl == "p":
        S.paused = not S.paused
    elif kl == "r":
        reset_world()
        S.msg("World reset")
    elif kl == "m":
        S.show_map = not S.show_map
    elif kl == "h":
        S.show_help = not S.show_help
    elif kl == "s":
        screenshot()
    elif k == "[":
        S.density = max(1, S.density - 1)
        S.msg("Traffic density %d/5" % S.density)
    elif k == "]":
        S.density = min(5, S.density + 1)
        S.msg("Traffic density %d/5" % S.density)
    elif k == "\t":
        pick_follow()
        if S.cam_mode != 3:
            set_cam_mode(3)
    elif kl == "q":
        S.quality = (S.quality + 2) % 3
        S.msg("Quality: " + QUALITY_NAMES[S.quality])
    elif k in "12345":
        set_cam_mode(int(k) - 1)
    elif k in "+=":
        S.dist = max(15, S.dist * 0.9)
    elif k in "-_":
        S.dist = min(260, S.dist * 1.1)


def special(key, x, y):
    if key == GLUT_KEY_LEFT:
        S.yaw -= 4
    elif key == GLUT_KEY_RIGHT:
        S.yaw += 4
    elif key == GLUT_KEY_UP:
        S.pitch = min(86, S.pitch + 3)
    elif key == GLUT_KEY_DOWN:
        S.pitch = max(3, S.pitch - 3)
    elif key == GLUT_KEY_PAGE_UP:
        S.dist = max(15, S.dist * 0.9)
    elif key == GLUT_KEY_PAGE_DOWN:
        S.dist = min(260, S.dist * 1.1)


def mouse(button, state, x, y):
    if button == GLUT_LEFT_BUTTON:
        S.dragging = (state == GLUT_DOWN)
        S.mx, S.my = x, y
    elif state == GLUT_DOWN and button == 3:
        S.dist = max(15, S.dist * 0.92)
    elif state == GLUT_DOWN and button == 4:
        S.dist = min(260, S.dist * 1.08)


def wheel(wheel_no, direction, x, y):
    if direction > 0:
        S.dist = max(15, S.dist * 0.92)
    else:
        S.dist = min(260, S.dist * 1.08)


def motion(x, y):
    if S.dragging:
        S.yaw -= (x - S.mx) * 0.4
        S.pitch = max(3.0, min(86.0, S.pitch + (y - S.my) * 0.3))
        S.mx, S.my = x, y
        if S.cam_mode in (3, 4):
            S.yaw, S.pitch, S.dist = CAM_PRESET[0]
            S.target = (0.0, 3.0, 0.0)
            set_cam_mode(0, True)


def init_gl():
    global Q
    Q = gluNewQuadric()
    gluQuadricNormals(Q, GLU_SMOOTH)
    gluQuadricTexture(Q, GL_FALSE)
    glEnable(GL_DEPTH_TEST)
    glDepthFunc(GL_LEQUAL)
    glEnable(GL_BLEND)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    glEnable(GL_NORMALIZE)
    glEnable(GL_COLOR_MATERIAL)
    glColorMaterial(GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE)
    glLightModeli(GL_LIGHT_MODEL_TWO_SIDE, 1)
    glLightModeli(GL_LIGHT_MODEL_LOCAL_VIEWER, 1)
    try:
        glLightModeli(GL_LIGHT_MODEL_COLOR_CONTROL, GL_SEPARATE_SPECULAR_COLOR)
    except Exception:
        pass
    glShadeModel(GL_SMOOTH)
    glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_MODULATE)
    glFogi(GL_FOG_MODE, GL_EXP2)
    glHint(GL_FOG_HINT, GL_NICEST)
    glHint(GL_PERSPECTIVE_CORRECTION_HINT, GL_NICEST)
    glEnable(GL_POINT_SMOOTH)
    glEnable(GL_LINE_SMOOTH)
    glClearStencil(0)
    build_world()
    build_render_assets()


def main():
    glutInit(sys.argv)
    glutInitDisplayMode(GLUT_DOUBLE | GLUT_RGB | GLUT_DEPTH | GLUT_STENCIL | GLUT_MULTISAMPLE)
    glutInitWindowSize(WIN_W, WIN_H)
    glutInitWindowPosition(60, 40)
    glutCreateWindow(b"UrbanFlow 3D - Smart City Traffic Visualizer")
    init_gl()
    init_state()
    glutDisplayFunc(display)
    glutReshapeFunc(reshape)
    glutKeyboardFunc(keyboard)
    glutSpecialFunc(special)
    glutMouseFunc(mouse)
    glutMotionFunc(motion)
    try:
        glutMouseWheelFunc(wheel)
    except Exception:
        pass
    S.last = time.perf_counter()
    glutTimerFunc(0, tick, 0)
    print("UrbanFlow 3D running. Press H in the window for controls.")
    glutMainLoop()


if __name__ == "__main__":
    main()
