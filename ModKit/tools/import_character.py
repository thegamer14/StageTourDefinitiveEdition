"""Import any humanoid model into a Stage Tour character pack (auto-rig).

Supported inputs:
    .glb / .gltf   skinned or static glTF 2.0 models
    .obj           static Wavefront OBJ models (with .mtl and textures)
    folder         a GHWTDE character mod folder (character.ini) or a folder
                   that holds one model file

The model is fitted to the Stage Tour MaleLarge carrier skeleton (EldricVeyne):
skinned models are retargeted joint by joint (joint names are matched to the
carrier bones automatically), static models get geometric auto-weights. The
same auto-fixes as the GHWTDE converter then run: neck length and the shoulder
blend. The result is a normal character pack (manifest.json,
model.bin, textures/*.png) in Mods/Characters, so the Mod Kit plugin loads it
with no extra steps.

Usage:
    python import_character.py --import MODEL [--name NAME] [--library DIR]
                               [--replace] [--json]
"""
import argparse
import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import struct
import urllib.parse

from PIL import Image

import character_rig
import convert_character

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, 'converter_data')
CARRIER_PATH = os.path.join(DATA_DIR, 'character_carrier.json')
DEFAULT_LIBRARY = convert_character.DEFAULT_LIBRARY
TARGET_HEIGHT = 1.96
MODEL_EXTENSIONS = ('.glb', '.gltf', '.obj')

_COMPONENT = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
_COUNTS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}


class ImportError_(Exception):
    pass



def _mat_ident():
    return [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]


def _mat_mul(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]


def _mat_point(m, p):
    x, y, z = p
    return (m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
            m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
            m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3])


def _mat_dir(m, p):
    x, y, z = p
    return (m[0][0] * x + m[0][1] * y + m[0][2] * z,
            m[1][0] * x + m[1][1] * y + m[1][2] * z,
            m[2][0] * x + m[2][1] * y + m[2][2] * z)


def _norm(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length < 1e-9:
        return (0.0, 1.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _quat_matrix(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0.0],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0.0],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0.0],
            [0.0, 0.0, 0.0, 1.0]]


def _mat_inverse_affine(m):
    """Inverse of an affine 4x4 row-major matrix. Returns None if singular."""
    a, b, c = m[0][0], m[0][1], m[0][2]
    d, e, f = m[1][0], m[1][1], m[1][2]
    g, h, i = m[2][0], m[2][1], m[2][2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return None
    inv = [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]
    tx, ty, tz = m[0][3], m[1][3], m[2][3]
    out = _mat_ident()
    for r in range(3):
        for cc in range(3):
            out[r][cc] = inv[r][cc]
        out[r][3] = -(inv[r][0] * tx + inv[r][1] * ty + inv[r][2] * tz)
    return out



def _read_buffers(doc, base_dir, glb_bin=None):
    buffers = []
    for i, buf in enumerate(doc.get('buffers', [])):
        if i == 0 and glb_bin is not None and 'uri' not in buf:
            buffers.append(glb_bin)
            continue
        uri = buf.get('uri', '')
        if uri.startswith('data:'):
            buffers.append(base64.b64decode(uri.split(',', 1)[1]))
        else:
            path = os.path.join(base_dir, urllib.parse.unquote(uri))
            if not os.path.isfile(path):
                raise ImportError_('glTF buffer not found: ' + uri)
            buffers.append(open(path, 'rb').read())
    return buffers


def _accessor(doc, buffers, index):
    acc = doc['accessors'][index]
    if 'bufferView' not in acc:
        return [tuple([0.0] * _COUNTS[acc['type']]) for _ in range(acc['count'])]
    bv = doc['bufferViews'][acc['bufferView']]
    buf = buffers[bv.get('buffer', 0)]
    fmt, size = _COMPONENT[acc['componentType']]
    n = _COUNTS[acc['type']]
    count = acc['count']
    stride = bv.get('byteStride') or size * n
    base = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
    out = []
    for i in range(count):
        vals = struct.unpack_from('<' + fmt * n, buf, base + i * stride)
        if acc.get('normalized'):
            if acc['componentType'] == 5121:
                vals = tuple(v / 255.0 for v in vals)
            elif acc['componentType'] == 5123:
                vals = tuple(v / 65535.0 for v in vals)
            elif acc['componentType'] == 5120:
                vals = tuple(max(v / 127.0, -1.0) for v in vals)
            elif acc['componentType'] == 5122:
                vals = tuple(max(v / 32767.0, -1.0) for v in vals)
        out.append(vals)
    return out


def _node_local(node):
    if 'matrix' in node:
        m = node['matrix']
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    t = node.get('translation', [0.0, 0.0, 0.0])
    q = node.get('rotation', [0.0, 0.0, 0.0, 1.0])
    s = node.get('scale', [1.0, 1.0, 1.0])
    r = _quat_matrix(q)
    m = _mat_ident()
    for i in range(3):
        for j in range(3):
            m[i][j] = r[i][j] * s[j]
        m[i][3] = t[i]
    return m


def _world_transforms(doc):
    nodes = doc.get('nodes', [])
    world = [None] * len(nodes)

    def walk(i, parent):
        if world[i] is not None:
            return
        m = _mat_mul(parent, _node_local(nodes[i]))
        world[i] = m
        for c in nodes[i].get('children', []):
            walk(c, m)

    ident = _mat_ident()
    for scene in doc.get('scenes', []):
        for root in scene.get('nodes', []):
            walk(root, ident)
    for i in range(len(nodes)):
        if world[i] is None:
            walk(i, ident)
    return world


def _image_from_bytes(data):
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert('RGBA')
    except Exception:
        return None


def _gltf_images(doc, buffers, base_dir):
    out = []
    for img in doc.get('images', []):
        data = None
        if 'bufferView' in img:
            bv = doc['bufferViews'][img['bufferView']]
            buf = buffers[bv.get('buffer', 0)]
            start = bv.get('byteOffset', 0)
            data = buf[start:start + bv['byteLength']]
        elif 'uri' in img:
            uri = img['uri']
            if uri.startswith('data:'):
                data = base64.b64decode(uri.split(',', 1)[1])
            else:
                path = os.path.join(base_dir, urllib.parse.unquote(uri))
                if os.path.isfile(path):
                    data = open(path, 'rb').read()
        out.append(_image_from_bytes(data) if data else None)
    return out


def _solid_image(color):
    r, g, b = [max(0, min(255, int(round(c * 255)))) for c in color[:3]]
    a = max(0, min(255, int(round((color[3] if len(color) > 3 else 1.0) * 255))))
    return Image.new('RGBA', (8, 8), (r, g, b, a))


def _gltf_material_image(doc, images, index):
    if index is None:
        return None, False
    mats = doc.get('materials', [])
    if index < 0 or index >= len(mats):
        return None, False
    mat = mats[index]
    blend = mat.get('alphaMode', 'OPAQUE') == 'BLEND'
    pbr = mat.get('pbrMetallicRoughness', {})
    image = None
    tex = pbr.get('baseColorTexture')
    if tex is not None:
        textures = doc.get('textures', [])
        ti = tex.get('index', -1)
        if 0 <= ti < len(textures):
            src = textures[ti].get('source')
            if src is not None and 0 <= src < len(images):
                image = images[src]
    if image is None:
        color = pbr.get('baseColorFactor', [0.8, 0.8, 0.8, 1.0])
        image = _solid_image(color)
    return image, blend


def read_gltf(path):
    raw = open(path, 'rb').read()
    base_dir = os.path.dirname(os.path.abspath(path))
    glb_bin = None
    if raw[:4] == b'glTF':
        o = 12
        doc = None
        while o + 8 <= len(raw):
            clen, ctype = struct.unpack_from('<II', raw, o)
            o += 8
            chunk = raw[o:o + clen]
            o += clen
            if ctype == 0x4E4F534A:
                doc = json.loads(chunk.decode('utf-8'))
            elif ctype == 0x004E4942:
                glb_bin = chunk
        if doc is None:
            raise ImportError_('GLB file has no JSON chunk')
    else:
        doc = json.loads(raw.decode('utf-8-sig'))
    buffers = _read_buffers(doc, base_dir, glb_bin)
    images = _gltf_images(doc, buffers, base_dir)
    world = _world_transforms(doc)
    nodes = doc.get('nodes', [])
    skins = []
    for skin in doc.get('skins', []):
        joints = skin.get('joints', [])
        names = [nodes[j].get('name', 'joint%d' % j) for j in joints]
        ibm_index = skin.get('inverseBindMatrices')
        ibms = _accessor(doc, buffers, ibm_index) if ibm_index is not None else None
        positions = []
        from_ibm = False
        for k, j in enumerate(joints):
            m = world[j] if world[j] is not None else _mat_ident()
            p = (m[0][3], m[1][3], m[2][3])
            if ibms is not None and k < len(ibms) and len(ibms[k]) == 16:
                vals = ibms[k]
                mat = [[vals[c * 4 + r] for c in range(4)] for r in range(4)]
                inv = _mat_inverse_affine(mat)
                if inv is not None:
                    p = (inv[0][3], inv[1][3], inv[2][3])
                    from_ibm = True
            positions.append(p)
        skins.append({'joints': joints, 'names': names, 'positions': positions, 'from_ibm': from_ibm})
    meshes = []
    for ni, node in enumerate(nodes):
        if 'mesh' not in node:
            continue
        mesh = doc['meshes'][node['mesh']]
        node_world = world[ni] if world[ni] is not None else _mat_ident()
        skin_index = node.get('skin')
        prims = []
        for prim in mesh.get('primitives', []):
            attrs = prim.get('attributes', {})
            if 'POSITION' not in attrs:
                continue
            positions = _accessor(doc, buffers, attrs['POSITION'])
            normals = _accessor(doc, buffers, attrs['NORMAL']) if 'NORMAL' in attrs else None
            uvs = _accessor(doc, buffers, attrs['TEXCOORD_0']) if 'TEXCOORD_0' in attrs else None
            joints = _accessor(doc, buffers, attrs['JOINTS_0']) if 'JOINTS_0' in attrs else None
            weights = _accessor(doc, buffers, attrs['WEIGHTS_0']) if 'WEIGHTS_0' in attrs else None
            if 'indices' in prim:
                idx = _accessor(doc, buffers, prim['indices'])
                faces = [(idx[i][0], idx[i + 1][0], idx[i + 2][0]) for i in range(0, len(idx) - 2, 3)]
            else:
                faces = [(i, i + 1, i + 2) for i in range(0, len(positions) - 2, 3)]
            image, blend = _gltf_material_image(doc, images, prim.get('material'))
            prims.append({
                'positions': positions, 'normals': normals, 'uvs': uvs,
                'joints': joints, 'weights': weights, 'faces': faces,
                'image': image, 'blend': blend, 'node_world': node_world,
                'skin': skin_index if joints is not None else None,
            })
        if prims:
            meshes.append({'name': mesh.get('name', 'mesh%d' % node['mesh']), 'prims': prims})
    return {'kind': 'gltf', 'meshes': meshes, 'skins': skins, 'path': path}



def _obj_material_images(path):
    """Read the .mtl next to an OBJ. Returns {material: (PIL image, blend)}."""
    base_dir = os.path.dirname(os.path.abspath(path))
    out = {}
    mtl_path = None
    for line in open(path, 'r', encoding='utf-8', errors='replace'):
        if line.startswith('mtllib '):
            mtl_path = os.path.join(base_dir, line[7:].strip())
            break
    if not mtl_path or not os.path.isfile(mtl_path):
        return out
    current = None
    for line in open(mtl_path, 'r', encoding='utf-8', errors='replace'):
        line = line.strip()
        if line.startswith('newmtl '):
            current = line[7:].strip()
            out[current] = [None, [0.8, 0.8, 0.8, 1.0], False]
        elif current is None:
            continue
        elif line.startswith('map_Kd ') or line.startswith('map_kd '):
            tex = line.split(None, 1)[1].strip().strip('"')
            tex_path = os.path.join(base_dir, tex)
            if os.path.isfile(tex_path):
                img = _image_from_bytes(open(tex_path, 'rb').read())
                if img is not None:
                    out[current][0] = img
        elif line.startswith('Kd '):
            parts = line.split()
            if len(parts) >= 4:
                try:
                    out[current][1] = [float(parts[1]), float(parts[2]), float(parts[3]), 1.0]
                except ValueError:
                    pass
        elif line.startswith('d ') or line.startswith('Tr '):
            try:
                out[current][2] = float(line.split()[1]) < 1.0
            except (ValueError, IndexError):
                pass
    result = {}
    for name, (img, color, blend) in out.items():
        if img is None:
            img = _solid_image(color)
        result[name] = (img, blend)
    return result


def read_obj(path):
    positions = []
    normals = []
    uvs = []
    groups = {}
    order = []
    current = None
    for line in open(path, 'r', encoding='utf-8', errors='replace'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('v '):
            parts = line.split()
            positions.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif line.startswith('vn '):
            parts = line.split()
            normals.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif line.startswith('vt '):
            parts = line.split()
            uvs.append((float(parts[1]), float(parts[2])))
        elif line.startswith('usemtl ') or line.startswith('g ') or line.startswith('o '):
            name = line.split(None, 1)[1].strip() if ' ' in line else 'default'
            if name not in groups:
                groups[name] = []
                order.append(name)
            current = name
        elif line.startswith('f '):
            if current is None:
                current = 'default'
                if current not in groups:
                    groups[current] = []
                    order.append(current)
            corners = []
            for token in line.split()[1:]:
                bits = token.split('/')
                vi = int(bits[0]) - 1
                ti = int(bits[1]) - 1 if len(bits) > 1 and bits[1] else -1
                ni = int(bits[2]) - 1 if len(bits) > 2 and bits[2] else -1
                corners.append((vi, ti, ni))
            for i in range(1, len(corners) - 1):
                groups[current].append((corners[0], corners[i], corners[i + 1]))
    if not positions:
        raise ImportError_('OBJ file has no vertices')
    images = _obj_material_images(path)
    prims = []
    for name in order:
        faces = groups[name]
        if not faces:
            continue
        remap = {}
        verts = []
        out_faces = []
        for tri in faces:
            ids = []
            for (vi, ti, ni) in tri:
                key = (vi, ti, ni)
                if key not in remap:
                    remap[key] = len(verts)
                    n = normals[ni] if 0 <= ni < len(normals) else None
                    uv = uvs[ti] if 0 <= ti < len(uvs) else (0.0, 0.0)
                    verts.append((positions[vi], n, uv))
                ids.append(remap[key])
            out_faces.append(tuple(ids))
        img, blend = images.get(name, (None, False))
        if img is None:
            img = _solid_image([0.8, 0.8, 0.8, 1.0])
        prims.append({
            'positions': [v[0] for v in verts],
            'normals': [v[1] for v in verts],
            'uvs': [v[2] for v in verts],
            'joints': None, 'weights': None, 'faces': out_faces,
            'image': img, 'blend': blend, 'node_world': _mat_ident(), 'skin': None,
        })
    return {'kind': 'obj', 'meshes': [{'name': os.path.basename(path), 'prims': prims}],
            'skins': [], 'path': path}



def _compute_vertex_normals(positions, faces):
    """Smooth vertex normals from the face winding (for models with no normals)."""
    normals = [[0.0, 0.0, 0.0] for _ in positions]
    for a, b, c in faces:
        if a >= len(positions) or b >= len(positions) or c >= len(positions):
            continue
        pa, pb, pc = positions[a], positions[b], positions[c]
        n = _cross(_sub(pb, pa), _sub(pc, pa))
        for idx in (a, b, c):
            normals[idx][0] += n[0]
            normals[idx][1] += n[1]
            normals[idx][2] += n[2]
    return [_norm(tuple(n)) for n in normals]


def _bake_and_mirror(model):
    """Bake node transforms into the geometry and mirror X.

    glTF and OBJ are right-handed: a model that faces +Z has its left side at
    +X. The carrier rig is Unity-style left-handed: its left side is at -X.
    Bake the node transforms, mirror X on the geometry and on the skin joints,
    and reverse the face winding.
    """
    for mesh in model['meshes']:
        for prim in mesh['prims']:
            m = prim.get('node_world') or _mat_ident()
            positions = prim['positions']
            normals = prim.get('normals')
            world = [_mat_point(m, p) for p in positions]
            if normals is None or any(n is None for n in normals):
                world_normals = _compute_vertex_normals(world, prim['faces'])
            else:
                world_normals = [_norm(_mat_dir(m, n)) for n in normals]
            prim['positions'] = [(-p[0], p[1], p[2]) for p in world]
            prim['normals'] = [(-n[0], n[1], n[2]) for n in world_normals]
            prim['faces'] = [(a, c, b) for (a, b, c) in prim['faces']]
            prim['node_world'] = _mat_ident()
    for skin in model['skins']:
        skin['positions'] = [(-p[0], p[1], p[2]) for p in skin['positions']]


def _model_bounds(model):
    lo = [1e18, 1e18, 1e18]
    hi = [-1e18, -1e18, -1e18]
    for mesh in model['meshes']:
        for prim in mesh['prims']:
            m = prim['node_world']
            for p in prim['positions']:
                w = _mat_point(m, p)
                for i in range(3):
                    lo[i] = min(lo[i], w[i])
                    hi[i] = max(hi[i], w[i])
    return lo, hi


def _normalize_model(model):
    """Scale and move the model so it stands on the carrier's feet line."""
    lo, hi = _model_bounds(model)
    ext = [hi[i] - lo[i] for i in range(3)]
    z_up = ext[2] > ext[1] * 1.15 and model['kind'] == 'obj'
    if z_up:
        for mesh in model['meshes']:
            for prim in mesh['prims']:
                prim['positions'] = [(p[0], p[2], -p[1]) for p in prim['positions']]
                prim['normals'] = [(n[0], n[2], -n[1]) for n in prim['normals']]
        for skin in model['skins']:
            skin['positions'] = [(p[0], p[2], -p[1]) for p in skin['positions']]
        lo, hi = _model_bounds(model)
        ext = [hi[i] - lo[i] for i in range(3)]
    height = max(ext[1], 1e-6)
    scale = TARGET_HEIGHT / height
    cx = (lo[0] + hi[0]) * 0.5
    cz = (lo[2] + hi[2]) * 0.5
    def fix(p):
        return ((p[0] - cx) * scale, (p[1] - lo[1]) * scale, (p[2] - cz) * scale)
    for mesh in model['meshes']:
        for prim in mesh['prims']:
            prim['positions'] = [fix(p) for p in prim['positions']]
            prim['normals'] = [_norm(n) for n in prim['normals']]
    for skin in model['skins']:
        skin['positions'] = [fix(p) for p in skin['positions']]


def _split_slot_parts(out_verts, head_flags, faces, carrier, name, image, blend):
    """Split faces into body (slot 0) and head (slot 1) parts."""
    parts = []
    head_faces = []
    body_faces = []
    for (a, b, c) in faces:
        if a >= len(out_verts) or b >= len(out_verts) or c >= len(out_verts):
            continue
        if head_flags[a] and head_flags[b] and head_flags[c]:
            head_faces.append((a, b, c))
        else:
            body_faces.append((a, b, c))
    for slot, slot_faces in ((0, body_faces), (1, head_faces)):
        if not slot_faces:
            continue
        used = sorted({i for f in slot_faces for i in f})
        remap = {old: new for new, old in enumerate(used)}
        verts = []
        for old in used:
            v = out_verts[old]
            w = dict(v['weights'])
            if slot == 1:
                fixed = {}
                for bone, weight in w.items():
                    if bone in carrier['head_pos']:
                        fixed[bone] = fixed.get(bone, 0.0) + weight
                    else:
                        fixed['Chest_M'] = fixed.get('Chest_M', 0.0) + weight
                w = fixed
            verts.append({'pos': list(v['pos']), 'normal': v['normal'], 'tangent': v['tangent'],
                          'uv': v['uv'], 'weights': w})
        parts.append({
            'name': ('Head' if slot else 'Body') + '_' + name,
            'slot': slot,
            'texture': None,
            'image': image,
            'blend': blend,
            'verts': verts,
            'faces': [(remap[a], remap[b], remap[c]) for a, b, c in slot_faces],
        })
    return parts


def _retarget_skinned(model, carrier):
    """Retarget a skinned model to the carrier skeleton. Returns parts."""
    body_pos = carrier['body_pos']
    head_pos = carrier['head_pos']
    all_bones = set(body_pos) | set(head_pos)

    def carrier_pos(bone):
        return body_pos.get(bone) or head_pos.get(bone)

    parts = []
    for mesh in model['meshes']:
        for prim in mesh['prims']:
            skin_index = prim.get('skin')
            if skin_index is None or skin_index >= len(model['skins']):
                continue
            skin = model['skins'][skin_index]
            names = skin['names']
            src_pos = skin['positions']
            mapped = [character_rig.map_joint_name_full(n) for n in names]
            for i, bone in enumerate(mapped):
                if bone is not None:
                    continue
                p = src_pos[i]
                best = None
                best_d = 1e18
                for name, cpos in body_pos.items():
                    if name.startswith(('Thumb', 'Index', 'Middle', 'Ring', 'Pinky')):
                        continue
                    d = (p[0] - cpos[0]) ** 2 + (p[1] - cpos[1]) ** 2 + (p[2] - cpos[2]) ** 2
                    if d < best_d:
                        best_d = d
                        best = name
                mapped[i] = best or 'Root_M'
            rep = {}
            for i, bone in enumerate(mapped):
                if bone not in rep:
                    rep[bone] = i
            joint_xform = []
            for j, bone in enumerate(mapped):
                cpos = carrier_pos(bone)
                src = src_pos[j]
                rot = ((0.0, 1.0, 0.0), 0.0)
                dst = None
                src_dir = None
                nxt = character_rig.OUTGOING.get(bone)
                if nxt is not None and nxt in rep and nxt in all_bones:
                    dst = _sub(carrier_pos(nxt), cpos)
                    src_dir = _sub(src_pos[rep[nxt]], src)
                else:
                    prev = character_rig.PARENT.get(bone)
                    if prev is not None and prev in rep and prev in all_bones:
                        dst = _sub(cpos, carrier_pos(prev))
                        src_dir = _sub(src, src_pos[rep[prev]])
                if dst is not None and src_dir is not None:
                    if (math.sqrt(sum(c * c for c in src_dir)) > 1e-6 and
                            math.sqrt(sum(c * c for c in dst)) > 1e-6):
                        rot = character_rig.rotation_between(src_dir, dst)
                joint_xform.append((src, cpos, rot))
            positions = prim['positions']
            normals = prim['normals']
            uvs = prim.get('uvs')
            joints = prim.get('joints')
            weights = prim.get('weights')
            out_verts = []
            head_flags = []
            for vi in range(len(positions)):
                wp = positions[vi]
                wn = normals[vi]
                acc = [0.0, 0.0, 0.0]
                nacc = [0.0, 0.0, 0.0]
                total = 0.0
                wmap = {}
                for k in range(4):
                    w = weights[vi][k] if weights else 0.0
                    if w <= 1e-6:
                        continue
                    ji = int(joints[vi][k]) if joints else 0
                    if 0 <= ji < len(joint_xform):
                        src, cpos, rot = joint_xform[ji]
                        bone = mapped[ji]
                    else:
                        src, cpos, rot = (0.0, 0.0, 0.0), carrier_pos('Root_M'), ((0.0, 1.0, 0.0), 0.0)
                        bone = 'Root_M'
                    rp = character_rig._apply_rot(_sub(wp, src), rot)
                    acc[0] += (rp[0] + cpos[0]) * w
                    acc[1] += (rp[1] + cpos[1]) * w
                    acc[2] += (rp[2] + cpos[2]) * w
                    rn = character_rig._apply_rot(wn, rot)
                    nacc[0] += rn[0] * w
                    nacc[1] += rn[1] * w
                    nacc[2] += rn[2] * w
                    total += w
                    wmap[bone] = wmap.get(bone, 0.0) + w
                if total <= 1e-8:
                    pos = list(wp)
                    nrm = wn
                    total = 1.0
                    wmap = {'Root_M': 1.0}
                else:
                    pos = [acc[0] / total, acc[1] / total, acc[2] / total]
                    nrm = _norm((nacc[0], nacc[1], nacc[2]))
                uv = uvs[vi] if uvs else (0.0, 0.0)
                weights_n = {b: w / total for b, w in wmap.items()}
                out_verts.append({'pos': pos, 'normal': nrm, 'tangent': (1.0, 0.0, 0.0, 1.0),
                                  'uv': (uv[0], uv[1]), 'weights': weights_n})
                head_flags.append(weights_n.get('Head_M', 0.0) > 0.5)
            parts.extend(_split_slot_parts(out_verts, head_flags, prim['faces'],
                                           carrier, mesh['name'], prim['image'], prim['blend']))
    return parts


def _auto_rig_static(model, carrier):
    """Auto-weight a static model to the carrier skeleton. Returns parts."""
    parts = []
    for mesh in model['meshes']:
        for prim in mesh['prims']:
            positions = prim['positions']
            normals = prim['normals']
            uvs = prim.get('uvs') or [(0.0, 0.0)] * len(positions)
            is_head = [p[1] > 1.66 and math.hypot(p[0], p[2] - 0.02) < 0.24 for p in positions]
            out_verts = []
            for i, p in enumerate(positions):
                weights = character_rig.auto_weight_static(p, is_head[i], carrier)
                out_verts.append({'pos': list(p), 'normal': normals[i], 'tangent': (1.0, 0.0, 0.0, 1.0),
                                  'uv': (uvs[i][0], uvs[i][1]), 'weights': weights})
            parts.extend(_split_slot_parts(out_verts, is_head, prim['faces'],
                                           carrier, mesh['name'], prim['image'], prim['blend']))
    return parts


def _tangents(part):
    """Simple per-vertex tangents from UV derivatives."""
    verts = part['verts']
    acc = [[0.0, 0.0, 0.0] for _ in verts]
    for (a, b, c) in part['faces']:
        pa, pb, pc = verts[a], verts[b], verts[c]
        e1 = _sub(pb['pos'], pa['pos'])
        e2 = _sub(pc['pos'], pa['pos'])
        du1 = pb['uv'][0] - pa['uv'][0]
        dv1 = pb['uv'][1] - pa['uv'][1]
        du2 = pc['uv'][0] - pa['uv'][0]
        dv2 = pc['uv'][1] - pa['uv'][1]
        det = du1 * dv2 - du2 * dv1
        if abs(det) < 1e-12:
            continue
        r = 1.0 / det
        t = ((e1[0] * dv2 - e2[0] * dv1) * r, (e1[1] * dv2 - e2[1] * dv1) * r, (e1[2] * dv2 - e2[2] * dv1) * r)
        for i in (a, b, c):
            acc[i][0] += t[0]
            acc[i][1] += t[1]
            acc[i][2] += t[2]
    out = []
    for i, v in enumerate(verts):
        t = acc[i]
        if t[0] * t[0] + t[1] * t[1] + t[2] * t[2] < 1e-12:
            out.append((1.0, 0.0, 0.0, 1.0))
        else:
            n = _norm(t)
            out.append((n[0], n[1], n[2], 1.0))
    return out


def _write_pack(out_dir, parts, manifest):
    images = []
    image_index = {}
    texture_names = []
    texture_files = []
    for part in parts:
        img = part.get('image')
        if img is None:
            part['texture_index'] = -1
            continue
        key = id(img)
        if key not in image_index:
            filename = 't%d.png' % len(images)
            image_index[key] = len(images)
            images.append(img)
            texture_names.append(filename)
            texture_files.append((filename, img))
        part['texture_index'] = image_index[key]
    bone_table = []
    bone_index = {}

    def bone_slot(name):
        if name not in bone_index:
            bone_index[name] = len(bone_table)
            bone_table.append(name)
        return bone_index[name]

    packed = []
    for part in parts:
        tangents = _tangents(part)
        out_verts = []
        for i, v in enumerate(part['verts']):
            items = sorted(v['weights'].items(), key=lambda kv: kv[1], reverse=True)[:4]
            total = sum(w for _, w in items)
            if total <= 1e-8:
                items = [('Root_M', 1.0)]
                total = 1.0
            indices = [bone_slot(n) for n, _ in items]
            weights = [w / total for _, w in items]
            while len(indices) < 4:
                indices.append(0)
                weights.append(0.0)
            out_verts.append((tuple(v['pos']), v['normal'], tangents[i], v['uv'], indices, weights))
        packed.append({
            'name': part['name'], 'slot': part['slot'], 'texture_index': part['texture_index'],
            'blend': part['blend'], 'verts': out_verts, 'faces': part['faces'],
        })
    model = convert_character._model_bytes(packed, texture_names, bone_table)
    textures_dir = os.path.join(out_dir, 'textures')
    os.makedirs(textures_dir, exist_ok=True)
    for filename, img in texture_files:
        img.save(os.path.join(textures_dir, filename), optimize=True)
    with open(os.path.join(out_dir, 'model.bin'), 'wb') as handle:
        handle.write(model)
    with open(os.path.join(out_dir, 'manifest.json'), 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write('\n')
    return len(parts), len(texture_files), len(bone_table)



def _slug(text):
    parts = re.findall(r'[A-Za-z0-9]+', text or '')
    slug = ''.join(p[:1].upper() + p[1:] for p in parts)
    return slug[:40] or 'Model'


def _find_model_file(folder):
    files = []
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(MODEL_EXTENSIONS):
            files.append(os.path.join(folder, name))
    if not files:
        raise ImportError_('no .glb, .gltf or .obj file found in ' + folder)
    if len(files) > 1:
        names = ', '.join(os.path.basename(f) for f in files)
        raise ImportError_('more than one model file in ' + folder + ' (' + names + '); pick one file')
    return files[0]


def import_model(source, name=None, library=None, replace=False):
    library = os.path.abspath(library or DEFAULT_LIBRARY)
    source = os.path.abspath(source)
    if os.path.isdir(source):
        if os.path.isfile(os.path.join(source, 'character.ini')):
            root = source
            result = convert_character.scan_mods(root, library)
            if not result.get('ok'):
                raise ImportError_(result.get('error', 'scan failed'))
            entry = next((e for e in result['mods']
                          if os.path.abspath(e['folder']) == source), None)
            if entry is None:
                raise ImportError_('no character.ini found in ' + source)
            if entry['status'] == 'unsupported':
                raise ImportError_(entry.get('reason') or 'unsupported mod')
            if entry['status'] == 'installed' and not replace:
                return {'ok': True, 'action': 'skipped', 'folder': entry['packFolder'],
                        'id': entry['packId'], 'name': entry['displayName']}
            mod = convert_character._load_mod(os.path.join(entry['folder'], 'character.ini'), root)
            mod['source_hash'] = convert_character._source_hash(mod['mesh'], mod['tex'])
            action, parts, texs, bones = convert_character._convert_entry(mod, entry, library, replace)
            return {'ok': True, 'action': action, 'folder': entry['packFolder'],
                    'id': entry['packId'], 'name': entry['displayName'],
                    'parts': parts, 'textures': texs, 'bones': bones}
        source = _find_model_file(source)
    if not os.path.isfile(source):
        raise ImportError_('model file not found: ' + source)
    ext = os.path.splitext(source)[1].lower()
    if ext in ('.glb', '.gltf'):
        model = read_gltf(source)
    elif ext == '.obj':
        model = read_obj(source)
    else:
        raise ImportError_('unsupported model format: ' + ext + ' (use .glb, .gltf or .obj)')
    carrier = character_rig.load_carrier(CARRIER_PATH)
    display = (name or os.path.splitext(os.path.basename(source))[0]).strip() or 'Imported Model'
    _bake_and_mirror(model)
    _normalize_model(model)
    skinned = any(p.get('skin') is not None for m in model['meshes'] for p in m['prims'])
    if skinned:
        parts = _retarget_skinned(model, carrier)
    else:
        parts = _auto_rig_static(model, carrier)
    if not parts:
        raise ImportError_('model has no drawable geometry')
    report = character_rig.apply_autofixes(parts, carrier)
    slug = _slug(display)
    folder = 'Imported_' + slug
    asset = folder
    char_name = asset + '.Default'
    manifest = {
        'Name': display,
        'Version': '1.0.0',
        'Description': 'Imported model: ' + os.path.basename(source),
        'Kind': 'Character',
        'CharacterId': 'Character.' + char_name,
        'CharacterName': char_name,
        'DisplayName': display,
        'AssetName': asset,
        'VariantGroup': asset,
        'CarrierId': 'Character.EldricVeyne.Default',
        'CarrierName': 'EldricVeyne',
        'Source': 'MODEL:' + os.path.basename(source),
        'SourceHash': hashlib.md5(open(source, 'rb').read()).hexdigest(),
    }
    target = os.path.join(library, folder)
    tmp = os.path.join(library, '.tmp_%s_%d' % (folder, os.getpid()))
    backup = os.path.join(library, '.tmp_backup_%s_%d' % (folder, os.getpid()))
    exists = os.path.exists(target)
    if exists and not replace:
        raise ImportError_('pack folder already exists: ' + folder + ' (use --replace)')
    os.makedirs(library, exist_ok=True)
    try:
        for path in (tmp, backup):
            if os.path.exists(path):
                shutil.rmtree(path)
        os.makedirs(tmp, exist_ok=True)
        nparts, ntex, nbones = _write_pack(tmp, parts, manifest)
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
    finally:
        if os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
        if os.path.isdir(backup) and os.path.isdir(target):
            shutil.rmtree(backup, ignore_errors=True)
    return {'ok': True, 'action': 'updated' if exists else 'imported', 'folder': folder,
            'id': manifest['CharacterId'], 'name': display, 'parts': nparts,
            'textures': ntex, 'bones': nbones, 'skinned': skinned, 'autofix': report}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Import a model into a Stage Tour character pack (auto-rig).')
    parser.add_argument('--import', dest='source', metavar='MODEL',
                        help='.glb, .gltf, .obj, a model folder or a GHWTDE mod folder')
    parser.add_argument('--name', metavar='NAME', default=None, help='display name')
    parser.add_argument('--library', metavar='DIR', default=None,
                        help='character library folder (default: Mods/Characters)')
    parser.add_argument('--replace', action='store_true', help='replace an existing pack')
    parser.add_argument('--json', action='store_true', help='print the result as JSON')
    args = parser.parse_args(argv)
    if not args.source:
        parser.error('choose --import MODEL')
    try:
        result = import_model(args.source, args.name, args.library, args.replace)
    except Exception as exc:
        if args.json:
            print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        else:
            print('error:', exc)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        if result.get('action') == 'skipped':
            print('skipped %s: already installed (%s)' % (result.get('name'), result.get('folder')))
        else:
            print('%s %s -> %s (%d parts, %d textures, %d bones)' % (
                result.get('action'), result.get('name'), result.get('folder'),
                result.get('parts', 0), result.get('textures', 0), result.get('bones', 0)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
