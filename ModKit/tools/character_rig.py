"""Shared rig helpers for Stage Tour character packs.

The carrier skeleton is the Stage Tour MaleLarge rig (EldricVeyne). This module
holds the code that fits a model to that rig:

- auto-fixes for converted models: neck length, hand fit, shoulder blend
- joint name matching for skinned models (glTF and others)
- geometric auto-weights for static models (OBJ and others)

Vertex dicts used here:
    {'pos': [x, y, z], 'normal': [x, y, z], 'tangent': [x, y, z, w],
     'uv': (u, v), 'weights': {carrier_bone_name: weight}}
Parts:
    {'name': str, 'slot': 0 body | 1 head, 'verts': [vertex dicts],
     'faces': [(a, b, c)], 'texture': record or None, 'blend': bool}
"""
import json
import math

FINGERS = ('Thumb', 'Index', 'Middle', 'Ring', 'Pinky')

OUTGOING = {
    'Root_M': 'Spine1_M', 'Spine1_M': 'Spine2_M', 'Spine2_M': 'Spine3_M',
    'Spine3_M': 'Chest_M', 'Chest_M': 'Neck_M', 'Neck_M': 'Head_M',
    'Scapula_L': 'Shoulder_L', 'Scapula_R': 'Shoulder_R',
    'Shoulder_L': 'Elbow_L', 'Shoulder_R': 'Elbow_R',
    'Elbow_L': 'Wrist_L', 'Elbow_R': 'Wrist_R',
    'Wrist_L': 'MiddleFinger1_L', 'Wrist_R': 'MiddleFinger1_R',
    'Hip_L': 'Knee_L', 'Hip_R': 'Knee_R',
    'Knee_L': 'Ankle_L', 'Knee_R': 'Ankle_R',
    'Ankle_L': 'Toes_L', 'Ankle_R': 'Toes_R',
    'Toes_L': 'ToesEnd_L', 'Toes_R': 'ToesEnd_R',
}
for _side in ('L', 'R'):
    for _finger in FINGERS:
        for _k in (1, 2, 3):
            OUTGOING['%sFinger%d_%s' % (_finger, _k, _side)] = '%sFinger%d_%s' % (_finger, _k + 1, _side)

PARENT = {
    'Hip_L': 'Root_M', 'Hip_R': 'Root_M', 'Spine1_M': 'Root_M',
    'Spine2_M': 'Spine1_M', 'Spine3_M': 'Spine2_M', 'Chest_M': 'Spine3_M',
    'Neck_M': 'Chest_M', 'Head_M': 'Neck_M',
    'Scapula_L': 'Chest_M', 'Scapula_R': 'Chest_M',
    'Shoulder_L': 'Scapula_L', 'Shoulder_R': 'Scapula_R',
    'Elbow_L': 'Shoulder_L', 'Elbow_R': 'Shoulder_R',
    'Wrist_L': 'Elbow_L', 'Wrist_R': 'Elbow_R',
    'Knee_L': 'Hip_L', 'Knee_R': 'Hip_R',
    'Ankle_L': 'Knee_L', 'Ankle_R': 'Knee_R',
    'Toes_L': 'Ankle_L', 'Toes_R': 'Ankle_R',
    'ToesEnd_L': 'Toes_L', 'ToesEnd_R': 'Toes_R',
}
for _side in ('L', 'R'):
    for _finger in FINGERS:
        for _k in (1, 2, 3, 4):
            PARENT['%sFinger%d_%s' % (_finger, _k, _side)] = (
                'Wrist_' + _side if _k == 1 else '%sFinger%d_%s' % (_finger, _k - 1, _side))

NECK_CHIN_DROP = 0.10
NECK_MAX_DROP = 0.10
NECK_WIDEN = 0.15
SHOULDER_BLEND_X0 = 0.11
SHOULDER_BLEND_X1 = 0.19
FINGER_TIP_EXT = 0.025
FINGER_MIN_WEIGHT = 0.10


def load_carrier(path):
    with open(path, 'r', encoding='utf-8') as handle:
        raw = json.load(handle)
    body_pos = {n: tuple(p) for n, p in zip(raw['BodyBones'], raw['BodyBindPositions'])}
    head_pos = {n: tuple(p) for n, p in zip(raw['HeadBones'], raw['HeadBindPositions'])}
    return {'raw': raw, 'body_pos': body_pos, 'head_pos': head_pos}


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _len(a):
    return math.sqrt(_dot(a, a))


def _norm(a):
    length = _len(a)
    if length < 1e-9:
        return (0.0, 1.0, 0.0)
    return (a[0] / length, a[1] / length, a[2] / length)


def _rotate(v, axis, angle):
    """Rodrigues rotation of v around a unit axis by angle (radians)."""
    c = math.cos(angle)
    s = math.sin(angle)
    d = _dot(axis, v)
    cr = _cross(axis, v)
    return (v[0] * c + cr[0] * s + axis[0] * d * (1 - c),
            v[1] * c + cr[1] * s + axis[1] * d * (1 - c),
            v[2] * c + cr[2] * s + axis[2] * d * (1 - c))


def rotation_between(a, b):
    """Return (axis, angle) that rotates unit vector a onto unit vector b."""
    a = _norm(a)
    b = _norm(b)
    d = max(-1.0, min(1.0, _dot(a, b)))
    if d > 0.999999:
        return (0.0, 1.0, 0.0), 0.0
    if d < -0.999999:
        axis = _cross(a, (1.0, 0.0, 0.0))
        if _len(axis) < 1e-6:
            axis = _cross(a, (0.0, 1.0, 0.0))
        return _norm(axis), math.pi
    axis = _cross(a, b)
    return _norm(axis), math.acos(d)


def _apply_rot(v, rot):
    axis, angle = rot
    if angle == 0.0:
        return v
    return _rotate(v, axis, angle)


def _clamp(value, low, high):
    return max(low, min(high, value))


def _point_segment_distance(p, a, b):
    ab = _sub(b, a)
    denom = _dot(ab, ab)
    if denom < 1e-12:
        return _len(_sub(p, a)), 0.0
    t = _clamp(_dot(_sub(p, a), ab) / denom, 0.0, 1.0)
    q = _add(a, _mul(ab, t))
    return _len(_sub(p, q)), t



def fix_neck(parts, carrier):
    """Lower the head so the chin sits at the carrier chin height.

    The head mesh is weighted to Head_M; lowering those vertices by the same
    amount compresses the neck skin instead of stretching it. Returns the drop.
    """
    head_y = carrier['head_pos']['Head_M'][1]
    target = head_y - NECK_CHIN_DROP
    chin = None
    for part in parts:
        if part['slot'] != 1:
            continue
        for v in part['verts']:
            if v['weights'].get('Head_M', 0.0) > 0.5:
                y = v['pos'][1]
                if chin is None or y < chin:
                    chin = y
    if chin is None:
        return 0.0
    drop = _clamp(chin - target, 0.0, NECK_MAX_DROP)
    if drop <= 1e-4:
        return 0.0
    neck_axis = (0.0, -0.02)
    for part in parts:
        if part['slot'] != 1:
            continue
        for v in part['verts']:
            w = v['weights']
            h = w.get('Head_M', 0.0)
            if h > 0.0:
                v['pos'][1] -= drop * h
            n = w.get('Neck_M', 0.0)
            if n > 0.25 and NECK_WIDEN > 0.0:
                scale = 1.0 + NECK_WIDEN * n
                v['pos'][0] = neck_axis[0] + (v['pos'][0] - neck_axis[0]) * scale
                v['pos'][2] = neck_axis[1] + (v['pos'][2] - neck_axis[1]) * scale
    return drop


def _finger_names(finger, side):
    return ['%sFinger%d_%s' % (finger, k, side) for k in (1, 2, 3, 4)]


def _principal_axis(points, hint):
    """Dominant axis of a point cloud by power iteration on its covariance."""
    n = len(points)
    cx = sum(p[0] for p in points) / n
    cy = sum(p[1] for p in points) / n
    cz = sum(p[2] for p in points) / n
    c = (cx, cy, cz)
    cov = [[0.0] * 3 for _ in range(3)]
    for p in points:
        d = (p[0] - cx, p[1] - cy, p[2] - cz)
        for i in range(3):
            for j in range(3):
                cov[i][j] += d[i] * d[j]
    e = _norm(hint)
    for _ in range(40):
        e = _norm((cov[0][0] * e[0] + cov[0][1] * e[1] + cov[0][2] * e[2],
                   cov[1][0] * e[0] + cov[1][1] * e[1] + cov[1][2] * e[2],
                   cov[2][0] * e[0] + cov[2][1] * e[1] + cov[2][2] * e[2]))
    return c, e


def _centroid(points):
    n = len(points)
    return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n, sum(p[2] for p in points) / n)


def _chain_joints(chain):
    """Segment lengths and cumulative arc fractions of a polyline."""
    segs = [_len(_sub(chain[i + 1], chain[i])) for i in range(len(chain) - 1)]
    total = sum(segs)
    joints = [0.0]
    acc = 0.0
    for seg in segs:
        acc += seg
        joints.append(acc / total if total > 1e-9 else 0.0)
    return segs, joints


def _poly_point(chain, segs, u):
    """Point and local direction at arc fraction u along a polyline."""
    total = sum(segs)
    target = _clamp(u, 0.0, 1.0) * total
    acc = 0.0
    for i, seg in enumerate(segs):
        if target <= acc + seg or i == len(segs) - 1:
            f = 0.0 if seg < 1e-12 else _clamp((target - acc) / seg, 0.0, 1.0)
            a, b = chain[i], chain[i + 1]
            return _add(a, _mul(_sub(b, a), f)), _norm(_sub(b, a))
        acc += seg
    return chain[-1], (0.0, 1.0, 0.0)


def _chain_weights(u, joints):
    """Weights for the four finger bones at arc fraction u.

    joints are the cumulative arc fractions of C1..C4 and the tip. Each joint
    is shared 50/50 between the two bones that meet there, so the skin bends
    smoothly at the joint. The weights sum to 1: the base is fully Finger1 and
    the tip is fully Finger4.
    """
    if joints[-1] < 1e-9:
        return [1.0, 0.0, 0.0, 0.0]
    u = _clamp(u, 0.0, 1.0)
    weights = [0.0, 0.0, 0.0, 0.0]
    for k in range(4):
        a, b = joints[k], joints[k + 1]
        if u <= b or k == 3:
            f = 0.0 if b - a < 1e-9 else _clamp((u - a) / (b - a), 0.0, 1.0)
            if f < 0.5:
                if k == 0:
                    weights[0] += 1.0
                else:
                    weights[k] += 0.5 + f
                    weights[k - 1] += 0.5 - f
            else:
                if k == 3:
                    weights[3] += 1.0
                else:
                    weights[k] += 1.5 - f
                    weights[k + 1] += f - 0.5
            break
    return weights


def _frame(u, v):
    """Orthonormal frame (u, v, w) from a main axis u and a side vector v."""
    u = _norm(u)
    v = _norm(_sub(v, _mul(u, _dot(v, u))))
    return u, v, _cross(u, v)


def _rot_from_frames(src, dst):
    """Rotation matrix that maps the src frame axes onto the dst frame axes."""
    us, vs, ws = src
    ud, vd, wd = dst
    return [[ud[i] * us[j] + vd[i] * vs[j] + wd[i] * ws[j] for j in range(3)] for i in range(3)]


def _mat_vec(m, v):
    return (m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
            m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
            m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2])


def fit_hands(parts, carrier):
    """Fit the source hand geometry onto the carrier hand and re-weight it.

    A source hand (GHWT) is a complete hand, but its size, wrist position and
    finger pose differ from the carrier hand. For each side:
    - one similarity transform moves the palm: the wrist anchor goes to the
      carrier wrist and the knuckles go to the carrier knuckles;
    - each finger is mapped along its carrier finger chain (arc length and
      cross-section), so the finger lies on the carrier finger bones;
    - finger weights are rebuilt along the chain (joints shared 50/50); the
      palm follows only the wrist bone and other finger weights fold into the
      wrist. Fingers with too few vertices are left out of the fit;
    - a wrist skin band between the sleeve and the hand (a cuff part: at
      least 90 % Wrist and Elbow weights) is stretched with the hand: its
      hand-side end follows the moved hand and its sleeve-side end stays with
      the sleeve.
    Returns the number of fitted hands.
    """
    pos = carrier['body_pos']
    hand_parts = []
    cuff_parts = []
    for part in parts:
        if part['slot'] != 0:
            continue
        total = 0.0
        hand = 0.0
        wrist = 0.0
        elbow = 0.0
        for v in part['verts']:
            for bone, weight in v['weights'].items():
                total += weight
                if bone.startswith(('Thumb', 'Index', 'Middle', 'Ring', 'Pinky', 'Wrist_')):
                    hand += weight
                if bone.startswith('Wrist_'):
                    wrist += weight
                elif bone.startswith('Elbow_'):
                    elbow += weight
        if total <= 0.0:
            continue
        if hand / total > 0.5:
            hand_parts.append(part)
        elif (wrist + elbow) / total > 0.9 and wrist / total > 0.05:
            cuff_parts.append(part)
    knuckles = ('Index', 'Middle', 'Ring', 'Pinky')
    fitted = 0
    for side in ('L', 'R'):
        wrist = pos['Wrist_' + side]
        names = {f: _finger_names(f, side) for f in FINGERS}
        all_names = {n for group in names.values() for n in group}
        items = []
        for part in hand_parts:
            for v in part['verts']:
                w = v['weights']
                if not w:
                    continue
                if sum(w.get(n, 0.0) for n in all_names) + w.get('Wrist_' + side, 0.0) > FINGER_MIN_WEIGHT:
                    items.append(v)
        if not items:
            continue
        palm_pts = [v['pos'] for v in items
                    if max(v['weights'].items(), key=lambda kv: kv[1])[0] == 'Wrist_' + side]
        if len(palm_pts) < 4:
            continue
        palm_c = _centroid(palm_pts)
        prox = {}
        distal = {}
        for f in FINGERS:
            pts = [tuple(v['pos']) for v in items
                   if sum(v['weights'].get(n, 0.0) for n in names[f]) > 0.5]
            if len(pts) < 4:
                continue
            c, axis = _principal_axis(pts, _sub(_centroid(pts), palm_c))
            if _dot(axis, _sub(_centroid(pts), palm_c)) < 0.0:
                axis = _mul(axis, -1.0)
            proj = [_dot(_sub(p, c), axis) for p in pts]
            prox[f] = _add(c, _mul(axis, min(proj)))
            distal[f] = _add(c, _mul(axis, max(proj)))
        kn_ok = [f for f in knuckles if f in prox]
        if len(kn_ok) < 2:
            continue
        kn_s = _centroid([prox[f] for f in kn_ok])
        palm_axis = _norm(_sub(kn_s, palm_c))
        projs = [_dot(tuple(v['pos']), palm_axis) for v in items]
        lo, hi = min(projs), max(projs)
        cut = lo + (hi - lo) * 0.10
        top = [tuple(v['pos']) for v, t in zip(items, projs) if t <= cut]
        if len(top) < 3:
            continue
        wrist_src = _centroid(top)
        src_frame = _frame(_sub(kn_s, wrist_src), _sub(prox[kn_ok[-1]], prox[kn_ok[0]]))
        chains = {}
        chain_segs = {}
        chain_joints = {}
        for f in FINGERS:
            chain = [pos['%sFinger%d_%s' % (f, k, side)] for k in (1, 2, 3, 4)]
            tip_dir = _norm(_sub(chain[3], chain[2]))
            chain = chain + [_add(chain[3], _mul(tip_dir, FINGER_TIP_EXT))]
            chains[f] = chain
            chain_segs[f], chain_joints[f] = _chain_joints(chain)
        kn_c = _centroid([chains[f][0] for f in kn_ok])
        dst_frame = _frame(_sub(kn_c, wrist), _sub(chains[kn_ok[-1]][0], chains[kn_ok[0]][0]))
        rot = _rot_from_frames(src_frame, dst_frame)
        scale = _len(_sub(kn_c, wrist)) / max(1e-6, _len(_sub(kn_s, wrist_src)))
        moved = _mat_vec(rot, wrist_src)
        shift = (wrist[0] - scale * moved[0], wrist[1] - scale * moved[1], wrist[2] - scale * moved[2])

        def place(p):
            q = _mat_vec(rot, p)
            return (scale * q[0] + shift[0], scale * q[1] + shift[1], scale * q[2] + shift[2])

        for v in items:
            w = v['weights']
            p0 = place(tuple(v['pos']))
            finger_weights = {}
            fold = {}
            for f in FINGERS:
                wf = sum(w.get(n, 0.0) for n in names[f])
                if wf > FINGER_MIN_WEIGHT:
                    finger_weights[f] = wf
                elif wf > 0.0:
                    fold[f] = wf
            new_pos = p0
            finger_sum = sum(sum(w.get(n, 0.0) for n in names[f]) for f in FINGERS)
            nonfinger = sum(w.values()) - finger_sum
            new_w = {'Wrist_' + side: nonfinger} if nonfinger > 1e-6 else {}
            fit_f = [f for f in finger_weights if f in prox]
            if fit_f:
                f = max(fit_f, key=lambda key: finger_weights[key])
                wf = finger_weights[f]
                src_a, src_b = place(prox[f]), place(distal[f])
                ab = _sub(src_b, src_a)
                t = _clamp(_dot(_sub(p0, src_a), ab) / max(1e-12, _dot(ab, ab)), 0.0, 1.0)
                q_dst, dir_dst = _poly_point(chains[f], chain_segs[f], t)
                dir_src = _norm(ab)
                off = _sub(p0, _add(src_a, _mul(ab, t)))
                perp = _sub(off, _mul(dir_src, _dot(off, dir_src)))
                mapped = _add(q_dst, _apply_rot(perp, rotation_between(dir_src, dir_dst)))
                blend = min(1.0, wf)
                new_pos = tuple(p0[i] + (mapped[i] - p0[i]) * blend for i in range(3))
                chain_w = _chain_weights(t, chain_joints[f])
                for n in names[f]:
                    new_w.pop(n, None)
                for k, n in enumerate(names[f]):
                    value = wf * chain_w[k]
                    if value > 1e-4:
                        new_w[n] = new_w.get(n, 0.0) + value
                for other in finger_weights:
                    if other != f:
                        fold[other] = finger_weights[other]
            else:
                for other in finger_weights:
                    fold[other] = finger_weights[other]
            for other, ow in fold.items():
                for n in names[other]:
                    new_w.pop(n, None)
                new_w['Wrist_' + side] = new_w.get('Wrist_' + side, 0.0) + ow
            total = sum(new_w.values())
            if total > 1e-9:
                new_w = {k: value / total for k, value in new_w.items() if value / total > 1e-4}
            v['pos'] = list(new_pos)
            v['weights'] = new_w
        _stretch_cuffs(cuff_parts, side, place)
        fitted += 1
    if fitted:
        for part in hand_parts + cuff_parts:
            recompute_normals(part)
    return fitted


def _band_rings(band, src_pos, fr):
    """Group the vertices of a wrist band into rings from sleeve to hand.

    The band is a strip of rings around the wrist. In the source mesh the
    rings are stacked along the band axis (from the sleeve-side centroid to
    the hand-side centroid), so the projection on that axis separates them.
    Returns a list of rings (lists of vertex indices) or None when the band
    does not split into clean rings.
    """
    lo = min(fr[i] for i in band)
    hi = max(fr[i] for i in band)
    if hi - lo < 1e-6:
        return None
    low = [src_pos[i] for i in band if fr[i] <= lo + 0.02]
    high = [src_pos[i] for i in band if fr[i] >= (lo + hi) * 0.5]
    if not low or not high:
        return None
    c0 = _centroid(low)
    c1 = _centroid(high)
    axis = _sub(c1, c0)
    length = _len(axis)
    if length < 1e-6:
        return None
    axis = _mul(axis, 1.0 / length)
    proj = {i: _dot(_sub(src_pos[i], c0), axis) for i in band}
    order = sorted(band, key=lambda i: proj[i])
    gaps = [proj[order[k + 1]] - proj[order[k]] for k in range(len(order) - 1)]
    if not gaps:
        return None
    cut = 0.5 * max(gaps)
    rings = []
    current = [order[0]]
    for k in range(len(order) - 1):
        if gaps[k] > cut:
            rings.append(current)
            current = []
        current.append(order[k + 1])
    rings.append(current)
    if len(rings) < 2:
        return None
    sizes = sorted(len(ring) for ring in rings)
    median = sizes[len(sizes) // 2]
    changed = True
    while changed:
        changed = False
        for index, ring in enumerate(rings):
            if len(ring) > median * 1.5:
                ring.sort(key=lambda i: proj[i])
                best = max(range(len(ring) - 1), key=lambda k: proj[ring[k + 1]] - proj[ring[k]])
                rings[index:index + 1] = [ring[:best + 1], ring[best + 1:]]
                changed = True
                break
    if any(len(ring) < median * 0.5 or len(ring) > median * 1.5 for ring in rings):
        return None
    return rings


def _stretch_cuffs(cuff_parts, side, place):
    """Stretch wrist skin bands from the sleeve end to the moved hand.

    A cuff part is a wrist band between the sleeve and the hand: its vertices
    are weighted only to Elbow (sleeve side) and Wrist (hand side). The band
    is a strip of rings, so each ring must move as one: the sleeve-side ring
    stays at the sleeve, the hand-side ring follows the moved hand, and the
    rings between them are blended between the old position and place(old)
    with a smoothstep on the ring index. The Wrist/Elbow weights of each ring
    are set to the same fraction; other weights stay. When the rings cannot
    be found, the blend uses the wrist weight fraction instead. A band with
    no wrist gradient is left unchanged.
    """
    wrist_name = 'Wrist_' + side
    elbow_name = 'Elbow_' + side
    for part in cuff_parts:
        verts = part['verts']
        band = []
        fr = {}
        for index, v in enumerate(verts):
            w = v['weights']
            wrist_w = w.get(wrist_name, 0.0)
            elbow_w = w.get(elbow_name, 0.0)
            if wrist_w + elbow_w > 0.5:
                band.append(index)
                fr[index] = wrist_w / (wrist_w + elbow_w)
        if not band:
            continue
        src_pos = {i: tuple(verts[i]['src_pos']) for i in band if 'src_pos' in verts[i]}
        rings = _band_rings(band, src_pos, fr) if len(src_pos) == len(band) else None
        f_of = {}
        pos_of = {}
        if rings:
            count = len(rings) - 1
            old_c = [_centroid([tuple(verts[i]['pos']) for i in ring]) for ring in rings]
            end_c = place(old_c[-1])
            old_axis = _norm(_sub(old_c[-1], old_c[0]))
            new_axis = _norm(_sub(end_c, old_c[0]))
            rot = rotation_between(old_axis, new_axis)
            for r, ring in enumerate(rings):
                t = r / count
                f = t * t * (3.0 - 2.0 * t)
                centre = tuple(old_c[0][k] + (end_c[k] - old_c[0][k]) * t for k in range(3))
                placed_c = place(old_c[r])
                for i in ring:
                    f_of[i] = f
                    old = tuple(verts[i]['pos'])
                    moved = place(old)
                    off = tuple((old[k] - old_c[r][k]) * (1.0 - f)
                                + (moved[k] - placed_c[k]) * f for k in range(3))
                    off = _apply_rot(off, rot)
                    pos_of[i] = tuple(centre[k] + off[k] for k in range(3))
        else:
            lo = min(fr.values())
            hi = max(fr.values())
            if hi - lo < 1e-6:
                continue
            for i in band:
                t = _clamp((fr[i] - lo) / (hi - lo), 0.0, 1.0)
                f_of[i] = t * t * (3.0 - 2.0 * t)
                old = tuple(verts[i]['pos'])
                moved = place(old)
                pos_of[i] = tuple(old[k] + (moved[k] - old[k]) * f_of[i] for k in range(3))
        for i in band:
            v = verts[i]
            f = f_of[i]
            v['pos'] = list(pos_of[i])
            w = v['weights']
            band_w = w.get(wrist_name, 0.0) + w.get(elbow_name, 0.0)
            new_w = {k: val for k, val in w.items() if k not in (wrist_name, elbow_name)}
            if band_w * f > 1e-4:
                new_w[wrist_name] = band_w * f
            if band_w * (1.0 - f) > 1e-4:
                new_w[elbow_name] = band_w * (1.0 - f)
            total = sum(new_w.values())
            if total > 1e-9:
                new_w = {k: val / total for k, val in new_w.items() if val / total > 1e-4}
            v['weights'] = new_w


def recompute_normals(part):
    """Rebuild smooth vertex normals and tangents from the part geometry.

    fit_hands moves the hand and stretches the wrist band, so the source
    normals no longer match the surface. Normals are area-weighted averages
    of the adjacent face normals (split vertices keep their own faces, so
    hard edges stay hard); tangents come from the UVs.
    """
    verts = part['verts']
    faces = part['faces']
    nrm = [[0.0, 0.0, 0.0] for _ in verts]
    tan = [[0.0, 0.0, 0.0] for _ in verts]
    bit = [[0.0, 0.0, 0.0] for _ in verts]
    for a, b, c in faces:
        pa, pb, pc = verts[a]['pos'], verts[b]['pos'], verts[c]['pos']
        e1 = _sub(pb, pa)
        e2 = _sub(pc, pa)
        fn = _cross(e1, e2)
        for i in (a, b, c):
            nrm[i][0] += fn[0]
            nrm[i][1] += fn[1]
            nrm[i][2] += fn[2]
        ua, ub, uc = verts[a]['uv'], verts[b]['uv'], verts[c]['uv']
        du1 = ub[0] - ua[0]
        dv1 = ub[1] - ua[1]
        du2 = uc[0] - ua[0]
        dv2 = uc[1] - ua[1]
        det = du1 * dv2 - du2 * dv1
        if abs(det) <= 1e-12:
            continue
        r = 1.0 / det
        tx = (e1[0] * dv2 - e2[0] * dv1) * r
        ty = (e1[1] * dv2 - e2[1] * dv1) * r
        tz = (e1[2] * dv2 - e2[2] * dv1) * r
        bx = (e2[0] * du1 - e1[0] * du2) * r
        by = (e2[1] * du1 - e1[1] * du2) * r
        bz = (e2[2] * du1 - e1[2] * du2) * r
        for i in (a, b, c):
            tan[i][0] += tx
            tan[i][1] += ty
            tan[i][2] += tz
            bit[i][0] += bx
            bit[i][1] += by
            bit[i][2] += bz
    for i, v in enumerate(verts):
        n = tuple(nrm[i])
        if _len(n) < 1e-12:
            n = tuple(v['normal'])
        n = _norm(n)
        t = tuple(tan[i])
        d = _dot(t, n)
        t = (t[0] - n[0] * d, t[1] - n[1] * d, t[2] - n[2] * d)
        if _len(t) < 1e-12:
            t = _cross(n, (0.0, 1.0, 0.0))
            if _len(t) < 1e-12:
                t = _cross(n, (1.0, 0.0, 0.0))
        t = _norm(t)
        w = -1.0 if _dot(_cross(n, t), tuple(bit[i])) < 0.0 else 1.0
        v['normal'] = n
        v['tangent'] = (t[0], t[1], t[2], w)


def fix_shoulders(parts, carrier):
    """Blend the shirt shoulder cap from Scapula to Shoulder.

    The torso shell's shoulder cap is weighted to Scapula in the source rig.
    When the carrier arm lowers, the sleeve rotates with Shoulder but the cap
    stays, so it sticks out over the sleeve. Moving part of the Scapula weight
    to Shoulder with a smooth falloff on |x| keeps the cap under the sleeve
    and leaves the collar and chest untouched. Returns the number of changed
    vertices.
    """
    changed = 0
    for part in parts:
        if part['slot'] != 0:
            continue
        for v in part['verts']:
            w = v['weights']
            if not w:
                continue
            x = v['pos'][0]
            ax = abs(x)
            if ax <= SHOULDER_BLEND_X0:
                continue
            side = 'L' if x < 0.0 else 'R'
            scapula = 'Scapula_' + side
            if scapula not in w:
                continue
            t = _clamp((ax - SHOULDER_BLEND_X0) / (SHOULDER_BLEND_X1 - SHOULDER_BLEND_X0), 0.0, 1.0)
            f = t * t * (3.0 - 2.0 * t)
            move = w[scapula] * f
            if move <= 1e-6:
                continue
            w[scapula] -= move
            if w[scapula] <= 1e-4:
                del w[scapula]
            shoulder = 'Shoulder_' + side
            w[shoulder] = w.get(shoulder, 0.0) + move
            changed += 1
    return changed


def apply_autofixes(parts, carrier, fit_hand_geometry=False):
    """Run the neck, hand and shoulder fixes on converted parts.

    fit_hand_geometry moves source hand geometry onto the carrier hand. It is
    for GHWTDE conversions, where the source hand is a complete hand at its
    own size and pose. Imported models are already retargeted or auto-weighted
    to the carrier hand, so they skip it.
    """
    report = {}
    report['neck_drop'] = fix_neck(parts, carrier)
    report['hands'] = fit_hands(parts, carrier) if fit_hand_geometry else 0
    report['shoulders'] = fix_shoulders(parts, carrier)
    return report



_PREFIXES = ('mixamorig', 'armature', 'bip01', 'bip001', 'bip0', 'biped', 'def', 'jnt', 'joint',
             'bone', 'rig', 'valvebiped', 'character', 'char', 'skel', 'skeleton', 'org', 'grp', 'root')
_FINGER_WORDS = {'thumb': 'Thumb', 'index': 'Index', 'middle': 'Middle', 'ring': 'Ring',
                 'pinky': 'Pinky', 'little': 'Pinky'}


def _tokens(name):
    out = []
    cur = ''
    for ch in name:
        if ch.isalnum():
            if cur and ((ch.isupper() and cur[-1].islower()) or
                        (ch.isdigit() != cur[-1].isdigit())):
                out.append(cur)
                cur = ch
            else:
                cur += ch
        else:
            if cur:
                out.append(cur)
                cur = ''
    if cur:
        out.append(cur)
    return [t.lower() for t in out]


def _side_of(tokens):
    for t in tokens:
        if t in ('left', 'l'):
            return 'L'
        if t in ('right', 'r'):
            return 'R'
    return None


def _strip_prefixes(tokens):
    out = list(tokens)
    while out and out[0] in _PREFIXES:
        out.pop(0)
    return out


def map_joint_name(name):
    """Map a source joint name to a carrier bone name, or None."""
    if not name:
        return None
    tokens = _strip_prefixes(_tokens(name))
    if not tokens:
        return None
    joined = ''.join(tokens)
    side = _side_of(tokens)
    finger = None
    for t in tokens:
        if t in _FINGER_WORDS:
            finger = _FINGER_WORDS[t]
            break
    if finger is None:
        return None
    if side is None:
        return None
    seg = None
    for t in tokens:
        if t.isdigit():
            seg = int(t)
            break
        if t in ('proximal', 'base', 'metacarpal', 'a', '1'):
            seg = 1
        elif t in ('intermediate', 'mid', 'middle', 'b', '2'):
            seg = 2
        elif t in ('distal', 'top', 'tip', 'c', '3'):
            seg = 3
    if seg is None:
        seg = 1
    seg = max(1, min(4, seg))
    return '%sFinger%d_%s' % (finger, seg, side)


def map_joint_name_full(name):
    """Map a source joint name to a carrier bone name, or None."""
    if not name:
        return None
    finger = map_joint_name(name)
    if finger is not None:
        return finger
    tokens = _strip_prefixes(_tokens(name))
    if not tokens:
        return None
    joined = ''.join(tokens)
    side = _side_of(tokens)
    if 'head' in joined or 'skull' in joined or 'jaw' in joined or 'eye' in joined:
        return 'Head_M'
    if 'neck' in joined:
        return 'Neck_M'
    if 'hips' in joined or 'pelvis' in joined or 'hip' in tokens and 'upper' not in joined and 'leg' not in joined:
        return 'Root_M'
    if 'upperchest' in joined or 'chest' in joined:
        return 'Chest_M'
    if 'spine' in tokens:
        idx = tokens.index('spine')
        nxt = tokens[idx + 1] if idx + 1 < len(tokens) else ''
        if nxt.isdigit():
            number = int(nxt)
            if nxt.startswith('0'):
                return {0: 'Spine1_M', 1: 'Spine1_M', 2: 'Spine2_M', 3: 'Spine3_M'}.get(number, 'Chest_M')
            return {1: 'Spine2_M', 2: 'Spine3_M'}.get(number, 'Chest_M')
        return 'Spine1_M'
    if 'spine3' in joined or 'spine03' in joined:
        return 'Spine3_M'
    if 'spine2' in joined or 'spine02' in joined:
        return 'Spine2_M'
    if 'spine1' in joined or 'spine01' in joined or 'spine' in joined:
        return 'Spine1_M'
    if 'root' in joined:
        return 'Root_M'
    if side is None:
        return None
    if 'clavicle' in joined or 'shoulder' in joined or 'collar' in joined:
        return 'Scapula_' + side
    if 'upperarm' in joined or 'uparm' in joined or 'arm' in tokens and 'fore' not in joined and 'lower' not in joined:
        return 'Shoulder_' + side
    if 'forearm' in joined or 'lowerarm' in joined or 'elbow' in joined:
        return 'Elbow_' + side
    if 'hand' in joined or 'wrist' in joined:
        return 'Wrist_' + side
    if 'upperleg' in joined or 'upleg' in joined or 'thigh' in joined:
        return 'Hip_' + side
    if 'lowerleg' in joined or 'calf' in joined or 'shin' in joined or 'knee' in joined:
        return 'Knee_' + side
    if 'leg' in tokens:
        return 'Knee_' + side
    if 'foot' in joined or 'ankle' in joined:
        return 'Ankle_' + side
    if 'toeend' in joined or ('toe' in tokens and 'end' in tokens):
        return 'ToesEnd_' + side
    if 'toe' in joined or 'ball' in joined:
        return 'Toes_' + side
    return None



def _nearest_weights(point, segments, count=2):
    """Inverse-square distance weights for the nearest bone segments."""
    scored = []
    for name, a, b in segments:
        dist, _t = _point_segment_distance(point, a, b)
        scored.append((dist, name))
    scored.sort(key=lambda item: item[0])
    chosen = scored[:count]
    weights = {}
    total = 0.0
    for dist, name in chosen:
        w = 1.0 / ((dist + 0.015) ** 2)
        weights[name] = weights.get(name, 0.0) + w
        total += w
    return {name: w / total for name, w in weights.items()}


def auto_weight_static(point, is_head, carrier):
    """Geometric auto-weights for a static model vertex in carrier space."""
    x, y, z = point
    pos = carrier['body_pos']
    if is_head:
        head_y = carrier['head_pos']['Head_M'][1]
        neck_y = carrier['head_pos']['Neck_M'][1]
        if y >= head_y:
            return {'Head_M': 1.0}
        if y <= neck_y:
            return {'Neck_M': 1.0}
        f = (y - neck_y) / (head_y - neck_y)
        return {'Head_M': f, 'Neck_M': 1.0 - f}
    side = 'L' if x < 0.0 else 'R'
    hip_y = pos['Root_M'][1] - 0.06
    shoulder_x = abs(pos['Shoulder_L'][0])
    arm_segs = [
        ('Scapula_' + side, pos['Scapula_' + side], pos['Shoulder_' + side]),
        ('Shoulder_' + side, pos['Shoulder_' + side], pos['Elbow_' + side]),
        ('Elbow_' + side, pos['Elbow_' + side], pos['Wrist_' + side]),
        ('Wrist_' + side, pos['Wrist_' + side], pos['MiddleFinger1_' + side]),
    ]
    for finger in FINGERS:
        for k in (1, 2, 3, 4):
            name = '%sFinger%d_%s' % (finger, k, side)
            a = pos[name]
            nxt = OUTGOING.get(name)
            if nxt is not None:
                b = pos[nxt]
            else:
                prev = pos['%sFinger%d_%s' % (finger, k - 1, side)]
                b = _add(a, _mul(_norm(_sub(a, prev)), FINGER_TIP_EXT))
            arm_segs.append((name, a, b))
    leg_segs = [
        ('Hip_' + side, pos['Hip_' + side], pos['Knee_' + side]),
        ('Knee_' + side, pos['Knee_' + side], pos['Ankle_' + side]),
        ('Ankle_' + side, pos['Ankle_' + side], pos['Toes_' + side]),
        ('Toes_' + side, pos['Toes_' + side], pos['ToesEnd_' + side]),
    ]
    torso_segs = [
        ('Root_M', pos['Root_M'], pos['Spine1_M']),
        ('Spine1_M', pos['Spine1_M'], pos['Spine2_M']),
        ('Spine2_M', pos['Spine2_M'], pos['Spine3_M']),
        ('Spine3_M', pos['Spine3_M'], pos['Chest_M']),
        ('Chest_M', pos['Chest_M'], pos['Neck_M']),
        ('Neck_M', pos['Neck_M'], carrier['head_pos']['Head_M']),
    ]

    def chain_dist(segs):
        return min(_point_segment_distance(point, a, b)[0] for _, a, b in segs)

    da = chain_dist(arm_segs)
    dl = chain_dist(leg_segs)
    dt = chain_dist(torso_segs)
    if da < dl and da < dt * 0.9:
        w = _nearest_weights(point, arm_segs, 2)
        if abs(x) < shoulder_x + 0.10:
            f = _clamp((abs(x) - shoulder_x * 0.85) / (shoulder_x * 0.15 + 0.10), 0.0, 1.0)
            w = {k: v * f for k, v in w.items()}
            w['Chest_M'] = w.get('Chest_M', 0.0) + (1.0 - f)
        return w
    if dl < dt * 0.9:
        w = _nearest_weights(point, leg_segs, 2)
        if y > hip_y - 0.20:
            f = _clamp((y - (hip_y - 0.20)) / 0.20, 0.0, 1.0)
            w = {k: v * (1.0 - f * 0.6) for k, v in w.items()}
            w['Root_M'] = w.get('Root_M', 0.0) + f * 0.6
        return w
    return _nearest_weights(point, torso_segs, 2)
