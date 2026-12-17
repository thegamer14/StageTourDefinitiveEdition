#!/usr/bin/env python3
"""Read Rock Band CON/LIVE/PIRS (STFS) song packages for the converter.

A .con package is an Xbox 360 STFS container.  It holds a songs.dta file,
one or more song folders with a .mid chart and a .mogg audio file, and
album art such as <song>_keep.png_xbox.  This module extracts the package,
reads songs.dta, turns each song into a temporary Clone Hero style folder,
and splits the MOGG channels into the stems that make_bank.py uses.
Encrypted Rock Band MOGGs (types 0x0B to 0x10) are decrypted by
mogg_crypto.py.  Rock Band 4 MOGGs (type 0x11) are not supported; use an
unencrypted .con, a Clone Hero/YARG song folder, or pass --stems with the
audio for the song.
"""
import os
import re
import shutil
import struct
import subprocess
import tempfile

import tool_paths

BLOCK = 0x1000
HASHES_PER_TABLE = 170
STFS_MAGICS = (b'CON ', b'LIVE', b'PIRS')
ALBUM_EXTS = ('.png', '.jpg', '.jpeg', '.webp')
STEM_NAMES = ('song', 'guitar', 'bass', 'drums', 'vocals', 'keys', 'crowd')
INSTRUMENT_KEYS = {
    'drum': 'drums',
    'drums': 'drums',
    'bass': 'bass',
    'guitar': 'guitar',
    'rhythm': 'guitar',
    'vocals': 'vocals',
    'vocal': 'vocals',
    'keys': 'keys',
    'keyboard': 'keys',
    'crowd': 'crowd',
    'backing': 'song',
    'song': 'song',
    'music': 'song',
}

# Rank thresholds from the Rock Band authoring guide, lowest rank for each
# difficulty tier 1 to 7.  Keys follow the instrument name in songs.dta.
RANK_TIERS = {
    'drum': (1, 133, 169, 208, 294, 349, 401),
    'drums': (1, 133, 169, 208, 294, 349, 401),
    'guitar': (1, 145, 194, 247, 301, 354, 406),
    'bass': (1, 166, 220, 259, 298, 349, 401),
    'vocals': (1, 139, 180, 220, 259, 298, 373),
    'vocal': (1, 139, 180, 220, 259, 298, 373),
    'keys': (1, 145, 194, 247, 301, 354, 406),
    'band': (1, 159, 219, 274, 328, 383, 454),
}


class StfsError(Exception):
    pass


def _u24le(data, pos):
    return data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16)


class StfsPackage:
    """Read files from an Xbox 360 STFS package (CON, LIVE or PIRS)."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.handle = open(self.path, 'rb')
        try:
            self._read_header()
        except Exception:
            self.handle.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, _kind, _value, _trace):
        self.close()

    def close(self):
        try:
            self.handle.close()
        except Exception:
            pass

    def _read_header(self):
        handle = self.handle
        handle.seek(0, os.SEEK_END)
        self.file_size = handle.tell()
        if self.file_size < 0x1000:
            raise StfsError('file is too small to be a .con package')
        handle.seek(0)
        self.magic = handle.read(4)
        if self.magic not in STFS_MAGICS:
            raise StfsError('not an Xbox 360 CON/LIVE/PIRS package')
        handle.seek(0x340)
        raw = handle.read(4)
        if len(raw) != 4:
            raise StfsError('STFS header is cut off')
        self.header_size = struct.unpack('>I', raw)[0]
        if self.header_size < 0x9000 or self.header_size > 0x200000:
            raise StfsError('unsupported STFS header size 0x%X' % self.header_size)
        self.first_table = (self.header_size + BLOCK - 1) & ~(BLOCK - 1)
        handle.seek(0x379)
        vd = handle.read(0x24)
        if len(vd) != 0x24 or vd[0] != 0x24:
            raise StfsError('unsupported STFS volume descriptor')
        self.flags = vd[2]
        self.read_only = bool(self.flags & 1)
        self.tables = 1 if self.read_only else 2
        self.file_table_count = struct.unpack('<H', vd[3:5])[0]
        self.file_table_block = _u24le(vd, 5)

    def _backing_block(self, block):
        base = HASHES_PER_TABLE
        backing = block
        for _ in range(3):
            backing += ((block + base) // base) * self.tables
            if block < base:
                break
            base *= HASHES_PER_TABLE
        return backing

    def block_offset(self, block):
        if block < 0 or block > 0xFFFFFF:
            raise StfsError('bad STFS block number %d' % block)
        return self.first_table + self._backing_block(block) * BLOCK

    def _read_block(self, block):
        offset = self.block_offset(block)
        if offset < 0 or offset >= self.file_size:
            raise StfsError('STFS block %d is outside the file' % block)
        self.handle.seek(offset)
        data = self.handle.read(BLOCK)
        if not data:
            raise StfsError('could not read STFS block %d' % block)
        if len(data) < BLOCK:
            data += b'\x00' * (BLOCK - len(data))
        return data

    def _hash_table_backing(self, block):
        group = block // HASHES_PER_TABLE
        first_data = group * HASHES_PER_TABLE
        return self._backing_block(first_data) - self.tables

    def _next_block(self, block, block_data=None):
        if block_data is None:
            block_data = self._read_block(block)
        import hashlib
        digest = hashlib.sha1(block_data).digest()
        table = self._hash_table_backing(block)
        slot = (block % HASHES_PER_TABLE) * 0x18
        fallback = None
        for copy in range(self.tables):
            offset = self.first_table + (table + copy) * BLOCK + slot
            if offset < 0 or offset + 0x18 > self.file_size:
                continue
            self.handle.seek(offset)
            entry = self.handle.read(0x18)
            if len(entry) != 0x18:
                continue
            if fallback is None and entry[:20] != b'\x00' * 20:
                fallback = entry
            if entry[:20] == digest:
                return int.from_bytes(entry[0x15:0x18], 'big')
        if fallback is not None:
            return int.from_bytes(fallback[0x15:0x18], 'big')
        raise StfsError('STFS hash entry is missing for block %d' % block)

    def _read_file_table(self):
        count = self.file_table_count or 1
        if count > 0x1000:
            raise StfsError('STFS file table is too large')
        raw = bytearray()
        block = self.file_table_block
        for index in range(count):
            data = self._read_block(block)
            raw += data
            if index + 1 < count:
                nxt = self._next_block(block, data)
                if nxt >= 0xFFFFFF or nxt == block:
                    nxt = block + 1
                block = nxt
        entries = []
        for index in range(len(raw) // 0x40):
            cur = bytes(raw[index * 0x40:(index + 1) * 0x40])
            if cur == b'\x00' * 0x40:
                break
            name_len_flags = cur[0x28]
            name_len = name_len_flags & 0x3F
            if name_len == 0:
                continue
            if name_len > 0x28:
                continue
            name = cur[:name_len].decode('latin1', 'replace')
            entries.append({
                'index': index,
                'name': name,
                'is_dir': bool(name_len_flags & 0x80),
                'contiguous': bool(name_len_flags & 0x40),
                'size': struct.unpack('>I', cur[0x34:0x38])[0],
                'start_block': _u24le(cur, 0x2F),
                'parent': struct.unpack('>H', cur[0x32:0x34])[0],
            })
        by_index = {entry['index']: entry for entry in entries}
        cache = {}

        def resolve_dir(index, seen=None):
            if index == 0xFFFF:
                return ''
            if index in cache:
                return cache[index]
            entry = by_index.get(index)
            if entry is None or not entry['is_dir']:
                return ''
            seen = set() if seen is None else seen
            if index in seen:
                return ''
            seen.add(index)
            parent = resolve_dir(entry['parent'], seen)
            path = (parent + '/' if parent else '') + entry['name']
            cache[index] = path
            return path

        files = {}
        for entry in entries:
            if entry['is_dir']:
                continue
            parent = resolve_dir(entry['parent'])
            rel = ((parent + '/') if parent else '') + entry['name']
            entry['path'] = rel.replace('\\', '/')
            files[entry['path']] = entry
        self.entries = entries
        return files

    def iter_file(self, entry):
        remaining = entry['size']
        block = entry['start_block']
        seen = set()
        while remaining > 0:
            if block in seen or block > 0xFFFFFF:
                raise StfsError('broken STFS block chain for ' + entry['path'])
            seen.add(block)
            data = self._read_block(block)
            take = min(BLOCK, remaining)
            yield data[:take]
            remaining -= take
            if remaining <= 0:
                break
            if entry.get('contiguous'):
                block += 1
            else:
                block = self._next_block(block, data)
                if block >= 0xFFFFFF:
                    raise StfsError('STFS block chain ends early for ' + entry['path'])

    def read_file(self, entry):
        return b''.join(self.iter_file(entry))

    def extract(self, out_dir, progress=None):
        """Extract every file below out_dir; return {lower rel path: local path}."""
        files = self._read_file_table()
        os.makedirs(out_dir, exist_ok=True)
        result = {}
        total = len(files)
        for number, (rel, entry) in enumerate(sorted(files.items()), 1):
            parts = [_safe_component(part) for part in rel.split('/') if part]
            if not parts:
                continue
            local = os.path.join(out_dir, *parts)
            os.makedirs(os.path.dirname(local), exist_ok=True)
            with open(local, 'wb') as handle:
                for chunk in self.iter_file(entry):
                    handle.write(chunk)
            result[rel.lower()] = local
            if progress:
                progress('extracted %d/%d %s' % (number, total, rel))
        return result


def _safe_component(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).rstrip(' .')
    if name in ('', '.', '..'):
        name = '_'
    return name


def is_stfs_file(path):
    try:
        with open(path, 'rb') as handle:
            return handle.read(4) in STFS_MAGICS
    except OSError:
        return False


def find_dta(folder):
    for rel in ('songs.dta', 'songs/songs.dta', 'gen/songs.dta'):
        direct = os.path.join(folder, *rel.split('/'))
        if os.path.isfile(direct):
            return direct
    candidates = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ('__MACOSX', '.git')]
        for name in names:
            if name.lower() == 'songs.dta':
                candidates.append(os.path.join(base, name))
    for path in candidates:
        rel = os.path.relpath(path, folder).replace('\\', '/')
        if rel.lower() == 'songs/songs.dta':
            return path
    return candidates[0] if candidates else None


def is_con_file(path):
    """True for a .con path or a file with STFS magic."""
    if not os.path.isfile(path):
        return False
    return path.lower().endswith('.con') or is_stfs_file(path)


def is_con_source(path):
    """True for a .con file or an extracted CON folder with songs.dta."""
    if os.path.isfile(path):
        return is_con_file(path)
    if os.path.isdir(path):
        return find_dta(path) is not None
    return False


def _scan_folder(folder):
    files = {}
    for base, _dirs, names in os.walk(folder):
        for name in names:
            full = os.path.join(base, name)
            rel = os.path.relpath(full, folder).replace('\\', '/')
            files[rel.lower()] = full
    return files


# ---------------------------------------------------------------- DTA reader

def _tokenize_dta(text):
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ' \t\r\n\ufeff':
            i += 1
            continue
        if ch == ';':
            while i < n and text[i] not in '\r\n':
                i += 1
            continue
        if ch == '#' and not text[text.rfind('\n', 0, i) + 1:i].strip():
            while i < n and text[i] not in '\r\n':
                i += 1
            continue
        if ch == '(' or ch == ')':
            tokens.append(ch)
            i += 1
            continue
        if ch == '"':
            i += 1
            out = []
            while i < n:
                c = text[i]
                if c == '\\' and i + 1 < n:
                    nxt = text[i + 1]
                    mapping = {'n': '\n', 'r': '\r', 't': '\t', '"': '"', '\\': '\\'}
                    out.append(mapping.get(nxt, nxt))
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                out.append(c)
                i += 1
            tokens.append(('str', ''.join(out)))
            continue
        if ch == "'":
            i += 1
            out = []
            while i < n and text[i] not in "'\r\n":
                out.append(text[i])
                i += 1
            if i < n and text[i] == "'":
                i += 1
            tokens.append(('str', ''.join(out)))
            continue
        start = i
        while i < n and text[i] not in ' \t\r\n();':
            i += 1
        atom = text[start:i]
        tokens.append(('atom', atom))
    return tokens


def parse_dta(text):
    """Parse Harmonix DTA text into nested Python lists/strings."""
    tokens = _tokenize_dta(text)
    pos = 0

    def parse_list():
        nonlocal pos
        pos += 1  # '('
        items = []
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == ')':
                pos += 1
                break
            if tok == '(':
                items.append(parse_list())
            elif isinstance(tok, tuple):
                items.append(tok[1])
                pos += 1
            else:
                pos += 1
        return items

    forms = []
    while pos < len(tokens):
        tok = tokens[pos]
        if tok == '(':
            forms.append(parse_list())
        else:
            pos += 1
    return forms


def _fields(node):
    """Map field name to the list of (key value...) forms inside a DTA node."""
    result = {}
    if not isinstance(node, list):
        return result
    for item in node[1:]:
        if isinstance(item, list) and item and isinstance(item[0], str):
            result.setdefault(item[0].lower(), []).append(item)
    return result


def _first_atom(field, default=None):
    if not field:
        return default
    for value in field[1:]:
        if not isinstance(value, list):
            return value
    return default


def _field_atom(fields, key, default=None):
    for field in fields.get(key, []):
        value = _first_atom(field)
        if value is not None:
            return value
    return default


def _ints_in(node):
    result = []
    if isinstance(node, list):
        for item in node:
            result.extend(_ints_in(item))
    else:
        try:
            result.append(int(float(str(node).strip())))
        except (TypeError, ValueError):
            pass
    return result


def _floats_in(node):
    result = []
    if isinstance(node, list):
        for item in node:
            result.extend(_floats_in(item))
    else:
        try:
            result.append(float(str(node).strip()))
        except (TypeError, ValueError):
            pass
    return result


def _find_song_node(form):
    for item in form[1:]:
        if isinstance(item, list) and item and isinstance(item[0], str) and item[0].lower() == 'song':
            return item
    return None


def _parse_tracks(song_fields, outer_fields):
    mapping = {}
    crowd = []

    def add_pairs(node):
        if isinstance(node, list):
            if node and isinstance(node[0], str) and node[0].lower() in INSTRUMENT_KEYS:
                key = INSTRUMENT_KEYS[node[0].lower()]
                channels = _ints_in(node[1:])
                if channels:
                    mapping.setdefault(key, []).extend(channels)
                return
            for child in node:
                if isinstance(child, list):
                    add_pairs(child)

    for fields in (song_fields, outer_fields):
        for field in fields.get('tracks', []):
            for value in field[1:]:
                add_pairs(value)
        for field in fields.get('crowd_channels', []):
            crowd.extend(_ints_in(field[1:]))
    for key in list(mapping):
        mapping[key] = sorted(set(mapping[key]))
    return mapping, sorted(set(crowd))


def _parse_rank(song_fields, outer_fields):
    ranks = {}

    def walk(node):
        if not isinstance(node, list):
            return
        if (len(node) >= 2 and isinstance(node[0], str)
                and node[0].lower() != 'rank'):
            vals = _floats_in(node[1:])
            if vals:
                ranks[node[0].lower()] = vals[0]
        for child in node:
            if isinstance(child, list):
                walk(child)

    for fields in (outer_fields, song_fields):
        for field in fields.get('rank', []):
            walk(field[1:])
    return ranks


def _rank_tier(instrument, value):
    if value is None or value <= 0:
        return None
    thresholds = RANK_TIERS.get(instrument.lower(), RANK_TIERS['guitar'])
    tier = 1
    for index, threshold in enumerate(thresholds):
        if value >= threshold:
            tier = index + 1
    return max(1, min(7, tier))


def parse_songs_dta(text):
    """Return one dict per song in a songs.dta document."""
    forms = parse_dta(text)
    songs = []

    def make_song(form):
        song_node = _find_song_node(form)
        if song_node is None:
            return None
        outer = _fields(form)
        inner = _fields(song_node)
        title = _field_atom(outer, 'name')
        base = _field_atom(inner, 'name')
        if not base:
            for field in inner.get('tracks', []):
                for value in field[1:]:
                    if isinstance(value, list) and value and str(value[0]).lower() == 'name':
                        base = _first_atom(value)
                        break
                if base:
                    break
        if not base:
            for field in inner.get('mogg_file', []) + inner.get('midi_file', []):
                value = _first_atom(field)
                if value:
                    value = str(value).replace('\\', '/')
                    stem, ext = os.path.splitext(value)
                    base = stem if ext.lower() in ('.mogg', '.ogg', '.mid', '.midi') else value
                    break
        if not base:
            base = 'songs/%s/%s' % (form[0], form[0])
        base = str(base).replace('\\', '/').strip('/')
        if not title:
            title = form[0].replace('_', ' ').title()
        artist = _field_atom(outer, 'artist') or _field_atom(inner, 'artist') or 'Unknown'
        album = _field_atom(outer, 'album_name') or _field_atom(inner, 'album_name') or title
        genre = _field_atom(outer, 'genre') or _field_atom(inner, 'genre') or 'rock'
        year = _field_atom(outer, 'year_released') or _field_atom(inner, 'year_released') or 0
        try:
            year = int(float(str(year)))
        except (TypeError, ValueError):
            year = 0
        preview = []
        for fields in (outer, inner):
            for field in fields.get('preview', []):
                vals = _ints_in(field[1:])
                if len(vals) >= 2:
                    preview = vals[:2]
                    break
            if not preview:
                start = _field_atom(fields, 'preview_start_time')
                end = _field_atom(fields, 'preview_end_time')
                try:
                    if start is not None and end is not None:
                        preview = [int(float(str(start))), int(float(str(end)))]
                except (TypeError, ValueError):
                    preview = []
            if preview:
                break
        song_length = _field_atom(outer, 'song_length') or _field_atom(inner, 'song_length') or 0
        try:
            song_length = int(float(str(song_length)))
        except (TypeError, ValueError):
            song_length = 0
        album_track = _field_atom(outer, 'album_track_number') or _field_atom(inner, 'album_track_number') or 1
        try:
            album_track = int(float(str(album_track)))
        except (TypeError, ValueError):
            album_track = 1
        vocal_gender = (_field_atom(outer, 'vocal_gender') or _field_atom(inner, 'vocal_gender') or '').strip().lower()
        vocal_gender = 'Female' if vocal_gender == 'female' else 'Male'
        charter = (_field_atom(outer, 'charter') or _field_atom(outer, 'author')
                   or _field_atom(inner, 'charter') or _field_atom(inner, 'author') or 'Unknown')
        tracks, crowd = _parse_tracks(inner, outer)
        ranks = _parse_rank(inner, outer)
        midi_file = None
        for fields in (inner, outer):
            val = _field_atom(fields, 'midi_file') or _field_atom(fields, 'midi')
            if val:
                midi_file = str(val).replace('\\', '/').strip('/')
                break
        mogg_file = None
        for fields in (inner, outer):
            val = _field_atom(fields, 'mogg_file') or _field_atom(fields, 'mogg')
            if val:
                mogg_file = str(val).replace('\\', '/').strip('/')
                break
        vols = []
        for fields in (inner, outer):
            for field in fields.get('vols', []):
                vals = _floats_in(field[1:])
                if vals:
                    vols = vals
                    break
            if vols:
                break
        return {
            'id': str(form[0] or 'song'),
            'name': str(title),
            'artist': str(artist),
            'album_name': str(album),
            'genre': str(genre),
            'year': year,
            'song_length': song_length,
            'preview': preview,
            'album_track': album_track,
            'vocal_gender': vocal_gender,
            'charter': str(charter),
            'base': base,
            'midi_file': midi_file,
            'mogg_file': mogg_file,
            'tracks': tracks,
            'crowd': crowd,
            'vols': vols,
            'ranks': ranks,
        }

    for form in forms:
        if not isinstance(form, list) or not form or not isinstance(form[0], str):
            continue
        song = make_song(form)
        if song:
            songs.append(song)
    if not songs:
        # Some packs nest the song forms below one wrapper list.
        def walk(node):
            for item in node:
                if isinstance(item, list):
                    if item and isinstance(item[0], str):
                        song = make_song(item)
                        if song:
                            songs.append(song)
                            continue
                    walk(item)
        walk(forms)
    return songs


def _read_text_file(path):
    with open(path, 'rb') as handle:
        raw = handle.read()
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('latin1', 'replace')


# ---------------------------------------------------------------- file lookup

def _find_file(files, rel, folder_hint=None):
    if not rel:
        return None
    rel = str(rel).replace('\\', '/').lstrip('/').lower()
    if rel in files:
        return files[rel]
    # Case-insensitive is already handled by lower keys; try without a leading folder.
    base = rel.rsplit('/', 1)[-1]
    matches = [path for key, path in files.items() if key.rsplit('/', 1)[-1] == base]
    if folder_hint:
        hint = folder_hint.lower().strip('/') + '/'
        in_folder = [path for key, path in files.items()
                     if key.startswith(hint) and key.rsplit('/', 1)[-1] == base]
        if in_folder:
            return sorted(in_folder)[0]
    if len(matches) == 1:
        return matches[0]
    return sorted(matches)[0] if matches else None


def _find_album(files, song):
    base = song['base'].strip('/')
    directory, sub = base.rsplit('/', 1) if '/' in base else ('', base)
    candidates = [
        base + '_keep.png_xbox',
        base + '.png_xbox',
        base + '_keep.png_ps3',
        base + '.png_ps3',
        base + '_keep.png',
        base + '.png',
        base + '.jpg',
        base + '.jpeg',
        base + '.webp',
        (directory + '/gen/' if directory else 'gen/') + sub + '_keep.png_xbox',
        (directory + '/gen/' if directory else 'gen/') + sub + '.png_xbox',
        (directory + '/gen/' if directory else 'gen/') + sub + '_keep.png',
        (directory + '/gen/' if directory else 'gen/') + sub + '.png',
    ]
    for candidate in candidates:
        path = _find_file(files, candidate, directory)
        if path and _looks_like_image(path):
            return path
    # Look for any album art in the song folder, preferring a _keep image.
    prefix = (directory + '/').lower() if directory else ''
    found = []
    for key, path in files.items():
        if prefix and not key.startswith(prefix):
            continue
        name = key.rsplit('/', 1)[-1]
        if name.endswith(('.png', '.jpg', '.jpeg', '.webp', '.png_xbox', '.png_ps3')):
            if 'gen/' in key or name.startswith(sub.lower()):
                found.append((0 if '_keep' in name else 1, key, path))
    for _rank, _key, path in sorted(found):
        if _looks_like_image(path):
            return path
    return None


def _looks_like_image(path):
    try:
        import hmx_image
        if hmx_image.is_hmx_file(path):
            return True
    except ImportError:
        pass
    try:
        from PIL import Image
        try:
            with Image.open(path) as image:
                image.verify()
            return True
        except Exception:
            return False
    except ImportError:
        pass
    try:
        with open(path, 'rb') as handle:
            head = handle.read(12)
        if head[:8] == b'\x89PNG\r\n\x1a\n' or head[:2] == b'\xff\xd8':
            return True
        return head[:4] == b'RIFF' and head[8:12] == b'WEBP'
    except OSError:
        return False


def _write_song_ini(path, song):
    ranks = song.get('ranks') or {}
    lines = ['[song]']
    def add(key, value):
        if value is None or value == '':
            return
        lines.append('%s = %s' % (key, value))
    add('name', song['name'])
    add('artist', song['artist'])
    add('album', song['album_name'])
    add('genre', song['genre'])
    add('year', song['year'])
    add('charter', song['charter'])
    add('album_track', song['album_track'])
    add('vocal_gender', song['vocal_gender'])
    if song['preview'] and len(song['preview']) >= 2:
        start, end = song['preview'][:2]
        add('preview_start_time', start)
        add('preview_end_time', end)
    if song['song_length']:
        add('song_length', song['song_length'])
    tiers = {}
    for key in ('guitar', 'bass', 'drum', 'drums', 'vocals', 'keys', 'band'):
        value = ranks.get(key)
        if value is not None:
            tiers[key] = _rank_tier(key, value)
    guitar = tiers.get('guitar')
    bass = tiers.get('bass')
    drums = tiers.get('drums', tiers.get('drum'))
    vocals = tiers.get('vocals')
    keys = tiers.get('keys')
    band = tiers.get('band')
    present = [v for v in (guitar, bass, drums, vocals, keys) if v]
    if band is None and present:
        band = max(present)
    add('diff_guitar', guitar)
    add('diff_bass', bass)
    add('diff_drums', drums)
    add('diff_drums_real', drums)
    add('diff_vocals', vocals)
    add('diff_keys', keys)
    add('diff_band', band)
    with open(path, 'w', encoding='utf-8', newline='\r\n') as handle:
        handle.write('\n'.join(lines) + '\n')


# ---------------------------------------------------------------- MOGG audio

def _mogg_ogg_path(mogg_path, work_dir, log=print):
    """Return (ogg_path, temporary) for a plain, 0x0A or encrypted MOGG."""
    import mogg_crypto
    with open(mogg_path, 'rb') as handle:
        head = handle.read(32)
    if head[:4] == b'OggS':
        return os.path.abspath(mogg_path), False
    version = mogg_crypto.mogg_version(head)
    if version == 0x0A:
        offset = struct.unpack('<I', head[4:8])[0] if len(head) >= 8 else -1
        with open(mogg_path, 'rb') as handle:
            handle.seek(offset)
            if handle.read(4) != b'OggS':
                raise SystemExit('MOGG header points to no Ogg stream: ' + mogg_path)
        ogg_path = os.path.join(work_dir, '_mogg.ogg')
        with open(mogg_path, 'rb') as src, open(ogg_path, 'wb') as dst:
            src.seek(offset)
            shutil.copyfileobj(src, dst, 1024 * 1024)
        return ogg_path, True
    if version in mogg_crypto.MOGG_VERSIONS:
        log('MOGG audio: encrypted type 0x%02X, decrypting' % version)
        ogg_path = os.path.join(work_dir, '_mogg.ogg')
        try:
            mogg_crypto.decrypt_mogg_file(mogg_path, ogg_path)
        except mogg_crypto.MoggError as exc:
            raise SystemExit(
                'could not decrypt the Rock Band MOGG audio (type 0x%02X): %s'
                % (version, exc))
        return ogg_path, True
    if version == 0x11:
        raise SystemExit(
            'the .con has a Rock Band 4 MOGG audio file (type 0x11). '
            'The converter supports encrypted MOGG types 0x0B to 0x10, not 0x11. '
            'Use an unencrypted .con, a Clone Hero/YARG song folder, or pass '
            '--stems <folder> with the audio.')
    raise SystemExit('unrecognized audio file in the .con (expected a Rock Band MOGG): ' + mogg_path)


def _ogg_channels(path):
    with open(path, 'rb') as handle:
        head = handle.read(65536)
    marker = b'\x01vorbis'
    pos = head.find(marker)
    if pos < 0 or pos + 16 > len(head):
        raise SystemExit('could not read the Ogg Vorbis header in ' + path)
    channels = head[pos + 11]
    rate = struct.unpack('<I', head[pos + 12:pos + 16])[0]
    if not 1 <= channels <= 255:
        raise SystemExit('unsupported channel count in ' + path + ': ' + str(channels))
    return channels, rate


def _ffmpeg_filter(indices, vols):
    labels = []
    chain = []
    for number, index in enumerate(indices):
        gain = vols[index] if index < len(vols) else 0.0
        part = '[0:a]pan=mono|c0=c%d' % index
        if abs(gain) > 0.001:
            part += ',volume=%.3fdB' % gain
        part += '[a%d]' % number
        chain.append(part)
        labels.append('[a%d]' % number)
    if len(labels) == 1:
        return chain[0].replace('[a0]', '[out]')
    # Average the channels into one mono stem.  Summing a stereo pair at
    # full scale would add 6 dB and clip.  amix normalize=1 scales each
    # branch by 1 / number of inputs.
    graph = ';'.join(chain) + ';' + ''.join(labels)
    graph += ('amix=inputs=%d:duration=longest:dropout_transition=0:normalize=1[out]'
              % len(labels))
    return graph


def _decode_stem(ffmpeg, ogg_path, indices, vols, out_path):
    graph = _ffmpeg_filter(indices, vols)
    cmd = [ffmpeg, '-y', '-v', 'error', '-i', ogg_path,
           '-filter_complex', graph, '-map', '[out]',
           '-ar', '44100', '-ac', '1', '-c:a', 'pcm_s16le', out_path]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        detail = result.stderr.decode('utf-8', 'replace').strip().splitlines()
        tail = detail[-1] if detail else 'ffmpeg failed'
        raise SystemExit('could not decode the MOGG audio: ' + tail)


def _decode_full_mix(ffmpeg, ogg_path, out_path):
    cmd = [ffmpeg, '-y', '-v', 'error', '-i', ogg_path,
           '-ar', '44100', '-ac', '1', '-c:a', 'pcm_s16le', out_path]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        detail = result.stderr.decode('utf-8', 'replace').strip().splitlines()
        tail = detail[-1] if detail else 'ffmpeg failed'
        raise SystemExit('could not decode the MOGG audio: ' + tail)


def decode_mogg(mogg_path, song, song_dir, log=print):
    """Split one MOGG file into stem WAV files inside song_dir."""
    ffmpeg = tool_paths.ffmpeg_path()
    ogg_path, temporary = _mogg_ogg_path(mogg_path, song_dir, log=log)
    try:
        channels, rate = _ogg_channels(ogg_path)
        log('MOGG audio: %d channel(s), %d Hz' % (channels, rate))
        tracks = song.get('tracks') or {}
        crowd = song.get('crowd') or []
        vols = song.get('vols') or []
        assigned = set()
        for indices in list(tracks.values()) + [crowd]:
            for index in indices:
                if 0 <= index < channels:
                    assigned.add(index)
        valid_tracks = {}
        for name, indices in tracks.items():
            chosen = [i for i in indices if 0 <= i < channels]
            if chosen:
                valid_tracks[name] = chosen
        valid_crowd = [i for i in crowd if 0 <= i < channels]
        if valid_tracks or valid_crowd:
            for name in STEM_NAMES:
                indices = valid_tracks.get(name)
                if name == 'crowd':
                    indices = valid_crowd or indices
                if name == 'song':
                    backing = list(indices or [])
                    for index in range(channels):
                        if index not in assigned and index not in backing:
                            backing.append(index)
                    indices = backing
                if not indices:
                    continue
                out_path = os.path.join(song_dir, name + '.wav')
                _decode_stem(ffmpeg, ogg_path, indices, vols, out_path)
                log('%s: channels %s -> %s' % (name, ','.join(str(i) for i in indices),
                                               os.path.basename(out_path)))
        else:
            # No track table: use the whole file as the full mix.
            out_path = os.path.join(song_dir, 'song.wav')
            _decode_full_mix(ffmpeg, ogg_path, out_path)
            log('no track map in songs.dta; using the full MOGG mix')
    finally:
        if temporary:
            try:
                os.remove(ogg_path)
            except OSError:
                pass


# ---------------------------------------------------------------- prepare songs

def _copy_album(source, song_dir):
    ext = os.path.splitext(source)[1].lower()
    if ext in ('.png_xbox', '.png_ps3'):
        import hmx_image
        dest = os.path.join(song_dir, 'album.png')
        try:
            hmx_image.decode_to_png(source, dest)
            return dest
        except (OSError, ValueError):
            return None
    if ext not in ALBUM_EXTS:
        ext = '.png'
    dest = os.path.join(song_dir, 'album' + ext)
    shutil.copyfile(source, dest)
    return dest


def _copy_chart(source, song_dir):
    dest = os.path.join(song_dir, 'notes.mid')
    shutil.copyfile(source, dest)
    return dest


def _find_midi(files, song):
    directory = song['base'].rsplit('/', 1)[0] if '/' in song['base'] else ''
    sub = song['base'].rsplit('/', 1)[-1]
    candidates = []
    if song.get('midi_file'):
        candidates.append(song['midi_file'])
    candidates += [song['base'] + '.mid', song['base'] + '.midi']
    for candidate in candidates:
        path = _find_file(files, candidate, directory)
        if path:
            return path
    prefix = (directory + '/').lower() if directory else ''
    found = []
    for key, path in files.items():
        if prefix and not key.startswith(prefix):
            continue
        if key.endswith(('.mid', '.midi')):
            name = key.rsplit('/', 1)[-1]
            if 'preview' in name:
                continue
            found.append((0 if sub.lower() in name else 1, key, path))
    if found:
        return sorted(found)[0][2]
    # Last resort: if the package holds exactly one chart, use it.
    all_midi = [key for key in files
                if key.endswith(('.mid', '.midi')) and 'preview' not in key.rsplit('/', 1)[-1]]
    if len(all_midi) == 1:
        return files[all_midi[0]]
    return None


def _find_mogg(files, song):
    directory = song['base'].rsplit('/', 1)[0] if '/' in song['base'] else ''
    sub = song['base'].rsplit('/', 1)[-1]
    candidates = []
    if song.get('mogg_file'):
        candidates.append(song['mogg_file'])
    candidates += [song['base'] + '.mogg', song['base'] + '.ogg']
    for candidate in candidates:
        path = _find_file(files, candidate, directory)
        if path:
            return path
    prefix = (directory + '/').lower() if directory else ''
    found = []
    for key, path in files.items():
        if prefix and not key.startswith(prefix):
            continue
        name = key.rsplit('/', 1)[-1]
        if key.endswith(('.mogg', '.ogg')) and '_prev' not in name and 'preview' not in name:
            found.append((0 if name in (sub.lower() + '.mogg', sub.lower() + '.ogg') else 1, key, path))
    if found:
        return sorted(found)[0][2]
    all_mogg = [key for key in files
                if key.endswith(('.mogg', '.ogg')) and '_prev' not in key
                and 'preview' not in key.rsplit('/', 1)[-1]]
    if len(all_mogg) == 1:
        return files[all_mogg[0]]
    return None


def prepare_source(path, work_root, stems_override=None, midi_override=None,
                   album_override=None, log=print):
    """Extract one .con (or ex-CON folder) into ready-to-import song folders."""
    path = os.path.abspath(path)
    os.makedirs(work_root, exist_ok=True)
    if os.path.isdir(path):
        files = _scan_folder(path)
        dta_path = find_dta(path)
        if not dta_path:
            raise SystemExit('songs.dta not found in ' + path)
        dta_key = os.path.relpath(dta_path, path).replace('\\', '/').lower()
        log('Rock Band folder:', path)
    else:
        extract_dir = os.path.join(work_root, 'extracted')
        if os.path.isdir(extract_dir):
            shutil.rmtree(extract_dir, ignore_errors=True)
        log('== reading .con package:', os.path.basename(path))
        try:
            with StfsPackage(path) as package:
                files = package.extract(extract_dir)
        except StfsError as exc:
            raise SystemExit('could not read the .con package: ' + str(exc))
        dta_key = None
        for key in files:
            if key.endswith('songs.dta'):
                if dta_key is None or key == 'songs/songs.dta':
                    dta_key = key
        if dta_key is None:
            raise SystemExit('songs.dta not found in the .con package (is this a Rock Band .con?)')
    songs = parse_songs_dta(_read_text_file(files[dta_key]))
    if not songs:
        raise SystemExit('no songs found in songs.dta in ' + path)
    if len(songs) > 1 and (stems_override or midi_override or album_override):
        raise SystemExit('--midi, --album and --stems work only when the .con has one song')
    log('songs.dta: %d song%s' % (len(songs), '' if len(songs) == 1 else 's'))
    prepared = []
    songs_root = os.path.join(work_root, 'songs')
    if os.path.isdir(songs_root):
        shutil.rmtree(songs_root, ignore_errors=True)
    for number, song in enumerate(songs, 1):
        slug = re.sub(r'[^A-Za-z0-9_.-]+', '_', song['id']).strip('._') or ('song%d' % number)
        song_dir = os.path.join(songs_root, '%02d_%s' % (number, slug))
        os.makedirs(song_dir, exist_ok=True)
        log('song %d/%d: %s - %s' % (number, len(songs), song['name'], song['artist']))
        if midi_override:
            midi_path = os.path.abspath(midi_override)
            if not os.path.isfile(midi_path):
                raise SystemExit('chart file not found: ' + midi_path)
        else:
            midi_path = _find_midi(files, song)
            if not midi_path:
                raise SystemExit('chart .mid not found in the .con for ' + song['name'])
        _copy_chart(midi_path, song_dir)
        if album_override:
            album_path = os.path.abspath(album_override)
            if not os.path.isfile(album_path):
                raise SystemExit('album art not found: ' + album_path)
            if not _copy_album(album_path, song_dir):
                log('could not decode album art: ' + album_path)
        else:
            album_path = _find_album(files, song)
            if album_path and not _copy_album(album_path, song_dir):
                log('could not decode album art: ' + os.path.basename(album_path))
        if stems_override:
            stems_dir = os.path.abspath(stems_override)
            if not os.path.isdir(stems_dir):
                raise SystemExit('audio folder not found: ' + stems_dir)
            log('audio: using stems folder', stems_dir)
        else:
            mogg_path = _find_mogg(files, song)
            if not mogg_path:
                raise SystemExit('audio .mogg not found in the .con for ' + song['name'])
            decode_mogg(mogg_path, song, song_dir, log=log)
        _write_song_ini(os.path.join(song_dir, 'song.ini'), song)
        prepared.append({
            'folder': song_dir,
            'id': slug,
            'name': song['name'],
            'artist': song['artist'],
        })
    return prepared


def _main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        description='Extract a Rock Band .con package into ready-to-import song folders.')
    parser.add_argument('source', help='Rock Band .con file or extracted folder with songs.dta')
    parser.add_argument('--work', default=None,
                        help='output folder (default: system temp/stagetour_con)')
    parser.add_argument('--stems', default=None,
                        help='audio folder override for a single-song .con')
    parser.add_argument('--midi', '--chart', dest='midi', default=None,
                        help='chart file override for a single-song .con')
    parser.add_argument('--album', default=None,
                        help='album art override for a single-song .con')
    args = parser.parse_args(argv)
    source = os.path.abspath(args.source)
    if not os.path.isdir(source) and not is_con_file(source):
        parser.error('song folder or .con file not found: ' + source)
    work = (os.path.abspath(args.work) if args.work
            else os.path.join(tempfile.gettempdir(), 'stagetour_con'))
    prepared = prepare_source(
        source, work,
        stems_override=os.path.abspath(args.stems) if args.stems else None,
        midi_override=os.path.abspath(args.midi) if args.midi else None,
        album_override=os.path.abspath(args.album) if args.album else None)
    for item in prepared:
        print('prepared: %s - %s -> %s' % (item['name'], item['artist'], item['folder']))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
