#!/usr/bin/env python3
"""Convert Guitar Hero World Tour Definitive Edition instrument mods.

Only GHWTDE instrument mods work: a folder (or nested folders) with an
instrument.ini, a matching .skin.xen model and .tex.xen texture dictionary
under its Content folder. The converter writes Stage Tour instrument packs
(manifest.json, model.bin, textures/*.png) into Mods/Instruments.

Modes:
    python convert_instrument.py --scan MODS_DIR [--library DIR] [--json]
    python convert_instrument.py --convert MODS_DIR [--library DIR] [--replace]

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
import sys

from PIL import Image

try:
    import tool_paths
    DEFAULT_LIBRARY = os.path.join(tool_paths.root_dir(), 'Mods', 'Instruments')
except Exception:
    DEFAULT_LIBRARY = os.path.abspath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', '..', 'Mods', 'Instruments'))

KINDS = {
    'guitar': ('Guitar', 'GuitarId', 'GuitarName'),
    'bass': ('Bass', 'BassId', 'BassName'),
    'drum': ('DrumSet', 'DrumSetId', 'DrumSetName'),
}
CARRIERS = {
    'guitar': ('Guitar.GibsonLesPaul.CustomMossmist', 'LPCustomMossmist'),
    'bass': ('Bass.GibsonTobiasBass.BKIVBlackPearl', 'TBKIVBlackPearl'),
    'drum': ('DrumSet.Default', 'Default'),
}
TARGET_LENGTH = {'guitar': 1.04, 'bass': 1.04, 'drum': 1.47}


class ConvertError(Exception):
    pass


# ---------------------------------------------------------------------------
# Binary readers (GHWTDE .skin.xen and .tex.xen, big-endian)
# ---------------------------------------------------------------------------

def _require(data, offset, size, what):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ConvertError(what + ' is out of range')


def parse_tex(path):
    try:
        data = open(path, 'rb').read()
    except OSError as exc:
        raise ConvertError('cannot read texture file: %s' % exc)
    if len(data) < 16 or data[:6] != b'\xfa\xce\xca\xa7\x01\x1c':
        raise ConvertError('not a GHWTDE .tex.xen file')
    count = struct.unpack_from('>H', data, 6)[0]
    meta = struct.unpack_from('>I', data, 8)[0]
    _require(data, meta, 1, 'texture header')
    out = []
    pos = meta
    for index in range(count):
        _require(data, pos, 40, 'texture record')
        version = data[pos]
        if version != 10:
            raise ConvertError('not a GHWTDE texture (record version %d)' % version)
        header_size = data[pos + 1]
        if header_size < 40:
            raise ConvertError('bad GHWTDE texture header size')
        checksum = struct.unpack_from('>I', data, pos + 4)[0]
        width, height = struct.unpack_from('>2H', data, pos + 8)
        mips = data[pos + 20]
        compression = data[pos + 22]
        data_offset, data_size = struct.unpack_from('>2I', data, pos + 28)
        if data_size:
            _require(data, data_offset, data_size, 'texture data')
            blob = data[data_offset:data_offset + data_size]
        else:
            blob = b''
        out.append({
            'index': index, 'checksum': checksum, 'width': width, 'height': height,
            'mips': mips, 'compression': compression, 'blob': blob,
        })
        pos += header_size
    if not out:
        raise ConvertError('GHWTDE texture file has no textures')
    return out


def parse_skin(path):
    try:
        data = open(path, 'rb').read()
    except OSError as exc:
        raise ConvertError('cannot read skin file: %s' % exc)
    if len(data) < 48:
        raise ConvertError('not a GHWTDE .skin.xen file')
    if data[32] != 4:
        raise ConvertError('not a GHWTDE skin (material version %d)' % data[32])
    mat_count = struct.unpack_from('>H', data, 34)[0]
    mat_list_size = struct.unpack_from('>I', data, 36)[0]
    _require(data, 32, mat_list_size, 'material list')
    mats = []
    pos = 48
    for index in range(mat_count):
        _require(data, pos, 188, 'material')
        checksum = struct.unpack_from('>I', data, pos)[0]
        template = struct.unpack_from('>I', data, pos + 112)[0]
        tex_count = struct.unpack_from('>I', data, pos + 136)[0]
        tex_rel = struct.unpack_from('>I', data, pos + 140)[0]
        mat_size = struct.unpack_from('>I', data, pos + 148)[0]
        flags = struct.unpack_from('>I', data, pos + 156)[0]
        blend_mode = struct.unpack_from('>I', data, pos + 168)[0]
        cutoff = data[pos + 184]
        if mat_size < 188 or tex_count > 64:
            raise ConvertError('bad GHWTDE material record')
        _require(data, pos + tex_rel, tex_count * 4, 'material texture samples')
        samples = list(struct.unpack_from('>%dI' % tex_count, data, pos + tex_rel)) if tex_count else []
        mats.append({
            'checksum': checksum, 'template': template, 'flags': flags,
            'blend_mode': blend_mode, 'cutoff': cutoff, 'samples': samples,
        })
        pos += mat_size

    scene = 32 + mat_list_size
    _require(data, scene, 4, 'scene data')
    if struct.unpack_from('>I', data, scene)[0] == 0xBABEFACE:
        _require(data, scene + 4, 4, 'scene padding')
        pad_count = struct.unpack_from('>I', data, scene + 4)[0]
        scene += 8 + pad_count
    _require(data, scene, 144, 'scene header')
    sector_count = struct.unpack_from('>I', data, scene + 108)[0]
    off_csector = struct.unpack_from('>I', data, scene + 112)[0]
    off_cgeom = struct.unpack_from('>I', data, scene + 116)[0]
    off_smesh = struct.unpack_from('>I', data, scene + 128)[0]
    if sector_count > 100000:
        raise ConvertError('not a GHWTDE skin (bad sector count)')
    sectors = []
    for index in range(sector_count):
        sp = scene + off_csector + index * 96
        _require(data, sp, 96, 'sector')
        flags = struct.unpack_from('>I', data, sp + 8)[0]
        sectors.append(flags)
    meshes = []
    geom_index = 0
    for index in range(sector_count):
        gp = scene + off_cgeom + geom_index * 96
        _require(data, gp, 96, 'geometry')
        if sectors[index] & 0x20:
            continue
        geom_index += 1
        start = struct.unpack_from('>I', data, gp + 72)[0]
        count = struct.unpack_from('>i', data, gp + 76)[0]
        if count < 0 or count > 100000:
            raise ConvertError('bad GHWTDE geometry mesh count')
        for j in range(count):
            q = scene + off_smesh + (start + j) * 112
            _require(data, q, 112, 'mesh record')
            meshes.append({
                'index': start + j,
                'off_uv': struct.unpack_from('>I', data, q + 16)[0],
                'uv_len': struct.unpack_from('>I', data, q + 28)[0],
                'flags': struct.unpack_from('>I', data, q + 36)[0],
                'uv_bool': data[q + 42],
                'stride': data[q + 43],
                'material': struct.unpack_from('>I', data, q + 52)[0],
                'face_count': struct.unpack_from('>H', data, q + 68)[0],
                'vertex_count': struct.unpack_from('>H', data, q + 70)[0],
                'off_faces': struct.unpack_from('>I', data, q + 88)[0],
                'starter': struct.unpack_from('>i', data, q + 92)[0],
                'face_type': struct.unpack_from('>I', data, q + 100)[0],
            })
    if not meshes:
        raise ConvertError('GHWTDE skin has no meshes')
    return {'data': data, 'scene': scene, 'materials': mats, 'meshes': meshes}


def _half16(raw):
    return struct.unpack('>e', struct.pack('>H', raw))[0]


def _from_ghwt(v):
    return (v[0], -v[2], v[1])


def _unpack_normals(p):
    nx = (p & 0x7FF) / 1024.0
    ny = ((p >> 11) & 0x7FF) / 1024.0
    nz = ((p >> 22) & 0x3FF) / 512.0
    if nx > 1:
        nx = -(2 - nx)
    if ny > 1:
        ny = -(2 - ny)
    if nz > 1:
        nz = -(2 - nz)
    return (nx, ny, nz)


def _uv_set_count(flags):
    return sum(1 for bit in (17, 19, 21, 23, 16, 18, 20, 22)
               if flags & (1 << bit))


def _read_mesh(skin, mesh):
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
    uv_sets = _uv_set_count(flags)
    tan_count = 2 if (flags & (1 << 11)) else 1 if (flags & (1 << 10)) else 0
    if mesh['stride'] <= 0 or vc * mesh['stride'] > len(data):
        raise ConvertError('bad GHWTDE mesh vertex data')

    verts = [{'co': None, 'no': (0.0, 1.0, 0.0), 'uv': (0.0, 0.0)} for _ in range(vc)]
    base = scene + mesh['off_uv'] + 32
    _require(data, base, vc * mesh['stride'], 'mesh UV block')
    for index in range(vc):
        o = base + index * mesh['stride']
        if not has_weights:
            if has_short:
                if o + 8 > len(data):
                    raise ConvertError('mesh vertex data is out of range')
                co = _from_ghwt((_half16(struct.unpack_from('>H', data, o)[0]),
                                 _half16(struct.unpack_from('>H', data, o + 2)[0]),
                                 _half16(struct.unpack_from('>H', data, o + 4)[0])))
                o += 8
            else:
                _require(data, o, 12, 'mesh vertex')
                co = _from_ghwt(struct.unpack_from('>3f', data, o))
                o += 12
            if has_pivot:
                o += 12
            if not compressed_uv:
                _require(data, o, 12, 'mesh normal')
                no = _from_ghwt(struct.unpack_from('>3f', data, o))
                o += 12
            else:
                _require(data, o, 4, 'mesh normal')
                no = _from_ghwt(_unpack_normals(struct.unpack_from('>I', data, o)[0]))
                o += 4
            for _ in range(tan_count):
                o += 4 if compressed_uv else 12
            if has_pre:
                o += 4
            verts[index]['co'] = co
            verts[index]['no'] = no
        if has_color:
            o += 4
        if has_post:
            o += 4
        uvs = []
        for _ in range(uv_sets):
            if compressed_uv:
                _require(data, o, 4, 'mesh UV')
                u = _half16(struct.unpack_from('>H', data, o)[0])
                v = _half16(struct.unpack_from('>H', data, o + 2)[0])
                o += 4
            else:
                _require(data, o, 8, 'mesh UV')
                u, v = struct.unpack_from('>2f', data, o)
                o += 8
            uvs.append((u, 1.0 - v))
        if uvs:
            verts[index]['uv'] = uvs[0]
        if has_lm_a:
            o += 4 if compressed_uv else 8
        if has_lm_b:
            o += 4 if compressed_uv else 8

    if mesh['starter'] >= 0:
        o = scene + mesh['starter']
        _require(data, o, 32, 'mesh vertex block')
        o += 16 + 4
        nums = struct.unpack_from('>3I', data, o)
        o += 12
        piece_count = sum(nums)
        if piece_count > 100000:
            raise ConvertError('bad GHWTDE mesh piece count')
        vidx = 0
        for _ in range(piece_count):
            _require(data, o, 16, 'mesh piece')
            count = struct.unpack_from('>I', data, o)[0]
            o += 16
            if count > 2000000:
                raise ConvertError('bad GHWTDE mesh piece vertex count')
            for _ in range(count):
                if has_weights:
                    # PC/GHWTDE weighted vertex: three float4 rows and weights.
                    _require(data, o, 56, 'mesh weighted vertex')
                    x1 = struct.unpack_from('>3f', data, o)
                    x2 = struct.unpack_from('>3f', data, o + 16)
                    x3 = struct.unpack_from('>3f', data, o + 32)
                    o += 56
                    co = _from_ghwt((x1[0], x2[0], x3[0]))
                    no = _from_ghwt((x1[1], x2[1], x3[1]))
                else:
                    _require(data, o, 12, 'mesh position')
                    co = _from_ghwt(struct.unpack_from('>3f', data, o))
                    o += 12
                    # UV/normal data for unweighted meshes already came from UV block.
                    no = (0.0, 1.0, 0.0)
                if vidx < len(verts):
                    verts[vidx]['co'] = co
                    if has_weights:
                        verts[vidx]['no'] = no
                else:
                    verts.append({'co': co, 'no': no, 'uv': (0.0, 0.0)})
                vidx += 1

    faces = []
    if mesh['off_faces'] > 0 and mesh['face_count'] > 0:
        o = scene + mesh['off_faces'] + 32
        _require(data, o, mesh['face_count'] * 2, 'mesh faces')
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
    return verts, faces


# ---------------------------------------------------------------------------
# Mod folder discovery and matching
# ---------------------------------------------------------------------------

def _clean(value):
    return ' '.join((value or '').split()).strip()


def _tokens(text):
    return re.findall(r'[a-z0-9]+', (text or '').lower())


def _norm(text):
    return ' '.join(_tokens(text))


def _compact(text):
    return ''.join(_tokens(text))


def _is_internal_finish(finish):
    f = _clean(finish)
    if not f:
        return True
    low = f.lower()
    if low in ('default', 'none', 'standard', 'stock'):
        return True
    if '_' in f:
        return True
    if not any(ch.isupper() for ch in f):
        return True
    return False


def _display_name(mod):
    base = mod['inst_name'] or mod['name'] or os.path.basename(mod['folder'])
    finish = mod['finish']
    if finish and not _is_internal_finish(finish) and finish.lower() not in base.lower():
        return base + ' - ' + finish
    return base


def _slug(text, fallback='Instrument'):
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
        raise ConvertError('cannot read instrument.ini: %s' % exc)
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str
    try:
        parser.read_string(raw.decode('utf-8-sig', errors='replace'))
    except Exception as exc:
        raise ConvertError('bad instrument.ini: %s' % exc)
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
    # Some mods have a slightly wrong Mesh name but one clear stem match.
    wanted = _compact(base.replace('.skin', ''))
    close = [p for p in skins if _compact(os.path.basename(p)[:-9]) == wanted]
    if len(close) == 1:
        return close[0]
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


def _load_mod(ini_path, root):
    mod_dir = os.path.dirname(ini_path)
    rel = os.path.relpath(mod_dir, root)
    parser = _read_ini(ini_path)
    if not parser.has_section('InstrumentInfo'):
        raise ConvertError('no [InstrumentInfo] section')
    info = parser['InstrumentInfo']
    meta = parser['ModInfo'] if parser.has_section('ModInfo') else {}
    kind_raw = _clean(info.get('Instrument', '')).lower()
    if kind_raw not in KINDS:
        raise ConvertError('unsupported instrument type: ' + (kind_raw or '(none)'))
    mesh_value = _clean(info.get('Mesh', ''))
    if not mesh_value:
        raise ConvertError('no Mesh value in instrument.ini')
    skin = _resolve_skin(mod_dir, mesh_value)
    tex = _resolve_tex(skin)
    return {
        'rel': rel.replace('\\', '/'),
        'folder': mod_dir,
        'ini': ini_path,
        'name': _clean(meta.get('Name', '')),
        'inst_name': _clean(info.get('Name', '')),
        'finish': _clean(info.get('FinishName', '')),
        'finish_group': _clean(info.get('FinishGroup', '')),
        'author': _clean(meta.get('Author', '')),
        'description': _clean(info.get('Description', '')) or _clean(meta.get('Description', '')),
        'kind': kind_raw,
        'mesh': skin,
        'tex': tex,
    }


def _source_hash(skin_path, tex_path):
    """Fingerprint model and texture files; finishes can share a skin."""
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


def _load_library(library_dir):
    entries = []
    if not os.path.isdir(library_dir):
        return entries
    for name in sorted(os.listdir(library_dir)):
        path = os.path.join(library_dir, name, 'manifest.json')
        if not os.path.isfile(path):
            continue
        try:
            manifest = json.loads(open(path, 'rb').read().decode('utf-8-sig', errors='replace'))
        except Exception:
            continue
        kind = None
        prefix = ''
        pid = ''
        for k, (pref, id_key, _name_key) in KINDS.items():
            if manifest.get(id_key):
                kind = k
                prefix = pref
                pid = str(manifest.get(id_key))
                break
        if not kind:
            continue
        display = _clean(manifest.get('DisplayName', '')) or _clean(manifest.get('Name', '')) or name
        desc = _clean(manifest.get('Description', ''))
        all_text = ' '.join([
            name, pid, display, _clean(manifest.get('Name', '')), desc,
            _clean(manifest.get('Source', '')),
        ])
        entries.append({
            'folder': name,
            'path': os.path.join(library_dir, name),
            'kind': kind,
            'kind_prefix': prefix,
            'id': pid,
            'display': display,
            'name': _clean(manifest.get('Name', '')),
            'desc': desc,
            'source': _clean(manifest.get('Source', '')),
            'source_hash': _clean(manifest.get('SourceHash', '')),
            'display_norm': _norm(display),
            'name_norm': _norm(manifest.get('Name', '')),
            'folder_compact': _compact(name),
            'id_compact': _compact(pid),
            'desc_compact': _norm(desc),
            'source_path': _clean(manifest.get('Source', '')).replace('\\', '/').lower(),
            'desc_path': desc.replace('\\', '/').lower(),
            'token_set': set(_tokens(all_text)),
            'display_raw': display,
        })
    return entries


def _mod_comparison_fields(mod):
    fields = {
        'name': _norm(mod.get('name', '')),
        'inst': _norm(mod.get('inst_name', '')),
        'finish': _norm(mod.get('finish', '')),
        'group': _norm(mod.get('finish_group', '')),
        'rel': mod.get('rel', '').replace('\\', '/').lower(),
        'rel_tokens': set(_tokens(mod.get('rel', ''))),
        'folder_compact': _compact(os.path.basename(mod.get('folder', ''))),
    }
    fields['name_compact'] = _compact(mod.get('name', ''))
    fields['inst_compact'] = _compact(mod.get('inst_name', ''))
    fields['finish_compact'] = _compact(mod.get('finish', ''))
    fields['base_display'] = _norm(_display_name(mod))
    return fields


def _match_score(mod, entry, mf=None):
    if mod['kind'] != entry['kind']:
        return 0
    if mf is None:
        mf = _mod_comparison_fields(mod)
    name = mf['name']
    inst = mf['inst']
    finish = mf['finish']
    finish_raw = _clean(mod.get('finish', ''))
    natural_finish = finish and not _is_internal_finish(finish_raw)
    if mod.get('source_hash') and entry.get('source_hash'):
        if mod['source_hash'].lower() == entry['source_hash'].lower():
            return 300
    rel = mod.get('rel', '').replace('\\', '/').lower()
    if entry['source'].lower() == ('ghwtde:' + rel):
        return 300
    if rel and ('ghwtde mod:' in entry['desc_path'] and rel in entry['desc_path']):
        return 260
    # Exact display/title candidates.
    candidates = []
    if natural_finish:
        if inst:
            candidates.append((inst + ' ' + finish, 125))
        if name:
            candidates.append((name + ' ' + finish, 122))
    if inst:
        candidates.append((inst, 104))
    if name:
        candidates.append((name, 102))
    if mod.get('finish_group'):
        candidates.append((mf['group'], 78))
    if natural_finish:
        candidates.append((finish, 74))
    best = 0
    for cand, score in candidates:
        if cand and entry['display_norm'] == cand:
            best = max(best, score)
        if cand and entry['name_norm'] == cand:
            best = max(best, score - 4)
    if best:
        return best
    # Display has "Base - Finish"; compare both parts.
    if ' - ' in entry['display_raw']:
        base_part, fin_part = entry['display_raw'].rsplit(' - ', 1)
        if finish and _norm(fin_part) == finish:
            base_n = _norm(base_part)
            base_tokens = set(_tokens(base_part))
            mod_tokens = set(_tokens((inst or name) + ' ' + name))
            if base_n == inst or base_n == name:
                return 116
            if base_tokens and base_tokens.issubset(mod_tokens):
                return 110
    # Existing display is a short name contained in the mod title (e.g. Synyster Gates).
    if not natural_finish and entry['display_norm'] and ' - ' not in entry['display_raw']:
        dt = set(_tokens(entry['display_norm']))
        mt = set(_tokens(mod.get('name', '') + ' ' + mod.get('inst_name', '')))
        if len(dt) >= 2 and dt.issubset(mt) and len(dt) < len(mt):
            return 96
    # Compact folder or ID suffix matching.
    if mf['finish_compact'] and _compact(entry['display'].rsplit(' - ', 1)[-1]) == mf['finish_compact']:
        if natural_finish:
            base_c = _compact(inst or name)
            if base_c and base_c in entry['id_compact']:
                return 108
    for cand in (mf['inst_compact'], mf['name_compact']):
        if cand and cand == entry['folder_compact']:
            return 92
        if cand and ('mod' + cand) == entry['folder_compact']:
            return 90
    if mf['finish_compact'] and len(mf['finish_compact']) >= 4:
        if entry['id_compact'].endswith(mf['finish_compact']) and (mf['inst_compact'] or mf['name_compact']):
            base_c = mf['inst_compact'] or mf['name_compact']
            if base_c and base_c in entry['id_compact']:
                return 92
    # Rare token overlap, mainly for renamed packs such as Ringo's Ludwig Kit.
    stop = {
        'guitar', 'bass', 'drum', 'drums', 'set', 'kit', 'the', 'of', 'a', 'an',
        'and', 'les', 'paul', 'fender', 'gibson', 'stratocaster', 'edition', 'mod',
        'mods', 'ghwtde', 'instruments', 'instrument', 'guitar hero', 'world', 'tour',
        'definitive', 'custom', 'white', 'black', 'red', 'blue', 'gold', 'green',
    }
    mod_tokens = set(_tokens(' '.join([mod.get('name', ''), mod.get('inst_name', ''),
                                      mod.get('finish', ''), mod.get('finish_group', ''),
                                      mod.get('rel', '')])))
    overlap = {t for t in mod_tokens & entry['token_set'] if len(t) >= 5 and t not in stop}
    if len(overlap) >= 2:
        return 88
    return 0


def _match_mod(mod, library):
    best = None
    best_score = 0
    mf = _mod_comparison_fields(mod)
    for entry in library:
        score = _match_score(mod, entry, mf)
        if score > best_score:
            best_score = score
            best = entry
        elif score and score == best_score and best is not None:
            if entry['folder'].lower() < best['folder'].lower():
                best = entry
    if best is None or best_score < 88:
        return None
    return best


def _ini_in(folder):
    try:
        for name in os.listdir(folder):
            if name.lower() == 'instrument.ini':
                return os.path.join(folder, name)
    except OSError:
        pass
    raise ConvertError('instrument.ini not found')


def _find_instrument_inis(root):
    out = []
    for current, dirs, files in os.walk(root):
        dirs.sort(key=str.lower)
        for name in sorted(files, key=str.lower):
            if name.lower() == 'instrument.ini':
                out.append(os.path.join(current, name))
    return out


def _plan_folder(mod, library, used_folders, used_ids):
    base = mod.get('inst_name') or mod.get('name') or os.path.basename(mod.get('folder', ''))
    finish = mod.get('finish', '')
    if finish and not _is_internal_finish(finish) and finish.lower() not in base.lower():
        base = base + ' ' + finish
    slug = _slug(base, 'Instrument')
    prefix = KINDS[mod['kind']][0]
    for n in range(1, 1000):
        tail = slug if n == 1 else '%s_%d' % (slug, n)
        folder = 'GHWTDE_' + tail
        pack_id = '%s.GHWTDE.%s' % (prefix, tail)
        if folder.lower() not in used_folders and pack_id.lower() not in used_ids:
            used_folders.add(folder.lower())
            used_ids.add(pack_id.lower())
            return folder, pack_id
    raise ConvertError('could not make a unique pack name for ' + base)


def scan_mods(root, library_dir):
    root = os.path.abspath(root)
    library_dir = os.path.abspath(library_dir)
    if not os.path.isdir(root):
        return {'ok': False, 'error': 'Mod folder not found: ' + root, 'folder': root,
                'count': 0, 'counts': {}, 'mods': []}
    library = _load_library(library_dir)
    used_folders = {entry['folder'].lower() for entry in library}
    used_ids = {entry['id'].lower() for entry in library}
    entries = []
    first_by_hash = {}
    counts = {'ready': 0, 'installed': 0, 'duplicate': 0, 'unsupported': 0}
    for ini_path in _find_instrument_inis(root):
        rel_dir = os.path.relpath(os.path.dirname(ini_path), root).replace('\\', '/')
        entry = {
            'rel': rel_dir, 'folder': os.path.dirname(ini_path), 'ini': ini_path,
            'name': '', 'displayName': '', 'kind': '',
            'status': 'unsupported', 'existing': '', 'reason': '',
            'packFolder': '', 'packId': '', 'sourceHash': '',
        }
        try:
            mod = _load_mod(ini_path, root)
            entry.update({
                'rel': mod['rel'], 'folder': mod['folder'], 'name': mod['name'],
                'displayName': _display_name(mod), 'kind': mod['kind'],
                'mesh': mod['mesh'], 'texture': mod['tex'],
            })
            # Validate that this is a GHWTDE model/texture pair.
            parse_skin(mod['mesh'])
            parse_tex(mod['tex'])
            mod['source_hash'] = _source_hash(mod['mesh'], mod['tex'])
            entry['sourceHash'] = mod['source_hash']
            match = _match_mod(mod, library)
            if match:
                entry['status'] = 'installed'
                entry['existing'] = match['folder']
                entry['packFolder'] = match['folder']
                entry['packId'] = match['id']
            elif mod['source_hash'] and (mod['kind'], mod['source_hash']) in first_by_hash:
                first = first_by_hash[(mod['kind'], mod['source_hash'])]
                entry['reason'] = 'same model as ' + first['rel']
                if first['status'] == 'installed':
                    entry['status'] = 'installed'
                    entry['existing'] = first['existing']
                    entry['packFolder'] = first['packFolder']
                    entry['packId'] = first['packId']
                else:
                    entry['status'] = 'duplicate'
                    entry['packFolder'] = first['packFolder']
                    entry['packId'] = first['packId']
            else:
                folder, pack_id = _plan_folder(mod, library, used_folders, used_ids)
                entry['status'] = 'ready'
                entry['packFolder'] = folder
                entry['packId'] = pack_id
                if mod['source_hash']:
                    first_by_hash[(mod['kind'], mod['source_hash'])] = entry
        except Exception as exc:
            entry['status'] = 'unsupported'
            entry['reason'] = str(exc)
        counts[entry['status']] = counts.get(entry['status'], 0) + 1
        entries.append(entry)
    entries.sort(key=lambda e: (e['displayName'] or e['rel']).lower())
    for entry in entries:
        entry.pop('ini', None)
    return {
        'ok': True, 'folder': root, 'library': library_dir,
        'count': len(entries), 'counts': counts, 'mods': entries,
    }


# ---------------------------------------------------------------------------
# Pack building
# ---------------------------------------------------------------------------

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


def _alpha_fraction(image):
    if image is None:
        return 0.0
    alpha = image.getchannel('A')
    hist = alpha.histogram()
    total = sum(hist)
    if not total:
        return 0.0
    return sum(hist[:255]) / float(total)


def _build_parts_and_images(mod, skin, textures):
    data = skin['data']
    tex_map = {}
    for record in textures:
        if record['checksum'] not in tex_map:
            tex_map[record['checksum']] = record
    parts = []
    images = {}
    alpha_cache = {}
    for material in skin['materials']:
        meshes = [m for m in skin['meshes'] if m['material'] == material['checksum']]
        if not meshes:
            continue
        verts = []
        tris = []
        for mesh in meshes:
            mesh_verts, mesh_faces = _read_mesh(skin, mesh)
            base = len(verts)
            verts.extend(mesh_verts)
            tris.extend((base + a, base + b, base + c) for a, b, c in mesh_faces)
        if not verts or not tris:
            continue
        rec = _choose_texture(material, tex_map)
        image = None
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
            image = images[rec['index']]
        alpha = alpha_cache.get(rec['index'], 0.0) if rec is not None else 0.0
        blend = bool(material['blend_mode']) or (not (material['flags'] & 0x40) and alpha >= 0.10)
        parts.append({
            'material': material, 'verts': verts, 'tris': tris,
            'texture': rec, 'image': image, 'blend': blend,
        })
    if not parts:
        raise ConvertError('GHWTDE model has no drawable parts')

    coords = [v['co'] for part in parts for v in part['verts'] if v['co'] is not None]
    if not coords:
        raise ConvertError('GHWTDE model has no vertex positions')
    minx = min(c[0] for c in coords)
    maxx = max(c[0] for c in coords)
    miny = min(c[1] for c in coords)
    maxy = max(c[1] for c in coords)
    minz = min(c[2] for c in coords)
    maxz = max(c[2] for c in coords)
    width = maxx - minx
    if width < 1e-7:
        raise ConvertError('GHWTDE model has zero length')
    scale = TARGET_LENGTH[mod['kind']] / width
    cx = (minx + maxx) * 0.5
    cy = (miny + maxy) * 0.5
    cz = (minz + maxz) * 0.5

    # Unity axes used by the existing packs: X mirrored, Y up from source Z,
    # Z from source Y. Centre and scale the whole model.
    for part in parts:
        out_verts = []
        for v in part['verts']:
            co = v['co'] or (0.0, 0.0, 0.0)
            no = v['no']
            x = -(co[0] - cx) * scale
            y = (co[2] - cz) * scale
            z = -(co[1] - cy) * scale
            nx, ny, nz = -no[0], no[2], -no[1]
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            if length > 1e-8:
                nx, ny, nz = nx / length, ny / length, nz / length
            else:
                nx, ny, nz = 0.0, 1.0, 0.0
            u, vv = v['uv']
            out_verts.append((x, y, z, nx, ny, nz, u, vv))
        part['out_verts'] = out_verts
    return parts, images


def _pack_images_and_model(mod, skin, textures):
    """Build the SGTR model bytes and the PNG files it references."""
    parts, images = _build_parts_and_images(mod, skin, textures)
    texture_names = []
    texture_index = {}
    texture_files = []
    for part in parts:
        rec = part['texture']
        if rec is None:
            part['texture_index'] = 0xFFFFFFFF
            continue
        key = rec['index']
        if key not in texture_index:
            filename = 't%d.png' % key
            texture_index[key] = len(texture_names)
            texture_names.append(filename)
            texture_files.append((filename, images[key]))
        part['texture_index'] = texture_index[key]
    return _model_bytes(parts, texture_names), texture_files, len(parts), len(texture_names)


def _write_content(out_dir, model, texture_files):
    textures_dir = os.path.join(out_dir, 'textures')
    os.makedirs(textures_dir, exist_ok=True)
    for filename, image in texture_files:
        image.save(os.path.join(textures_dir, filename), optimize=True)
    with open(os.path.join(out_dir, 'model.bin'), 'wb') as handle:
        handle.write(model)


def _write_pack_content(out_dir, mod, skin, textures):
    model, texture_files, part_count, texture_count = _pack_images_and_model(mod, skin, textures)
    _write_content(out_dir, model, texture_files)
    return part_count, texture_count, len(model)


def _new_manifest(mod, entry, display):
    kind = mod['kind']
    prefix, id_key, name_key = KINDS[kind]
    carrier_id, carrier_name = CARRIERS[kind]
    tail = entry['packId'].split('.', 2)[-1] if '.' in entry['packId'] else entry['packId']
    group_source = mod.get('finish_group') or mod.get('inst_name') or mod.get('name') or 'GHWTDE'
    description = mod.get('description') or ('From GHWTDE mod: ' + mod['rel'])
    manifest = {
        'Name': display,
        'Version': '1.0.0',
        'Description': description,
        'Kind': 'Instrument',
        id_key: entry['packId'],
        name_key: tail,
        'DisplayName': display,
        'VariantGroup': '%s.GHWTDE.%s' % (prefix, _slug(group_source, 'Mods')),
        'VariantDisplayName': mod.get('finish_group') or 'GHWTDE mods',
        'AssetName': entry['packFolder'],
        'CarrierId': carrier_id,
        'CarrierName': carrier_name,
        'Source': 'GHWTDE:' + mod['rel'],
        'SourceHash': mod.get('source_hash', ''),
    }
    return manifest


def _convert_entry(mod, entry, library_dir, replace):
    skin = parse_skin(mod['mesh'])
    textures = parse_tex(mod['tex'])
    entry = dict(entry)
    entry['packFolder'] = entry.get('packFolder') or ''
    display = entry.get('displayName') or _display_name(mod)
    target = os.path.join(library_dir, entry['packFolder'])

    if entry['status'] == 'installed' and replace:
        if not os.path.isdir(target):
            raise ConvertError('installed pack folder not found: ' + entry['packFolder'])
        if not os.path.isfile(os.path.join(target, 'manifest.json')):
            raise ConvertError('installed pack has no manifest.json: ' + entry['packFolder'])
        model, texture_files, part_count, texture_count = _pack_images_and_model(mod, skin, textures)
        suffix = '%s_%d' % (entry['packFolder'], os.getpid())
        staging = os.path.join(library_dir, '.tmp_update_' + suffix)
        backup = os.path.join(library_dir, '.tmp_backup_' + suffix)
        model_final = os.path.join(target, 'model.bin')
        tex_final = os.path.join(target, 'textures')
        backup_model = os.path.join(backup, 'model.bin')
        backup_tex = os.path.join(backup, 'textures')
        try:
            for path in (staging, backup):
                if os.path.exists(path):
                    shutil.rmtree(path)
            os.makedirs(staging, exist_ok=True)
            os.makedirs(backup, exist_ok=True)
            _write_content(staging, model, texture_files)
            model_moved = False
            tex_moved = False
            new_tex = False
            new_model = False
            try:
                if os.path.isfile(model_final):
                    os.replace(model_final, backup_model)
                    model_moved = True
                if os.path.isdir(tex_final):
                    os.replace(tex_final, backup_tex)
                    tex_moved = True
                os.replace(os.path.join(staging, 'textures'), tex_final)
                new_tex = True
                os.replace(os.path.join(staging, 'model.bin'), model_final)
                new_model = True
            except Exception:
                if new_model and os.path.isfile(model_final):
                    try:
                        os.remove(model_final)
                    except OSError:
                        pass
                if new_tex and os.path.isdir(tex_final):
                    shutil.rmtree(tex_final, ignore_errors=True)
                if tex_moved and os.path.isdir(backup_tex):
                    os.replace(backup_tex, tex_final)
                if model_moved and os.path.isfile(backup_model):
                    os.replace(backup_model, model_final)
                raise
            shutil.rmtree(backup, ignore_errors=True)
            return 'updated', part_count, texture_count
        finally:
            if os.path.isdir(staging):
                shutil.rmtree(staging, ignore_errors=True)
            if os.path.isdir(backup) and not os.listdir(backup):
                shutil.rmtree(backup, ignore_errors=True)

    if os.path.exists(target):
        raise ConvertError('pack folder already exists: ' + entry['packFolder'])
    tmp = os.path.join(library_dir, '.tmp_%s_%d' % (entry['packFolder'], os.getpid()))
    try:
        if os.path.exists(tmp):
            shutil.rmtree(tmp)
        os.makedirs(tmp, exist_ok=True)
        count_parts, count_textures, _size = _write_pack_content(tmp, mod, skin, textures)
        manifest = _new_manifest(mod, entry, display)
        with open(os.path.join(tmp, 'manifest.json'), 'w', encoding='utf-8', newline='\n') as handle:
            json.dump(manifest, handle, indent=2, ensure_ascii=False)
            handle.write('\n')
        os.rename(tmp, target)
        return 'converted', count_parts, count_textures
    finally:
        if os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)


def _model_bytes(parts, texture_names):
    out = bytearray()
    out += b'SGTR' + struct.pack('<I', 1)
    out += struct.pack('<I', len(texture_names))
    for filename in texture_names:
        raw = filename.encode('utf-8')
        out += struct.pack('<I', len(raw)) + raw
    out += struct.pack('<I', len(parts))
    for index, part in enumerate(parts):
        name = ('Part%d' % index).encode('ascii')
        out += struct.pack('<I', len(name)) + name
        out += struct.pack('<I', part['texture_index'])
        out += struct.pack('<4f', 1.0, 1.0, 1.0, 1.0)
        out += struct.pack('<I', 1 if part['blend'] else 0)
        out += struct.pack('<II', len(part['out_verts']), len(part['tris']) * 3)
        for vert in part['out_verts']:
            out += struct.pack('<8f', *vert)
        for tri in part['tris']:
            out += struct.pack('<3I', *tri)
    return bytes(out)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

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
    print('%d instrument mod(s): %d ready, %d installed, %d duplicate, %d unsupported.' % (
        result['count'], counts.get('ready', 0), counts.get('installed', 0),
        counts.get('duplicate', 0), counts.get('unsupported', 0)))
    for mod in result['mods']:
        extra = ''
        if mod['status'] == 'installed':
            extra = ' -> ' + (mod.get('existing') or mod.get('packFolder') or '')
        elif mod.get('reason'):
            extra = ': ' + mod['reason']
        print('%-11s %-8s %s%s' % (mod['status'], mod['kind'], mod.get('displayName') or mod['rel'], extra))
    return 0


def cmd_convert(args):
    library_dir = os.path.abspath(args.library or DEFAULT_LIBRARY)
    result = scan_mods(args.convert, library_dir)
    if not result.get('ok'):
        print('error:', result.get('error', 'scan failed'))
        return 1
    os.makedirs(library_dir, exist_ok=True)
    print('GHWTDE mod folder:', result['folder'])
    print('instrument library:', library_dir)
    created = 0
    updated = 0
    skipped = 0
    failed = 0
    targets = set()
    for entry in result['mods']:
        label = entry.get('displayName') or entry.get('name') or entry['rel']
        status = entry['status']
        if status == 'unsupported':
            skipped += 1
            print('skipped %s: %s' % (label, entry.get('reason') or 'unsupported'))
            continue
        if status == 'duplicate':
            skipped += 1
            print('skipped %s: %s' % (label, entry.get('reason') or 'duplicate model'))
            continue
        if status == 'installed' and not args.replace:
            skipped += 1
            print('skipped %s: already installed (%s)' % (
                label, entry.get('existing') or entry.get('packFolder')))
            continue
        target_folder = entry['packFolder']
        if target_folder.lower() in targets:
            skipped += 1
            print('skipped %s: target pack already converted in this run' % label)
            continue
        try:
            root = os.path.abspath(args.convert)
            mod = _load_mod(_ini_in(entry['folder']), root)
            mod['source_hash'] = entry.get('sourceHash', '')
            action, part_count, tex_count = _convert_entry(mod, entry, library_dir, args.replace)
            targets.add(target_folder.lower())
            if action == 'updated':
                updated += 1
            else:
                created += 1
            print('%s %s -> %s (%d parts, %d textures)' % (
                action, label, target_folder, part_count, tex_count))
        except Exception as exc:
            failed += 1
            print('failed %s: %s' % (label, exc))
    print('found %d GHWTDE instrument mods.' % result['count'])
    print('converted %d new pack(s), updated %d, skipped %d, failed %d.' % (
        created, updated, skipped, failed))
    return 0 if failed == 0 else 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Convert GHWTDE instrument mods into Stage Tour instrument packs.')
    parser.add_argument('--scan', metavar='MODS_DIR', help='scan a GHWTDE DATA/MODS folder')
    parser.add_argument('--convert', metavar='MODS_DIR', help='convert GHWTDE mods from a DATA/MODS folder')
    parser.add_argument('--library', metavar='DIR', default=None,
                        help='instrument library folder (default: Mods/Instruments)')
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
