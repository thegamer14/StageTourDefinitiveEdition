"""Convert Guitar Hero World Tour Definitive Edition character mods.

A GHWTDE character mod has a character.ini and a matching .skin.xen model
with a .tex.xen texture dictionary under its Content folder. The converter
retargets the weighted model to the Stage Tour MaleLarge carrier skeleton
(EldricVeyne) and writes Stage Tour character packs (manifest.json,
model.bin, textures/*.png) into Mods/Characters.

Modes:
    python convert_character.py --scan MODS_DIR [--library DIR] [--json]
    python convert_character.py --convert MODS_DIR [--library DIR] [--replace]

MODS_DIR is the GHWTDE DATA/MODS folder (or a folder inside it).
"""
import argparse
import configparser
import hashlib
import io
import json
import math
import os
import re
import shutil
import struct

from PIL import Image

import character_rig

try:
    import tool_paths
    DEFAULT_LIBRARY = os.path.join(tool_paths.root_dir(), 'Mods', 'Characters')
except Exception:
    DEFAULT_LIBRARY = os.path.abspath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', '..', 'Mods', 'Characters'))

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, 'converter_data')
CARRIER_PATH = os.path.join(DATA_DIR, 'character_carrier.json')
SKELETON_PATH = os.path.join(DATA_DIR, 'ghwt_rocker_skeleton.json')

BODY_MAP = {
    'Control_Root': 'Root_M',
    'Bone_Pelvis': 'Root_M',
    'Bone_Stomach_Lower': 'Spine1_M',
    'Bone_Stomach_Upper': 'Spine2_M',
    'Bone_Chest': 'Chest_M',
    'Bone_Neck': 'Neck_M',
    'Bone_Head': 'Neck_M',
    'Bone_Collar_L': 'Scapula_L',
    'Bone_Bicep_L': 'Shoulder_L',
    'Bone_Forearm_L': 'Elbow_L',
    'Bone_Palm_L': 'Wrist_L',
    'Bone_Collar_R': 'Scapula_R',
    'Bone_Bicep_R': 'Shoulder_R',
    'Bone_Forearm_R': 'Elbow_R',
    'Bone_Palm_R': 'Wrist_R',
    'Bone_Thigh_L': 'Hip_L',
    'Bone_Knee_L': 'Knee_L',
    'Bone_Ankle_L': 'Ankle_L',
    'Bone_Toe_L': 'Toes_L',
    'Bone_Thigh_R': 'Hip_R',
    'Bone_Knee_R': 'Knee_R',
    'Bone_Ankle_R': 'Ankle_R',
    'Bone_Toe_R': 'Toes_R',
    'Bone_Twist_Bicep_Top_L': 'Shoulder_L',
    'Bone_Twist_Bicep_Top_R': 'Shoulder_R',
    'Bone_Twist_Bicep_Mid_L': 'Shoulder_L',
    'Bone_Twist_Bicep_Mid_R': 'Shoulder_R',
    'Bone_Twist_Wrist_L': 'Elbow_L',
    'Bone_Twist_Wrist_R': 'Elbow_R',
    'Bone_Split_Ass_L': 'Root_M',
    'Bone_Split_Ass_R': 'Root_M',
    'Bone_Twist_Thigh_L': 'Hip_L',
    'Bone_Twist_Thigh_R': 'Hip_R',
    'Bone_IK_Foot_Slave_L': 'Ankle_L',
    'Bone_IK_Foot_Slave_R': 'Ankle_R',
}

FINGER_PREFIX = 'Bone_Hand_'

HEAD_NECK_AXIS_Z = -0.02
HEAD_SKIRT_Y = 1.60
HEAD_SKIRT_R = 0.078
HEAD_SKIRT_BONES = ('Bone_Chest', 'Bone_Collar_L', 'Bone_Collar_R',
                    'Bone_Twist_Bicep_Top_L', 'Bone_Twist_Bicep_Top_R')

HEAD_MAP = {
    'Bone_Chest': 'Chest_M',
    'Bone_Neck': 'Neck_M',
    'Bone_Head': 'Head_M',
    'Bone_Collar_L': 'Neck_M',
    'Bone_Collar_R': 'Neck_M',
    'Bone_Twist_Bicep_Top_L': 'Chest_M',
    'Bone_Twist_Bicep_Top_R': 'Chest_M',
    'Bone_Jaw': 'Head_M',
    'Bone_Eye_L': 'Head_M',
    'Bone_Eye_R': 'Head_M',
}

FACE_WORDS = ('Jaw', 'Eye', 'Eyelid', 'Mouth', 'Lip', 'Brow', 'Cheek', 'Nostrils', 'Tongue')

HEAD_FOLLOW_BODY = ('Bone_Chest', 'Bone_Neck', 'Bone_Collar_L', 'Bone_Collar_R',
                    'Bone_Twist_Bicep_Top_L', 'Bone_Twist_Bicep_Top_R')

HELPER_BONES = ('Bone_ACC_', 'bone_guitar', 'BONE_GUITAR', 'bone_ik', 'Bone_Mic', 'Bone_IK_', 'Control_Root')


class ConvertError(Exception):
    pass


def _load_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except Exception as exc:
        raise ConvertError('cannot read converter data %s: %s' % (os.path.basename(path), exc))


def _ghwt_finger_bone(name):
    """Bone_Hand_<Finger>_<Base|Mid|Top>_<L|R> -> carrier finger bone."""
    if not name.startswith(FINGER_PREFIX):
        return None
    parts = name[len(FINGER_PREFIX):].split('_')
    if len(parts) < 3:
        return None
    finger = 'Pinky' if parts[0] == 'Pinkey' else parts[0]
    if finger not in ('Thumb', 'Index', 'Middle', 'Ring', 'Pinky'):
        return None
    seg = {'Base': 1, 'Mid': 2, 'Top': 3}.get(parts[1])
    if seg is None:
        return None
    side = parts[2][-1:].upper()
    if side not in ('L', 'R'):
        return None
    return '%sFinger%d_%s' % (finger, seg, side)


def _map_bone(name, is_head):
    if not is_head and name.startswith(FINGER_PREFIX):
        return _ghwt_finger_bone(name) or ('Wrist_R' if name[-1] in 'Rr' else 'Wrist_L')
    if is_head:
        if name in HEAD_MAP:
            return HEAD_MAP[name]
        if name.startswith('Bone_ACC_Head'):
            return 'Head_M'
        if name.startswith('Bone_ACC_Torso') or name.startswith('Bone_ACC_Legs'):
            return 'Chest_M'
        if any(word in name for word in FACE_WORDS):
            return 'Head_M'
        return 'Head_M'
    if name in BODY_MAP:
        return BODY_MAP[name]
    if name.startswith('Bone_ACC_Head'):
        return 'Neck_M'
    if name.startswith('Bone_ACC_Torso'):
        return 'Chest_M'
    if name.startswith('Bone_ACC_Legs'):
        return 'Root_M'
    if any(word in name for word in FACE_WORDS):
        return 'Neck_M'
    return 'Root_M'


def _clean(value):
    return ' '.join((value or '').split()).strip()


def _slug(text, fallback='Character'):
    parts = []
    for raw in re.findall(r'[A-Za-z0-9]+', text or ''):
        parts.append(raw[:1].upper() + raw[1:])
    slug = ''.join(parts)
    if len(slug) > 54:
        slug = slug[:54]
    return slug or fallback


def _read_ini(path):
    try:
        raw = open(path, 'rb').read()
    except OSError as exc:
        raise ConvertError('cannot read character.ini: %s' % exc)
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str
    try:
        parser.read_string(raw.decode('utf-8-sig', errors='replace'))
    except Exception as exc:
        raise ConvertError('bad character.ini: %s' % exc)
    return parser


def _find_ci(base, relative):
    cur = base
    for part in [p for p in relative.replace('\\', '/').split('/') if p]:
        if not os.path.isdir(cur):
            return None
        match = None
        try:
            for entry in os.listdir(cur):
                if entry.lower() == part.lower():
                    match = entry
                    break
        except OSError:
            return None
        if match is None:
            return None
        cur = os.path.join(cur, match)
    return cur


def _resolve_skin(mod_dir, mesh_value):
    mesh = _clean(mesh_value).strip('"')
    text = mesh.replace('\\', '/')
    base = os.path.basename(text)
    low = base.lower()
    if low.endswith('.skin.xen'):
        target = base
        rel_name = text
    elif low.endswith('.skin'):
        target = base + '.xen'
        rel_name = text + '.xen'
    else:
        target = base + '.skin.xen'
        rel_name = text + '.skin.xen'
    for sub in ('Content', ''):
        candidate = _find_ci(mod_dir, (sub + '/' if sub else '') + rel_name)
        if candidate and os.path.isfile(candidate):
            return candidate
    skins = []
    for root, _dirs, files in os.walk(mod_dir):
        for name in files:
            if name.lower().endswith('.skin.xen'):
                skins.append(os.path.join(root, name))
    skins.sort(key=lambda p: (len(p), p.lower()))
    exact = [p for p in skins if os.path.basename(p).lower() == target.lower()]
    if exact:
        return exact[0]
    if len(skins) == 1:
        return skins[0]
    raise ConvertError('mesh file not found: ' + (mesh or '(empty Mesh)'))


def _resolve_tex(skin_path):
    stem = skin_path[:-len('.skin.xen')] if skin_path.lower().endswith('.skin.xen') else os.path.splitext(skin_path)[0]
    direct = stem + '.tex.xen'
    if os.path.isfile(direct):
        return direct
    directory = os.path.dirname(skin_path)
    want = os.path.basename(stem).lower() + '.tex.xen'
    try:
        for name in os.listdir(directory):
            if name.lower() == want:
                return os.path.join(directory, name)
    except OSError:
        pass
    raise ConvertError('texture file not found for ' + os.path.basename(skin_path))


def _resolve_skeleton(mod_dir):
    for root, _dirs, files in os.walk(mod_dir):
        for name in files:
            if name.lower().endswith('.ske.xen'):
                return os.path.join(root, name)
    return None


def _load_mod(ini_path, root):
    mod_dir = os.path.dirname(ini_path)
    rel = os.path.relpath(mod_dir, root)
    parser = _read_ini(ini_path)
    if not parser.has_section('CharacterInfo'):
        raise ConvertError('no [CharacterInfo] section')
    info = parser['CharacterInfo']
    meta = parser['ModInfo'] if parser.has_section('ModInfo') else {}
    mesh_value = _clean(info.get('Mesh', ''))
    if not mesh_value:
        raise ConvertError('no Mesh value in character.ini')
    skin = _resolve_skin(mod_dir, mesh_value)
    tex = _resolve_tex(skin)
    name = _clean(info.get('Name', '')) or _clean(meta.get('Name', '')) or os.path.basename(mod_dir)
    description = _clean(info.get('Description', '')) or _clean(meta.get('Description', ''))
    return {
        'rel': rel.replace('\\', '/'),
        'folder': mod_dir,
        'ini': ini_path,
        'name': name,
        'author': _clean(meta.get('Author', '')),
        'description': description,
        'gender': _clean(info.get('Gender', '')),
        'mesh': skin,
        'tex': tex,
        'skeleton': _resolve_skeleton(mod_dir),
    }


def _source_hash(skin_path, tex_path):
    h = hashlib.md5()
    for path in (skin_path, tex_path):
        try:
            with open(path, 'rb') as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                    h.update(chunk)
                h.update(b'\x00')
        except OSError:
            return ''
    return h.hexdigest()


def _find_character_inis(root):
    out = []
    for current, dirs, files in os.walk(root):
        dirs.sort(key=str.lower)
        for name in sorted(files, key=str.lower):
            if name.lower() == 'character.ini':
                out.append(os.path.join(current, name))
    return out


def _plan_folder(mod, used_folders):
    slug = _slug(mod['name'], 'Character')
    for n in range(1, 1000):
        tail = slug if n == 1 else '%s_%d' % (slug, n)
        folder = 'GHWTDE_' + tail
        if folder.lower() not in used_folders:
            used_folders.add(folder.lower())
            return folder, tail
    raise ConvertError('could not make a unique pack name for ' + mod['name'])



def _read_uvs(skin, mesh):
    """Read the first UV set for every vertex from the UV block."""
    data = skin['data']
    scene = skin['scene']
    flags = mesh['flags']
    vc = mesh['vertex_count']
    has_weights = bool(flags & (1 << 7)) and mesh['starter'] >= 0
    has_short = bool(flags & (1 << 15))
    has_color = bool(flags & (1 << 4))
    has_pivot = bool(flags & (1 << 12))
    has_pre = bool(flags & (1 << 8))
    has_post = bool(flags & (1 << 14))
    has_lm_a = bool(flags & ((1 << 27) | (1 << 26)))
    has_lm_b = bool(flags & ((1 << 25) | (1 << 24)))
    compressed_uv = any(flags & bit for bit in (1 << 16, 1 << 18, 1 << 20, 1 << 22))
    uv_sets = sum(1 for bit in (17, 19, 21, 23, 16, 18, 20, 22) if flags & (1 << bit))
    tan_count = 2 if (flags & (1 << 11)) else 1 if (flags & (1 << 10)) else 0
    stride = mesh['stride']
    if stride <= 0 or vc * stride > len(data):
        raise ConvertError('bad GHWTDE mesh UV data')
    base = scene + mesh['off_uv'] + 32
    out = []
    for index in range(vc):
        o = base + index * stride
        if not has_weights:
            if has_short:
                o += 8
            else:
                o += 12
            if has_pivot:
                o += 12
            o += 4 if compressed_uv else 12
            o += tan_count * (4 if compressed_uv else 12)
            if has_pre:
                o += 4
        if has_color:
            o += 4
        if has_post:
            o += 4
        if uv_sets:
            if compressed_uv:
                u = struct.unpack_from('>e', data, o)[0]
                v = struct.unpack_from('>e', data, o + 2)[0]
            else:
                u, v = struct.unpack_from('>2f', data, o)
            out.append((u, 1.0 - v))
        else:
            out.append((0.0, 0.0))
    return out


def _read_weighted_mesh(skin, mesh):
    """Return (verts, faces, used_bones) for a weighted GHWTDE mesh.

    Each vert is a dict with pos, normal, bitangent, tangent, uv, bones
    (list of (ghwt_bone_index, weight)).
    """
    data = skin['data']
    scene = skin['scene']
    flags = mesh['flags']
    vc = mesh['vertex_count']
    has_weights = bool(flags & (1 << 7)) and mesh['starter'] >= 0
    if not has_weights:
        raise ConvertError('character mesh is not skinned')
    uvs = _read_uvs(skin, mesh)
    o = scene + mesh['starter']
    if o + 32 > len(data):
        raise ConvertError('mesh vertex block is out of range')
    nums = struct.unpack_from('>3I', data, o + 20)
    piece_count = sum(nums)
    if piece_count > 100000:
        raise ConvertError('bad GHWTDE mesh piece count')
    o += 32
    verts = []
    used = set()
    for _ in range(piece_count):
        if o + 16 > len(data):
            raise ConvertError('mesh piece header is out of range')
        count = struct.unpack_from('>I', data, o)[0]
        bones = list(data[o + 4:o + 8])
        o += 16
        if count > 2000000:
            raise ConvertError('bad GHWTDE mesh piece vertex count')
        for _ in range(count):
            if o + 56 > len(data):
                raise ConvertError('mesh weighted vertex is out of range')
            vals = struct.unpack_from('>14f', data, o)
            o += 56
            px, nx, nbx, tx = vals[0], vals[1], vals[2], vals[3]
            py, ny, nby, ty = vals[4], vals[5], vals[6], vals[7]
            pz, nz, nbz, tz = vals[8], vals[9], vals[10], vals[11]
            w0, w1 = vals[12], vals[13]
            w2 = 1.0 - w0 - w1
            weights = (w0, w1, w2)
            vbones = []
            for bi, w in zip(bones, weights):
                if w > 1e-6:
                    vbones.append((bi, w))
                    used.add(bi)
            if not vbones:
                vbones = [(0, 1.0)]
                used.add(0)
            idx = len(verts)
            uv = uvs[idx] if idx < len(uvs) else (0.0, 0.0)
            verts.append({
                'pos': (px, py, pz),
                'normal': (nx, ny, nz),
                'bitangent': (-nbx, -nby, -nbz),
                'tangent': (tx, ty, tz),
                'uv': uv,
                'bones': vbones,
            })
    if len(verts) != vc:
        verts = verts[:vc]
    faces = []
    if mesh['off_faces'] > 0 and mesh['face_count'] > 0:
        o = scene + mesh['off_faces'] + 32
        if o + mesh['face_count'] * 2 > len(data):
            raise ConvertError('mesh faces are out of range')
        raw = struct.unpack_from('>%dH' % mesh['face_count'], data, o)
        if mesh['face_type'] == 6:
            strip = []
            strips = []
            for value in raw:
                if value == 0x7FFF:
                    if strip:
                        strips.append(strip)
                    strip = []
                else:
                    strip.append(value)
            if strip:
                strips.append(strip)
            for st in strips:
                for i in range(2, len(st)):
                    if i % 2 == 0:
                        faces.append((st[i - 2], st[i - 1], st[i]))
                    else:
                        faces.append((st[i - 2], st[i], st[i - 1]))
        elif mesh['face_type'] == 4:
            for i in range(0, len(raw) - 2, 3):
                faces.append((raw[i], raw[i + 1], raw[i + 2]))
        elif mesh['face_type'] == 13:
            for i in range(0, len(raw) - 3, 4):
                a, b, c, d = raw[i:i + 4]
                faces.append((a, b, c))
                faces.append((a, c, d))
        else:
            raise ConvertError('unsupported GHWTDE face type %d' % mesh['face_type'])
    count = len(verts)
    faces = [(a, b, c) for a, b, c in faces
             if a != b and b != c and a != c and a < count and b < count and c < count]
    return verts, faces, used


def _is_head_mesh(verts, used_bones, bone_names):
    """Classify a mesh as head when it is mostly weighted to face bones."""
    face_bones = set()
    for index, name in enumerate(bone_names):
        if index >= 63 and index <= 92:
            face_bones.add(index)
    if not used_bones:
        return False
    face_weight = 0.0
    total_weight = 0.0
    for v in verts:
        for bi, w in v['bones']:
            total_weight += w
            if bi in face_bones:
                face_weight += w
    return total_weight > 0 and (face_weight / total_weight) > 0.20


def _normalize(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length < 1e-8:
        return (0.0, 1.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


LEG_GHWT = {
    'Hip': ('Bone_Thigh', 'Bone_Twist_Thigh'),
    'Knee': ('Bone_Knee',),
    'Ankle': ('Bone_Ankle', 'Bone_IK_Foot_Slave'),
    'Toes': ('Bone_Toe',),
}


def _refine_leg_shifts(shifts, body_verts, bone_names, gh_positions, positions, carriers):
    """Aim the leg joint offsets at the leg mesh, not at the GHWT leg bones.

    The GHWT leg bones sit at the inner edge of the leg mesh, so a
    bone-to-bone offset spreads the legs apart and bows them. For each leg
    joint, the centre of the leg mesh slice at the joint height is the source
    joint: X for every joint and Z for the hip and knee come from the mesh;
    the joint height and the foot depth stay from the GHWT skeleton.
    """
    index = {}
    for i, name in enumerate(bone_names):
        index[name] = i
    group = {}
    for joint, prefixes in LEG_GHWT.items():
        for suffix in ('_L', '_R'):
            for prefix in prefixes:
                bi = index.get(prefix + suffix)
                if bi is not None:
                    group[bi] = joint + suffix
    leg_verts = {}
    for mesh_i, verts in enumerate(body_verts):
        for v in verts:
            if not v['bones']:
                continue
            bi = max(v['bones'], key=lambda bw: bw[1])[0]
            key = group.get(bi)
            if key is not None:
                leg_verts.setdefault(key, {}).setdefault(mesh_i, []).append(v)

    def mesh_centre(joint, side, gy, use_z):
        by_mesh = leg_verts.get(joint + '_' + side)
        if not by_mesh:
            return None
        best = None
        for verts in by_mesh.values():
            slice_ = [v for v in verts if abs(v['pos'][1] - gy) <= 0.05]
            if len(slice_) >= 6 and (best is None or len(slice_) > len(best)):
                best = slice_
        if best is None:
            verts = max(by_mesh.values(), key=len)
            best = sorted(verts, key=lambda v: abs(v['pos'][1] - gy))[:24]
        xs = [-v['pos'][0] for v in best]
        cx = (min(xs) + max(xs)) * 0.5
        cz = None
        if use_z:
            zs = [v['pos'][2] for v in best]
            cz = (min(zs) + max(zs)) * 0.5
        return cx, cz

    for side in ('L', 'R'):
        for joint in LEG_GHWT:
            st_name = joint + '_' + side
            if st_name not in shifts or st_name not in carriers:
                continue
            rep = None
            for prefix in LEG_GHWT[joint]:
                bi = index.get(prefix + '_' + side)
                if bi is not None and bi < len(gh_positions):
                    rep = bi
                    break
            if rep is None:
                continue
            gy = gh_positions[rep][1]
            sp = positions[carriers.index(st_name)]
            centre = mesh_centre(joint, side, gy, joint in ('Hip', 'Knee'))
            if centre is None:
                continue
            cx, cz = centre
            sz = sp[2] - cz if cz is not None else sp[2] - gh_positions[rep][2]
            shifts[st_name] = (sp[0] - cx, shifts[st_name][1], sz)


UPPER_TORSO_BONES = ('Spine1_M', 'Spine2_M', 'Spine3_M', 'Chest_M', 'Neck_M')
ARM_BONES = ('Shoulder', 'Elbow', 'Wrist', 'Thumb', 'Index', 'Middle', 'Ring', 'Pinky')
LOWER_LEG_BONES = ('Knee', 'Ankle', 'Toes')
SHIRT_STRETCH_MIN = 1.03


def _fit_shirt_length(parts, source_y, gh_pelvis, gh_neck, shoulder_y):
    """Keep the shirt length at the source proportion of the body height.

    The shirt parts are scaled along Y below the shoulder line so the shirt
    keeps its source length relative to the body height: the collar stays at
    the neck, the hem moves up to the target height. Sleeve vertices (arm
    weights) and lower-leg vertices stay on the carrier limbs. The hem is
    kept below the top of the leg parts so no gap opens between the shirt and
    the pants. Returns the number of changed parts.
    """
    if not parts:
        return 0
    ys = [v['pos'][1] for p in parts for v in p['verts']]
    height_dst = max(ys) - min(ys)
    src_ys = [y for lo, hi in source_y.values() for y in (lo, hi)]
    height_src = max(src_ys) - min(src_ys)
    if height_src <= 1e-6 or height_dst <= 1e-6:
        return 0
    garment = []
    for part in parts:
        if part['slot'] != 0:
            continue
        total = 0.0
        upper = 0.0
        for v in part['verts']:
            for bone, weight in v['weights'].items():
                total += weight
                if bone in UPPER_TORSO_BONES:
                    upper += weight
        if total <= 0.0 or upper / total < 0.2:
            continue
        bounds = source_y.get(part['name'])
        if bounds is None:
            continue
        if bounds[0] < gh_pelvis and bounds[1] > gh_neck:
            garment.append(part)
    if not garment:
        return 0
    src_lo = min(source_y[p['name']][0] for p in garment)
    src_hi = max(source_y[p['name']][1] for p in garment)
    dst_ys = [v['pos'][1] for p in garment for v in p['verts']]
    dst_lo = min(dst_ys)
    dst_hi = max(dst_ys)
    length_dst = dst_hi - dst_lo
    target = (src_hi - src_lo) * height_dst / height_src
    if length_dst <= target * SHIRT_STRETCH_MIN:
        return 0
    garment_ids = {id(p) for p in garment}
    leg_top = None
    for part in parts:
        if part['slot'] != 0 or id(part) in garment_ids:
            continue
        total = 0.0
        leg = 0.0
        for v in part['verts']:
            for bone, weight in v['weights'].items():
                total += weight
                if bone.startswith(LOWER_LEG_BONES):
                    leg += weight
        if total > 0.0 and leg / total > 0.3:
            top = max(v['pos'][1] for v in part['verts'])
            if leg_top is None or top > leg_top:
                leg_top = top
    hem = dst_hi - target
    if leg_top is not None and hem > leg_top - 0.01:
        hem = leg_top - 0.01
    if hem >= shoulder_y - 0.02 or hem <= dst_lo + 1e-4:
        return 0
    scale = (shoulder_y - hem) / (shoulder_y - dst_lo)
    for part in garment:
        for v in part['verts']:
            w = v['weights']
            total = sum(w.values())
            if total <= 0.0:
                continue
            arm = sum(val for bone, val in w.items() if bone.startswith(ARM_BONES))
            low = sum(val for bone, val in w.items() if bone.startswith(LOWER_LEG_BONES))
            f = 1.0 - (arm + low) / total
            if f <= 1e-4:
                continue
            y = v['pos'][1]
            if y >= shoulder_y:
                continue
            v['pos'][1] = shoulder_y + (y - shoulder_y) * (1.0 + (scale - 1.0) * f)
        character_rig.recompute_normals(part)
    return len(garment)


def _build_parts(skin, textures, carrier, skeleton, rig=None):
    tex_map = {}
    for record in textures:
        if record['checksum'] not in tex_map:
            tex_map[record['checksum']] = record
    bone_names = skeleton['Bones']
    gh_positions = skeleton['BindPositions']
    body_positions = carrier['BodyBindPositions']
    head_positions = carrier['HeadBindPositions']
    body_bone_set = set(carrier['BodyBones'])
    head_bone_set = set(carrier['HeadBones'])
    material_by_checksum = {m['checksum']: m for m in skin['materials']}

    def bone_shifts(is_head):
        """Offset per carrier bone: carrier bind position minus the GHWT bind
        position of that carrier bone's main GHWT bone. Many GHWT bones (face,
        twist, split bones) map to one carrier bone; every one of them must use
        the same offset or the mesh tears apart around the joints."""
        valid = head_bone_set if is_head else body_bone_set
        positions = head_positions if is_head else body_positions
        carriers = carrier['HeadBones'] if is_head else carrier['BodyBones']
        direct = HEAD_MAP if is_head else BODY_MAP
        reps = {}
        for index, name in enumerate(bone_names):
            if index >= len(gh_positions) or name.startswith(HELPER_BONES):
                continue
            st_name = direct.get(name)
            if st_name in valid and st_name not in reps:
                reps[st_name] = index
        shifts = {}
        for st_name, index in reps.items():
            gp = gh_positions[index]
            sp = positions[carriers.index(st_name)]
            shifts[st_name] = (sp[0] + gp[0], sp[1] - gp[1], sp[2] - gp[2])
        return shifts

    mesh_cache = []
    for mesh_index, mesh in enumerate(skin['meshes']):
        material = material_by_checksum.get(mesh['material'])
        if material is None:
            continue
        verts, faces, used = _read_weighted_mesh(skin, mesh)
        if not verts or not faces:
            continue
        mesh_cache.append((mesh_index, material, verts, faces,
                           _is_head_mesh(verts, used, bone_names)))

    body_shifts = bone_shifts(False)
    _refine_leg_shifts(body_shifts, [m[2] for m in mesh_cache if not m[4]],
                       bone_names, gh_positions, body_positions, carrier['BodyBones'])
    head_shifts = bone_shifts(True)

    def bone_offsets(is_head):
        """Bind offset for every GHWT bone index, in the slot's carrier space."""
        shifts = head_shifts if is_head else body_shifts
        valid = head_bone_set if is_head else body_bone_set
        offsets = []
        for name in bone_names:
            st_name = _map_bone(name, is_head)
            if st_name not in valid:
                st_name = 'Head_M' if is_head else 'Root_M'
            if st_name not in valid:
                st_name = 'Chest_M' if is_head else 'Root_M'
            offset = shifts.get(st_name)
            if not is_head and name.startswith(FINGER_PREFIX):
                offset = shifts.get('Wrist_R' if name[-1] in 'Rr' else 'Wrist_L', offset)
            if is_head and name in HEAD_FOLLOW_BODY:
                offset = body_shifts.get(BODY_MAP[name], offset)
            offsets.append(offset)
        return offsets

    offsets_by_slot = {False: bone_offsets(False), True: bone_offsets(True)}
    parts = []
    images = {}
    alpha_cache = {}

    for mesh_index, material, verts, faces, is_head in mesh_cache:
        slot = 1 if is_head else 0
        valid_bones = head_bone_set if is_head else body_bone_set
        offsets = offsets_by_slot[is_head]
        rig_verts = []
        for v in verts:
            px, py, pz = v['pos']
            base = (-px, py, pz)
            shift = [0.0, 0.0, 0.0]
            mapped = {}
            for bi, w in v['bones']:
                if bi < 0 or bi >= len(bone_names):
                    continue
                gh_name = bone_names[bi]
                st_name = _map_bone(gh_name, is_head)
                if st_name not in valid_bones:
                    st_name = 'Head_M' if is_head else 'Root_M'
                if st_name not in valid_bones:
                    st_name = 'Chest_M' if is_head else 'Root_M'
                mapped[st_name] = mapped.get(st_name, 0.0) + w
                offset = offsets[bi]
                if offset is not None:
                    shift[0] += w * offset[0]
                    shift[1] += w * offset[1]
                    shift[2] += w * offset[2]
            pos = [base[0] + shift[0], base[1] + shift[1], base[2] + shift[2]]
            nx, ny, nz = -v['normal'][0], v['normal'][1], v['normal'][2]
            nx, ny, nz = _normalize((nx, ny, nz))
            tx, ty, tz = -v['tangent'][0], v['tangent'][1], v['tangent'][2]
            tx, ty, tz = _normalize((tx, ty, tz))
            bx, by, bz = -v['bitangent'][0], v['bitangent'][1], v['bitangent'][2]
            cross = _cross((nx, ny, nz), (tx, ty, tz))
            tw = -1.0 if _dot(cross, (bx, by, bz)) < 0.0 else 1.0
            total = sum(mapped.values())
            if total <= 1e-8:
                mapped = {'Head_M' if is_head else 'Root_M': 1.0}
                total = 1.0
            weights = {name: w / total for name, w in mapped.items() if w / total > 1e-5}
            rig_verts.append({'pos': pos, 'normal': (nx, ny, nz), 'tangent': (tx, ty, tz, tw),
                              'uv': v['uv'], 'weights': weights, 'src_pos': base})
        dom_bone = []
        for v in verts:
            bi = max(v['bones'], key=lambda bw: bw[1])[0]
            dom_bone.append(bone_names[bi] if 0 <= bi < len(bone_names) else '')
        out_faces = []
        for a, b, c in faces:
            if is_head and all(
                    dom_bone[i] in HEAD_SKIRT_BONES and
                    verts[i]['pos'][1] < HEAD_SKIRT_Y and
                    math.hypot(verts[i]['pos'][0], verts[i]['pos'][2] - HEAD_NECK_AXIS_Z) > HEAD_SKIRT_R
                    for i in (a, b, c)):
                continue
            out_faces.append((a, c, b))
        rec = _choose_texture(material, tex_map)
        if rec is not None:
            if rec['index'] not in images:
                try:
                    decoded = Image.open(io.BytesIO(rec['blob']))
                    decoded.load()
                    decoded = decoded.convert('RGBA')
                except Exception as exc:
                    raise ConvertError('cannot decode texture record %d: %s' % (rec['index'], exc))
                images[rec['index']] = decoded
                alpha_cache[rec['index']] = _alpha_fraction(decoded)
        alpha = alpha_cache.get(rec['index'], 0.0) if rec is not None else 0.0
        blend = bool(material['blend_mode']) or (not (material['flags'] & 0x40) and alpha >= 0.10)
        parts.append({
            'name': ('Head' if is_head else 'Body') + '_%d' % mesh_index,
            'slot': slot,
            'texture': rec,
            'blend': blend,
            'verts': rig_verts,
            'faces': out_faces,
        })
    if not parts:
        raise ConvertError('GHWTDE character has no drawable parts')
    source_y = {}
    for mesh_index, material, verts, faces, is_head in mesh_cache:
        ys = [v['pos'][1] for v in verts]
        source_y[('Head' if is_head else 'Body') + '_%d' % mesh_index] = (min(ys), max(ys))
    def gh_y(name, default):
        if name in bone_names:
            index = bone_names.index(name)
            if index < len(gh_positions):
                return gh_positions[index][1]
        return default
    gh_pelvis = gh_y('Bone_Pelvis', 1.106)
    gh_neck = gh_y('Bone_Neck', 1.517)
    shoulder_y = body_positions[carrier['BodyBones'].index('Shoulder_L')][1]
    if rig is None:
        rig = character_rig.load_carrier(CARRIER_PATH)
    character_rig.apply_autofixes(parts, rig, fit_hand_geometry=True)
    _fit_shirt_length(parts, source_y, gh_pelvis, gh_neck, shoulder_y)
    bone_table = []
    bone_index = {}

    def bone_slot(name):
        if name not in bone_index:
            bone_index[name] = len(bone_table)
            bone_table.append(name)
        return bone_index[name]

    for part in parts:
        out_verts = []
        for v in part['verts']:
            items = sorted(v['weights'].items(), key=lambda kv: kv[1], reverse=True)[:4]
            total = sum(w for _, w in items)
            if total <= 1e-8:
                items = [('Head_M' if part['slot'] == 1 else 'Root_M', 1.0)]
                total = 1.0
            indices = [bone_slot(name) for name, _ in items]
            weights = [w / total for _, w in items]
            while len(indices) < 4:
                indices.append(0)
                weights.append(0.0)
            out_verts.append((tuple(v['pos']), v['normal'], v['tangent'], v['uv'], indices, weights))
        part['verts'] = out_verts
    return parts, images, bone_table


def _alpha_fraction(image):
    if image is None:
        return 0.0
    alpha = image.getchannel('A')
    hist = alpha.histogram()
    total = sum(hist)
    if not total:
        return 0.0
    return sum(hist[:255]) / float(total)


def _choose_texture(material, tex_map):
    samples = material['samples']
    order = []
    if len(samples) > 1:
        order.append(samples[1])
    order.extend(s for i, s in enumerate(samples) if i != 1)
    seen = set()
    fallback = None
    for checksum in order:
        if checksum in seen:
            continue
        seen.add(checksum)
        record = tex_map.get(checksum)
        if record is None:
            continue
        if record['blob']:
            return record
        if fallback is None:
            fallback = record
    return fallback if fallback and fallback['blob'] else None


def _model_bytes(parts, texture_names, bone_table):
    out = bytearray()
    out += b'SGTC' + struct.pack('<I', 1)
    out += struct.pack('<I', len(texture_names))
    for filename in texture_names:
        raw = filename.encode('utf-8')
        out += struct.pack('<I', len(raw)) + raw
    out += struct.pack('<I', len(bone_table))
    for name in bone_table:
        raw = name.encode('utf-8')
        out += struct.pack('<I', len(raw)) + raw
    out += struct.pack('<I', len(parts))
    for part in parts:
        name = part['name'].encode('ascii')
        out += struct.pack('<I', len(name)) + name
        out += struct.pack('<I', part['slot'])
        out += struct.pack('<i', part['texture_index'])
        out += struct.pack('<I', 1 if part['blend'] else 0)
        out += struct.pack('<II', len(part['verts']), len(part['faces']) * 3)
        for pos, normal, tangent, uv, indices, weights in part['verts']:
            out += struct.pack('<3f', *pos)
            out += struct.pack('<3f', *normal)
            out += struct.pack('<4f', *tangent)
            out += struct.pack('<2f', *uv)
            out += struct.pack('<4i', *indices)
            out += struct.pack('<4f', *weights)
        for a, b, c in part['faces']:
            out += struct.pack('<3I', a, b, c)
    return bytes(out)


def _write_pack(out_dir, mod, skin, textures, carrier, skeleton, rig=None):
    parts, images, bone_table = _build_parts(skin, textures, carrier, skeleton, rig)
    texture_names = []
    texture_index = {}
    texture_files = []
    for part in parts:
        rec = part['texture']
        if rec is None:
            part['texture_index'] = -1
            continue
        key = rec['index']
        if key not in texture_index:
            filename = 't%d.png' % key
            texture_index[key] = len(texture_names)
            texture_names.append(filename)
            texture_files.append((filename, images[key]))
        part['texture_index'] = texture_index[key]
    model = _model_bytes(parts, texture_names, bone_table)
    textures_dir = os.path.join(out_dir, 'textures')
    os.makedirs(textures_dir, exist_ok=True)
    for filename, image in texture_files:
        image.save(os.path.join(textures_dir, filename), optimize=True)
    with open(os.path.join(out_dir, 'model.bin'), 'wb') as handle:
        handle.write(model)
    return len(parts), len(texture_files), len(bone_table)


def _source_key(mod):
    rel = (mod.get('rel') or '').replace('\\', '/').strip('/')
    if not rel or rel == '.':
        rel = os.path.basename((mod.get('folder') or '').rstrip('\\/'))
    return 'GHWTDE:' + rel


def _manifest(mod, folder, tail):
    asset = folder
    name = 'GHWTDE_%s.Default' % tail
    return {
        'Name': mod['name'],
        'Version': '1.0.0',
        'Description': mod['description'] or ('From GHWTDE mod: ' + mod['rel']),
        'Kind': 'Character',
        'CharacterId': 'Character.' + name,
        'CharacterName': name,
        'DisplayName': mod['name'],
        'AssetName': asset,
        'VariantGroup': 'GHWTDE_' + tail,
        'CarrierId': 'Character.EldricVeyne.Default',
        'CarrierName': 'EldricVeyne',
        'Source': _source_key(mod),
        'SourceHash': mod.get('source_hash', ''),
    }


def _load_library_index(library_dir):
    """Map existing character packs by Source and SourceHash so a scan finds
    the pack that already owns a GHWTDE mod even when its folder name differs."""
    used = set()
    by_source = {}
    by_hash = {}
    if os.path.isdir(library_dir):
        for name in sorted(os.listdir(library_dir)):
            path = os.path.join(library_dir, name)
            if not os.path.isdir(path):
                continue
            used.add(name.lower())
            try:
                with open(os.path.join(path, 'manifest.json'), 'r', encoding='utf-8') as handle:
                    manifest = json.load(handle)
            except Exception:
                continue
            if not isinstance(manifest, dict):
                continue
            kind = manifest.get('Kind')
            if kind and kind.lower() != 'character':
                continue
            info = (name, manifest.get('CharacterId') or '')
            source = (manifest.get('Source') or '').lower()
            source_hash = manifest.get('SourceHash') or ''
            if source and source not in ('ghwtde:', 'ghwtde:.'):
                by_source.setdefault(source, info)
            if source_hash:
                by_hash.setdefault(source_hash, info)
    return used, by_source, by_hash


def scan_mods(root, library_dir):
    root = os.path.abspath(root)
    library_dir = os.path.abspath(library_dir)
    if not os.path.isdir(root):
        return {'ok': False, 'error': 'Mod folder not found: ' + root, 'folder': root,
                'count': 0, 'counts': {}, 'mods': []}
    used_folders, by_source, by_hash = _load_library_index(library_dir)
    entries = []
    counts = {'ready': 0, 'installed': 0, 'unsupported': 0}
    for ini_path in _find_character_inis(root):
        rel_dir = os.path.relpath(os.path.dirname(ini_path), root).replace('\\', '/')
        entry = {
            'rel': rel_dir, 'folder': os.path.dirname(ini_path), 'ini': ini_path,
            'name': '', 'displayName': '', 'status': 'unsupported', 'reason': '',
            'packFolder': '', 'packId': '',
        }
        try:
            mod = _load_mod(ini_path, root)
            entry.update({
                'rel': mod['rel'], 'folder': mod['folder'], 'name': mod['name'],
                'displayName': mod['name'], 'mesh': mod['mesh'], 'texture': mod['tex'],
            })
            import convert_instrument as ci
            ci.parse_skin(mod['mesh'])
            ci.parse_tex(mod['tex'])
            mod['source_hash'] = _source_hash(mod['mesh'], mod['tex'])
            existing = None
            if mod['rel'] not in ('', '.'):
                existing = by_source.get(('GHWTDE:' + mod['rel']).lower())
            if existing is None and mod['source_hash']:
                existing = by_hash.get(mod['source_hash'])
            if existing is not None and os.path.isdir(os.path.join(library_dir, existing[0])):
                entry['packFolder'] = existing[0]
                entry['packId'] = existing[1] or ('Character.' + existing[0] + '.Default')
                entry['status'] = 'installed'
            else:
                folder, tail = _plan_folder(mod, used_folders)
                entry['packFolder'] = folder
                entry['packId'] = 'Character.GHWTDE_%s.Default' % tail
                entry['status'] = 'ready'
        except Exception as exc:
            entry['status'] = 'unsupported'
            entry['reason'] = str(exc)
        counts[entry['status']] = counts.get(entry['status'], 0) + 1
        entries.append(entry)
    entries.sort(key=lambda e: (e['displayName'] or e['rel']).lower())
    for entry in entries:
        entry.pop('ini', None)
    return {'ok': True, 'folder': root, 'library': library_dir,
            'count': len(entries), 'counts': counts, 'mods': entries}


def _write_manifest(out_dir, mod, folder):
    manifest = _manifest(mod, folder, folder[len('GHWTDE_'):])
    with open(os.path.join(out_dir, 'manifest.json'), 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write('\n')


def _convert_entry(mod, entry, library_dir, replace):
    import convert_instrument as ci
    skin = ci.parse_skin(mod['mesh'])
    textures = ci.parse_tex(mod['tex'])
    rig = character_rig.load_carrier(CARRIER_PATH)
    carrier = rig['raw']
    skeleton = _load_json(SKELETON_PATH)
    folder = entry['packFolder']
    target = os.path.join(library_dir, folder)
    tmp = os.path.join(library_dir, '.tmp_%s_%d' % (folder, os.getpid()))
    backup = os.path.join(library_dir, '.tmp_backup_%s_%d' % (folder, os.getpid()))
    exists = os.path.exists(target)
    if exists and not replace:
        raise ConvertError('pack folder already exists: ' + folder)
    try:
        for path in (tmp, backup):
            if os.path.exists(path):
                shutil.rmtree(path)
        os.makedirs(tmp, exist_ok=True)
        parts, texs, bones = _write_pack(tmp, mod, skin, textures, carrier, skeleton, rig)
        _write_manifest(tmp, mod, folder)
        moved = False
        try:
            if exists:
                os.replace(target, backup)
                moved = True
            os.replace(tmp, target)
        except Exception:
            if moved and os.path.isdir(backup) and not os.path.exists(target):
                os.replace(backup, target)
            raise
        if moved:
            shutil.rmtree(backup, ignore_errors=True)
        return ('updated' if exists else 'converted'), parts, texs, bones
    finally:
        if os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
        if os.path.isdir(backup) and os.path.isdir(target):
            shutil.rmtree(backup, ignore_errors=True)


def cmd_scan(args):
    result = scan_mods(args.scan, args.library or DEFAULT_LIBRARY)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get('ok') else 1
    if not result.get('ok'):
        print('error:', result.get('error', 'scan failed'))
        return 1
    counts = result.get('counts', {})
    print('GHWTDE mod folder:', result['folder'])
    print('%d character mod(s): %d ready, %d installed, %d unsupported.' % (
        result['count'], counts.get('ready', 0), counts.get('installed', 0),
        counts.get('unsupported', 0)))
    for mod in result['mods']:
        extra = ''
        if mod['status'] == 'installed':
            extra = ' -> ' + (mod.get('packFolder') or '')
        elif mod.get('reason'):
            extra = ': ' + mod['reason']
        print('%-11s %s%s' % (mod['status'], mod.get('displayName') or mod['rel'], extra))
    return 0


def cmd_convert(args):
    library_dir = os.path.abspath(args.library or DEFAULT_LIBRARY)
    result = scan_mods(args.convert, library_dir)
    if not result.get('ok'):
        print('error:', result.get('error', 'scan failed'))
        return 1
    os.makedirs(library_dir, exist_ok=True)
    print('GHWTDE mod folder:', result['folder'])
    print('character library:', library_dir)
    created = updated = skipped = failed = 0
    for entry in result['mods']:
        label = entry.get('displayName') or entry.get('name') or entry['rel']
        status = entry['status']
        if status == 'unsupported':
            skipped += 1
            print('skipped %s: %s' % (label, entry.get('reason') or 'unsupported'))
            continue
        if status == 'installed' and not args.replace:
            skipped += 1
            print('skipped %s: already installed (%s)' % (label, entry.get('packFolder')))
            continue
        try:
            root = os.path.abspath(args.convert)
            mod = _load_mod(os.path.join(entry['folder'], 'character.ini'), root)
            mod['source_hash'] = _source_hash(mod['mesh'], mod['tex'])
            action, parts, texs, bones = _convert_entry(mod, entry, library_dir, args.replace)
            if action == 'updated':
                updated += 1
            else:
                created += 1
            print('%s %s -> %s (%d parts, %d textures, %d bones)' % (
                action, label, entry['packFolder'], parts, texs, bones))
        except Exception as exc:
            failed += 1
            print('failed %s: %s' % (label, exc))
    print('found %d GHWTDE character mods.' % result['count'])
    print('converted %d new pack(s), updated %d, skipped %d, failed %d.' % (
        created, updated, skipped, failed))
    return 0 if failed == 0 else 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Convert GHWTDE character mods into Stage Tour character packs.')
    parser.add_argument('--scan', metavar='MODS_DIR', help='scan a GHWTDE DATA/MODS folder')
    parser.add_argument('--convert', metavar='MODS_DIR', help='convert GHWTDE mods from a DATA/MODS folder')
    parser.add_argument('--library', metavar='DIR', default=None,
                        help='character library folder (default: Mods/Characters)')
    parser.add_argument('--replace', action='store_true',
                        help='rebuild packs that are already installed')
    parser.add_argument('--json', action='store_true', help='print scan result as JSON')
    args = parser.parse_args(argv)
    if not args.scan and not args.convert:
        parser.error('choose --scan DIR or --convert DIR')
    if args.scan:
        return cmd_scan(args)
    return cmd_convert(args)


if __name__ == '__main__':
    raise SystemExit(main())
