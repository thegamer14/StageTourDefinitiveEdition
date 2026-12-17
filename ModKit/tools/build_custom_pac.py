#!/usr/bin/env python3
"""Build Mods/songs_custom.pac: a valid STAGE TOUR package with custom tracks.

The output keeps the 128-song table layout. Custom tracks replace hidden
tutorial rows in the manifest and table. The manifest, table rows, encrypted
charts and encrypted audio banks all match, so the game loads the package
through its normal loader with no decrypt hook and no node patch.

One package holds several custom tracks:

- Adding a track picks the next free hidden tutorial row.
- Converting the same Name and Artist again replaces that track in place.
- --host picks a specific row. --fresh starts a new package from the base pac.
- Every rebuild compacts the song data, so old and replaced tracks do not
  waste space.
- Tracks can be listed, removed and imported from other package files. Other
  packages are usually single-track packages from older versions.

The manifest plaintext stays 663761 bytes (trailing spaces), so the manifest
cipher stays 663776 bytes and the song table stays at 0xA210C.

Usage: python build_custom_pac.py [--pac PATH] [--out PATH] [--chart PATH]
                                  [--audio PATH] [--manifest PATH] [--meta PATH]
                                  [--host ID] [--fresh] [--data-dir DIR]
"""
import argparse
import base64
import copy
import hashlib
import json
import os
import shutil
import struct
import sys

if not getattr(sys, 'frozen', False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pac_crypto as pc
import tool_paths

ROOT = tool_paths.root_dir()
DEFAULT_PAC = os.path.join(ROOT, 'StageTour_Data', 'StreamingAssets', 'songs.pac')
TABLE = 0xA210C
MANIFEST_AT = 44
MANIFEST_CIPHER = 663776
MANIFEST_PLAIN = 663761
HOST = 'tut_D_B_1-Single_Pads'
ROW_FIELDS = 72
COPY_CHUNK = 8 << 20

DIFF_KEYS = ('LeadGuitar', 'RhythmGuitar', 'Drums', 'ProDrums', 'Vocals',
             'FourLanePad', 'FiveLanePad')
DEFAULT_SHAPES = {
    'LeadGuitar': {'Expert': {'Rating': 0, 'Density': 0, 'Peak': 0,
                              'Strumming': 0, 'Tapping': 0, 'Chording': 0}},
    'RhythmGuitar': {'Expert': {'Rating': 0, 'Density': 0, 'Peak': 0,
                                'Strumming': 0, 'Tapping': 0, 'Chording': 0}},
    'Drums': {'Expert': {'Rating': 0, 'Density': 0, 'Peak': 0, 'Beat': 0,
                         'Fills': 0, 'Kicks': 0}},
    'ProDrums': {'Expert': {'Rating': 0, 'Density': 0, 'Peak': 0, 'Beat': 0,
                            'Fills': 0, 'Kicks': 0}},
    'Vocals': {'Rating': 0, 'Density': 0, 'Peak': 0, 'Pitch': 0,
               'Breath': 0, 'Talkie': 0},
    'FourLanePad': {'Expert': {'Rating': 0, 'Density': 0, 'Peak': 0,
                               'Sustains': 0, 'Chords': 0, 'Rhythms': 0}},
    'FiveLanePad': {'Expert': {'Rating': 0, 'Density': 0, 'Peak': 0,
                               'Sustains': 0, 'Chords': 0, 'Rhythms': 0}},
}


def align(value, step=16):
    return (value + step - 1) // step * step


def default_data_dir():
    """Template folder shipped with the tools or the exe, else the analysis dump."""
    return tool_paths.data_dir()


def default_meta():
    return {
        'song': {
            'Name': 'The Search',
            'Artist': 'NF',
            'Album': 'The Search',
            'Genre': ['Hip Hop', 'Rap Rock'],
            'Year': 2019,
            'AlbumTrack': 1,
            'SongLength': 205953,
            'BPM': 120,
            'Cover': False,
            'VocalGender': 'Male',
        },
        'chart': {
            'Author': ['Harmonix', 'Rhythm Authors'],
            'PreviewStart': 40000,
            'PreviewEnd': 70000,
            'AudioStart': 10000,
        },
        'difficulty': {
            'Band': 8,
            'LeadGuitar': 3.0,
            'RhythmGuitar': 3.0,
            'Drums': 5.0,
            'ProDrums': 5.0,
            'Vocals': 8.0,
            'FourLanePad': None,
            'FiveLanePad': None,
        },
    }


def parse_table(raw):
    """Parse song table bytes. Return (count, rows, entries)."""
    count = struct.unpack_from('<I', raw, 0)[0]
    off = 4
    rows = []
    entries = []
    for _ in range(count):
        start = off
        n = raw[off]
        off += 1
        song_id = raw[off:off + n].decode('utf-8')
        off += n
        fields = off
        off += ROW_FIELDS
        rows.append({'id': song_id, 'fields': fields, 'end': off})
        entries.append((TABLE + start, song_id, TABLE + fields))
    if off != len(raw):
        raise SystemExit('table size mismatch: %d vs %d' % (off, len(raw)))
    return count, rows, entries


def read_table(path):
    with open(path, 'rb') as f:
        f.seek(TABLE)
        raw = f.read(4)
        if len(raw) != 4:
            raise SystemExit('package is too short for a song table: ' + path)
        count = struct.unpack('<I', raw)[0]
        for _ in range(count):
            b = f.read(1)
            if len(b) != 1:
                raise SystemExit('song table is cut off: ' + path)
            raw += b + f.read(b[0] + ROW_FIELDS)
        end = f.tell()
    count2, rows, entries = parse_table(raw)
    return count2, raw, entries, end, rows


def fill_difficulty(block, target):
    """Use the template key shape, but set every numeric value to the rating."""
    if isinstance(target, float) and target.is_integer():
        target = int(target)
    levels = [block.get(level) for level in ('Expert', 'Hard', 'Medium', 'Easy')]
    if any(isinstance(entry, dict) for entry in levels):
        for entry in levels:
            if isinstance(entry, dict):
                for name, value in list(entry.items()):
                    if isinstance(value, (int, float)):
                        entry[name] = target
    else:
        for name, value in list(block.items()):
            if isinstance(value, (int, float)):
                block[name] = target
    return block


def build_difficulty(manifest_obj, ratings):
    """Build the manifest Difficulty block from one rating per instrument."""
    muse = manifest_obj['Songs'].get('muse_starlight')
    template = copy.deepcopy((muse or {}).get('Difficulty') or {})
    result = {'Band': int(round(float(ratings.get('Band') or 0)))}
    for key in DIFF_KEYS:
        value = ratings.get(key)
        if value is None:
            result[key] = {}
            continue
        block = template.get(key) or DEFAULT_SHAPES[key]
        result[key] = fill_difficulty(copy.deepcopy(block), float(value))
    return result


def make_host_entry(manifest_obj, base_entry, chart_md5, audio_md5, file_size,
                    meta=None):
    m = meta or default_meta()
    song = m.get('song') or {}
    chart = m.get('chart') or {}
    e = copy.deepcopy(base_entry)
    e['Song'] = {
        'Name': song.get('Name', 'The Search'),
        'Artist': song.get('Artist', 'NF'),
        'Album': song.get('Album') or song.get('Name', 'The Search'),
        'Genre': song.get('Genre', []),
        'Year': int(song.get('Year', 0) or 0),
        'AlbumTrack': int(song.get('AlbumTrack', 1) or 1),
        'SongLength': int(song.get('SongLength', 0) or 0),
        'BPM': int(song.get('BPM', 0) or 0),
        'Cover': bool(song.get('Cover', False)),
        'VocalGender': song.get('VocalGender', 'Male'),
    }
    e['Chart'] = {
        'Author': chart.get('Author', 'Unknown'),
        'PreviewStart': int(chart.get('PreviewStart', 40000)),
        'PreviewEnd': int(chart.get('PreviewEnd', 70000)),
        'AudioStart': int(chart.get('AudioStart', 0)),
        'FileSize': file_size,
        'ChartHash': base64.b64encode(chart_md5).decode('ascii'),
        'AudioHash': base64.b64encode(audio_md5).decode('ascii'),
        'Hidden': False,
    }
    e['Credits'] = {}
    e['Difficulty'] = build_difficulty(manifest_obj, m.get('difficulty') or {})
    return e


def read_idhashes(data_dir):
    result = {}
    path = os.path.join(data_dir, 'idhashes.txt')
    if not os.path.isfile(path):
        raise SystemExit('id hash list not found: ' + path)
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            parts = line.split()
            if len(parts) == 2:
                try:
                    result[parts[0]] = bytes.fromhex(parts[1])
                except ValueError:
                    pass
    return result


def load_template(manifest_path):
    if not os.path.isfile(manifest_path):
        raise SystemExit('manifest template not found: ' + manifest_path)
    with open(manifest_path, 'rb') as handle:
        raw = handle.read()
    if len(raw) != MANIFEST_PLAIN:
        raise SystemExit('manifest plaintext must be %d bytes, got %d' %
                         (MANIFEST_PLAIN, len(raw)))
    return raw, json.loads(raw.decode('utf-8'))


def tutorial_ids(template_obj):
    """Hidden tutorial rows in manifest order."""
    return [key for key, value in template_obj.get('Songs', {}).items()
            if key.startswith('tut_') and
            isinstance(value, dict) and
            isinstance(value.get('Chart'), dict) and
            value['Chart'].get('Hidden')]


def supported_slots(template_obj, data_dir):
    """Hidden tutorial rows we have art and id hash for, host row first."""
    ids = tutorial_ids(template_obj)
    ordered = ([HOST] + [key for key in ids if key != HOST]) if HOST in ids else ids
    supports = []
    for key in ordered:
        if os.path.isfile(os.path.join(data_dir, 'assets', key + '.png')):
            supports.append(key)
    return supports


def load_context(pac, manifest_path, data_dir):
    data_dir = os.path.abspath(data_dir)
    manifest_asset_path = os.path.join(data_dir, 'decrypt', 'asset_1_447895.png')
    if not os.path.isfile(manifest_asset_path):
        raise SystemExit('default package art missing: ' + manifest_asset_path)
    with open(manifest_asset_path, 'rb') as handle:
        manifest_asset = handle.read()
    template_raw, template_obj = load_template(manifest_path)
    if not os.path.isfile(pac):
        raise SystemExit('base songs.pac not found: ' + pac)
    base_size = os.path.getsize(pac)
    with open(pac, 'rb') as handle:
        base_header = handle.read(44)
    if len(base_header) != 44:
        raise SystemExit('base songs.pac is too short: ' + pac)
    if base_header[8:24] != hashlib.md5(manifest_asset).digest():
        raise SystemExit('default art MD5 in header does not match manifest asset')
    count, base_table_raw, entries, table_end, _ = read_table(pac)
    if count != len(template_obj.get('Songs', {})):
        raise SystemExit('base song count %d does not match manifest %d' %
                         (count, len(template_obj.get('Songs', {}))))
    if base_size < table_end:
        raise SystemExit('base songs.pac ends before its song table')
    rel_by_id = {}
    for _start, song_id, fields in entries:
        rel_by_id[song_id] = fields - TABLE
    idhashes = read_idhashes(data_dir)
    return {
        'pac': pac,
        'data_dir': data_dir,
        'template_raw': template_raw,
        'template_obj': template_obj,
        'manifest_asset': manifest_asset,
        'base_header': base_header,
        'base_table_raw': base_table_raw,
        'base_size': base_size,
        'table_end': table_end,
        'rel_by_id': rel_by_id,
        'tutorial_ids': tutorial_ids(template_obj),
        'idhashes': idhashes,
    }


def host_material(host, ctx):
    """Return (id_hash, art, art_md5) for a hidden tutorial host row."""
    if host not in ctx['template_obj'].get('Songs', {}):
        raise SystemExit('host row not found in the manifest: ' + host)
    base_entry = ctx['template_obj']['Songs'][host]
    if not (host.startswith('tut_') and
            isinstance(base_entry, dict) and
            isinstance(base_entry.get('Chart'), dict) and
            base_entry['Chart'].get('Hidden')):
        raise SystemExit('host must be a hidden tutorial row: ' + host)
    id_hash = ctx['idhashes'].get(host)
    if id_hash is None or len(id_hash) != 16:
        raise SystemExit('host id hash not found in idhashes.txt: ' + host)
    asset_path = os.path.join(ctx['data_dir'], 'assets', host + '.png')
    if not os.path.isfile(asset_path):
        raise SystemExit('host art file not found: ' + asset_path +
                         '\nThis row can hold a track, but this tools folder has no art for it.')
    with open(asset_path, 'rb') as handle:
        asset = handle.read()
    art_md5 = hashlib.md5(asset).digest()
    rel = ctx['rel_by_id'].get(host)
    if rel is None:
        raise SystemExit('host row not found in the base song table: ' + host)
    if ctx['base_table_raw'][rel:rel + 16] != art_md5:
        raise SystemExit('host table art MD5 does not match the host asset: ' + host)
    return id_hash, asset, art_md5


def load_existing(out, ctx, allow_missing=True):
    """Read custom tracks already in out, or [] when out does not exist."""
    if not os.path.exists(out):
        if allow_missing:
            return []
        raise SystemExit('package not found: ' + out)
    size = os.path.getsize(out)
    if size < ctx['table_end']:
        raise SystemExit('not a STAGE TOUR package: ' + out)
    try:
        with open(out, 'rb') as handle:
            header = handle.read(44)
            handle.seek(MANIFEST_AT)
            man = handle.read(MANIFEST_CIPHER)
    except OSError as exc:
        raise SystemExit('cannot read package %s: %s' % (out, exc))
    if len(header) != 44 or len(man) != MANIFEST_CIPHER:
        raise SystemExit('package is cut off: ' + out)
    if header[8:24] != hashlib.md5(ctx['manifest_asset']).digest():
        raise SystemExit('package has a different default art hash: ' + out)
    try:
        plain = pc.decrypt_manifest(man, header[24:40], ctx['manifest_asset'])
        if hashlib.md5(plain).digest() != header[24:40]:
            raise ValueError('manifest hash mismatch')
        obj = json.loads(plain.decode('utf-8'))
    except Exception as exc:
        raise SystemExit('cannot read the existing package %s (%s). '
                         'Use --fresh or delete it, then try again.' % (out, exc))
    try:
        count, table_raw, _entries, _table_end, _rows = read_table(out)
    except Exception as exc:
        raise SystemExit('cannot read the song table in %s: %s' % (out, exc))
    if count != len(ctx['template_obj'].get('Songs', {})):
        raise SystemExit('package song count %d does not match %d: %s' %
                         (count, len(ctx['template_obj'].get('Songs', {})), out))
    parse_table(table_raw)  # checks trailing bytes
    rel_by_id = {}
    off = 4
    for _ in range(count):
        n = table_raw[off]
        song_id = table_raw[off + 1:off + 1 + n].decode('utf-8')
        off += 1 + n
        rel_by_id[song_id] = off
        off += ROW_FIELDS

    tracks = []
    for host in ctx['tutorial_ids']:
        entry = obj.get('Songs', {}).get(host)
        base_entry = ctx['template_obj']['Songs'][host]
        if entry == base_entry:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get('Song'), dict):
            raise SystemExit('existing custom row is invalid in %s: %s' % (out, host))
        rel = rel_by_id.get(host)
        base_rel = ctx['rel_by_id'].get(host)
        if rel is None or base_rel is None:
            raise SystemExit('existing package table is missing row: ' + host)
        if table_raw[rel:rel + 16] != ctx['base_table_raw'][base_rel:base_rel + 16]:
            raise SystemExit('existing package table art hash changed: ' + host)
        chart_md5 = table_raw[rel + 16:rel + 32]
        chart_pos, chart_len = struct.unpack_from('<QI', table_raw, rel + 32)
        audio_md5 = table_raw[rel + 44:rel + 60]
        audio_pos, audio_len = struct.unpack_from('<QI', table_raw, rel + 60)
        if (chart_len <= 0 or audio_len <= 0 or
                chart_pos < ctx['base_size'] or audio_pos < ctx['base_size'] or
                chart_pos + chart_len > size or audio_pos + audio_len > size):
            raise SystemExit('existing custom row has bad file offsets in %s: %s' %
                             (out, host))
        tracks.append({
            'host': host,
            'entry': entry,
            'chart_md5': chart_md5,
            'audio_md5': audio_md5,
            'chart_pos': chart_pos,
            'chart_len': chart_len,
            'audio_pos': audio_pos,
            'audio_len': audio_len,
            'source': 'old',
        })
    return tracks


def make_manifest_plain(ctx, entries_by_host):
    """Swap the custom rows into the template manifest text, then pad."""
    raw = ctx['template_raw']
    replacements = []
    for host, entry in entries_by_host.items():
        start, end = pc.find_block(raw, host)
        block = (json.dumps({host: entry}, separators=(',', ':'), ensure_ascii=True)
                 .encode('utf-8')[1:-1])
        replacements.append((start, end, block))
    replacements.sort(key=lambda item: item[0], reverse=True)
    plain = raw
    for start, end, block in replacements:
        plain = plain[:start] + block + plain[end:]
    if len(plain) > MANIFEST_PLAIN:
        raise SystemExit('custom library is full: the song manifest has no room '
                         'for another track. Remove a track first.')
    plain += b' ' * (MANIFEST_PLAIN - len(plain))
    json.loads(plain.decode('utf-8'))
    return plain


def _read_file_range(handle, offset, length):
    handle.seek(offset)
    data = handle.read(length)
    if len(data) != length:
        raise SystemExit('source package is cut off')
    return data


def _copy_file_range(src_path, src_off, dst_handle, dst_off, length):
    with open(src_path, 'rb') as src:
        src.seek(src_off)
        dst_handle.seek(dst_off)
        left = length
        while left > 0:
            chunk = src.read(min(COPY_CHUNK, left))
            if not chunk:
                raise SystemExit('source package is cut off: ' + src_path)
            dst_handle.write(chunk)
            left -= len(chunk)


def _verify_package(out, ctx, tracks, verify):
    """Check the manifest, table rows and (optionally) the encrypted data."""
    with open(out, 'rb') as handle:
        header = handle.read(44)
        if header[8:24] != hashlib.md5(ctx['manifest_asset']).digest():
            raise SystemExit('readback failed: header art hash changed')
        handle.seek(MANIFEST_AT)
        man = handle.read(MANIFEST_CIPHER)
        try:
            man_plain = pc.decrypt_manifest(man, header[24:40], ctx['manifest_asset'])
        except Exception as exc:
            raise SystemExit('readback failed: manifest decrypt: %s' % exc)
        if hashlib.md5(man_plain).digest() != header[24:40]:
            raise SystemExit('readback failed: manifest hash mismatch')
        try:
            obj = json.loads(man_plain.decode('utf-8'))
        except Exception as exc:
            raise SystemExit('readback failed: manifest JSON: %s' % exc)
        expected = dict(ctx['template_obj']['Songs'])
        for track in tracks:
            expected[track['host']] = track['entry']
        if obj.get('Songs') != expected:
            raise SystemExit('readback failed: manifest entries do not match')
        count, table_raw, _entries, _table_end, _rows = read_table(out)
        if count != len(ctx['template_obj']['Songs']):
            raise SystemExit('readback failed: song count changed')
        off = 4
        rel_by_id = {}
        for _ in range(count):
            n = table_raw[off]
            song_id = table_raw[off + 1:off + 1 + n].decode('utf-8')
            off += 1 + n
            rel_by_id[song_id] = off
            off += ROW_FIELDS
        for track in tracks:
            rel = rel_by_id.get(track['host'])
            base_rel = ctx['rel_by_id'].get(track['host'])
            if rel is None or base_rel is None:
                raise SystemExit('readback failed: row missing for ' + track['host'])
            if table_raw[rel:rel + 16] != ctx['base_table_raw'][base_rel:base_rel + 16]:
                raise SystemExit('readback failed: art hash for ' + track['host'])
            if table_raw[rel + 16:rel + 32] != track['chart_md5']:
                raise SystemExit('readback failed: chart md5 for ' + track['host'])
            cpos, clen = struct.unpack_from('<QI', table_raw, rel + 32)
            if (cpos, clen) != (track['new_chart_pos'], track['chart_len']):
                raise SystemExit('readback failed: chart position for ' + track['host'])
            if table_raw[rel + 44:rel + 60] != track['audio_md5']:
                raise SystemExit('readback failed: audio md5 for ' + track['host'])
            apos, alen = struct.unpack_from('<QI', table_raw, rel + 60)
            if (apos, alen) != (track['new_audio_pos'], track['audio_len']):
                raise SystemExit('readback failed: audio position for ' + track['host'])
            if cpos < ctx['base_size'] or apos < ctx['base_size']:
                raise SystemExit('readback failed: data overlaps base for ' + track['host'])

        for track in tracks:
            check = (verify == 'all' or
                     (verify == 'new' and track.get('source') != 'old'))
            if not check:
                continue
            try:
                id_hash, asset, _art_md5 = host_material(track['host'], ctx)
            except SystemExit:
                if isinstance(track.get('source'), tuple) and \
                        track['source'][0] == 'file':
                    continue
                raise
            chart_cipher = _read_file_range(handle, track['new_chart_pos'],
                                            track['chart_len'])
            audio_cipher = _read_file_range(handle, track['new_audio_pos'],
                                            track['audio_len'])
            try:
                plain_chart = pc.decrypt_song(chart_cipher, track['chart_md5'],
                                              id_hash, asset)
                plain_audio = pc.decrypt_song(audio_cipher, track['audio_md5'],
                                              id_hash, asset)
            except Exception as exc:
                raise SystemExit('readback failed: decrypt for %s: %s' %
                                 (track['host'], exc))
            if hashlib.md5(plain_chart).digest() != track['chart_md5']:
                raise SystemExit('readback failed: chart data for ' + track['host'])
            if track.get('plain_chart') is not None and plain_chart != track['plain_chart']:
                raise SystemExit('readback failed: chart bytes for ' + track['host'])
            if hashlib.md5(plain_audio).digest() != track['audio_md5']:
                raise SystemExit('readback failed: audio data for ' + track['host'])
            if track.get('plain_audio') is not None and plain_audio != track['plain_audio']:
                raise SystemExit('readback failed: audio bytes for ' + track['host'])


def rewrite_package(pac, out, ctx, tracks, fresh=False, verify='new'):
    """Write out from base pac + tracks, compacting data after the base area."""
    if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(pac)):
        raise SystemExit('refusing to overwrite the base package: ' + pac)
    if fresh and os.path.exists(out):
        os.remove(out)
    if not os.path.exists(out):
        print('copying base package to', out, '(about 3 GB, one time)')
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        try:
            shutil.copyfile(pac, out)
        except OSError as exc:
            raise SystemExit('cannot copy the base package to %s: %s' % (out, exc))
    base_size = ctx['base_size']
    old_tracks = [t for t in tracks if t.get('source') == 'old']
    new_tracks = [t for t in tracks if t.get('source') != 'old']
    old_tracks.sort(key=lambda t: t['chart_pos'])

    try:
        with open(out, 'r+b') as handle:
            handle.seek(0, os.SEEK_END)
            old_size = handle.tell()
            cursor = align(base_size)
            for track in old_tracks:
                if (track['chart_pos'] + track['chart_len'] > old_size or
                        track['audio_pos'] + track['audio_len'] > old_size):
                    raise SystemExit('existing track data is outside the package: ' +
                                     track['host'])
                chart_cipher = _read_file_range(handle, track['chart_pos'],
                                                track['chart_len'])
                audio_cipher = _read_file_range(handle, track['audio_pos'],
                                                track['audio_len'])
                chart_pos = align(cursor)
                audio_pos = align(chart_pos + len(chart_cipher))
                handle.seek(chart_pos)
                handle.write(chart_cipher)
                handle.seek(audio_pos)
                handle.write(audio_cipher)
                track['new_chart_pos'] = chart_pos
                track['new_audio_pos'] = audio_pos
                cursor = audio_pos + len(audio_cipher)

            for track in new_tracks:
                source = track.get('source')
                chart_pos = align(cursor)
                if isinstance(source, tuple) and source[0] == 'bytes':
                    chart_cipher = source[1]
                    audio_cipher = source[2]
                    handle.seek(chart_pos)
                    handle.write(chart_cipher)
                    audio_pos = align(chart_pos + len(chart_cipher))
                    handle.seek(audio_pos)
                    handle.write(audio_cipher)
                    cursor = audio_pos + len(audio_cipher)
                elif isinstance(source, tuple) and source[0] == 'file':
                    _tag, src_path, src_chart_pos, chart_len, src_audio_pos, audio_len = source
                    _copy_file_range(src_path, src_chart_pos, handle, chart_pos,
                                     chart_len)
                    audio_pos = align(chart_pos + chart_len)
                    _copy_file_range(src_path, src_audio_pos, handle, audio_pos,
                                     audio_len)
                    cursor = audio_pos + audio_len
                else:
                    raise SystemExit('bad track source for ' + track['host'])
                track['new_chart_pos'] = chart_pos
                track['new_audio_pos'] = audio_pos

            handle.truncate(cursor)

            table = bytearray(ctx['base_table_raw'])
            for track in tracks:
                rel = ctx['rel_by_id'].get(track['host'])
                if rel is None:
                    raise SystemExit('host row not found in base table: ' + track['host'])
                art_md5 = ctx['base_table_raw'][rel:rel + 16]
                struct.pack_into('<16s16sQI16sQI', table, rel,
                                 art_md5, track['chart_md5'],
                                 track['new_chart_pos'], track['chart_len'],
                                 track['audio_md5'],
                                 track['new_audio_pos'], track['audio_len'])
            plain = make_manifest_plain(ctx, {t['host']: t['entry'] for t in tracks})
            man_md5, man_cipher = pc.encrypt_manifest(plain, ctx['manifest_asset'])
            if len(man_cipher) != MANIFEST_CIPHER:
                raise SystemExit('manifest cipher length changed: %d' % len(man_cipher))
            header = bytearray(ctx['base_header'])
            header[24:40] = man_md5
            handle.seek(0)
            handle.write(header)
            handle.seek(MANIFEST_AT)
            handle.write(man_cipher)
            handle.seek(TABLE)
            handle.write(table)
            handle.flush()
    except OSError as exc:
        raise SystemExit('package write failed for %s: %s' % (out, exc))

    _verify_package(out, ctx, tracks, verify)
    return {
        'out': out,
        'size': os.path.getsize(out),
        'track_count': len(tracks),
        'manifest_md5': man_md5.hex(),
    }


def same_song(entry, name, artist):
    song = (entry or {}).get('Song') or {}
    return (str(song.get('Name', '')).strip().casefold() == str(name).strip().casefold()
            and str(song.get('Artist', '')).strip().casefold() == str(artist).strip().casefold())


def build_package(pac, out, chart, audio, manifest, host=None, meta=None,
                  fresh=False, data_dir=None, verify='new'):
    """Add one track to out (or replace the same Name+Artist). Return details."""
    if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(pac)):
        raise SystemExit('refusing to overwrite the base package: ' + pac)
    data_dir = os.path.abspath(data_dir) if data_dir else default_data_dir()
    manifest_path = manifest or os.path.join(data_dir, 'manifest.json')
    with open(chart, 'rb') as handle:
        plain_chart = handle.read()
    with open(audio, 'rb') as handle:
        plain_audio = handle.read()
    if plain_chart[:4] != b'STSG':
        raise SystemExit('chart is not STSG: ' + chart)
    if plain_audio[:4] != b'FSB5':
        raise SystemExit('audio is not FSB5: ' + audio)
    ctx = load_context(pac, manifest_path, data_dir)
    existing = [] if fresh else load_existing(out, ctx)

    m = meta or default_meta()
    song = m.get('song') or {}
    name = song.get('Name', 'Custom Track')
    artist = song.get('Artist', 'Unknown')
    replaced = False
    if host:
        if host not in ctx['tutorial_ids']:
            raise SystemExit('host must be a hidden tutorial row: ' + host)
        id_hash, host_asset, _art_md5 = host_material(host, ctx)
        old = next((t for t in existing if t['host'] == host), None)
        if old is not None:
            existing.remove(old)
            replaced = True
        target = host
    else:
        same = next((t for t in existing
                     if same_song(t['entry'], name, artist)), None)
        if same is not None:
            target = same['host']
            existing.remove(same)
            replaced = True
            id_hash, host_asset, _art_md5 = host_material(target, ctx)
        else:
            used = {t['host'] for t in existing}
            slots = supported_slots(ctx['template_obj'], data_dir)
            target = next((slot for slot in slots if slot not in used), None)
            if target is None:
                raise SystemExit('custom library is full (%d tracks in %s). '
                                 'Remove a track first, or pick another package file.'
                                 % (len(slots), out))
            id_hash, host_asset, _art_md5 = host_material(target, ctx)

    chart_md5, chart_cipher = pc.encrypt_song(plain_chart, id_hash, host_asset)
    audio_md5, audio_cipher = pc.encrypt_song(plain_audio, id_hash, host_asset)
    file_size = len(plain_chart) + len(plain_audio)
    entry = make_host_entry(ctx['template_obj'],
                            ctx['template_obj']['Songs'][target],
                            chart_md5, audio_md5, file_size, meta)
    record = {
        'host': target,
        'entry': entry,
        'chart_md5': chart_md5,
        'audio_md5': audio_md5,
        'chart_len': len(chart_cipher),
        'audio_len': len(audio_cipher),
        'source': ('bytes', chart_cipher, audio_cipher),
        'plain_chart': plain_chart,
        'plain_audio': plain_audio,
    }
    existing.append(record)
    result = rewrite_package(pac, out, ctx, existing, fresh=fresh, verify=verify)

    print('built', out, 'size', result['size'])
    print('track %s - %s in slot %s (%s, %d custom track%s)' %
          (name, artist, target, 'replaced' if replaced else 'added',
           result['track_count'], '' if result['track_count'] == 1 else 's'))
    print('chart', len(plain_chart), '-> cipher', len(chart_cipher), 'at',
          record['new_chart_pos'], 'md5', chart_md5.hex())
    print('audio', len(plain_audio), '-> cipher', len(audio_cipher), 'at',
          record['new_audio_pos'], 'md5', audio_md5.hex())
    print('manifest md5', result['manifest_md5'], 'name', entry['Song']['Name'],
          'artist', entry['Song']['Artist'])
    print('readback ok: manifest, table, chart, audio')
    return {
        'out': out,
        'size': result['size'],
        'track_count': result['track_count'],
        'manifest_md5': result['manifest_md5'],
        'host': target,
        'replaced': replaced,
        'entry': entry,
        'chart_pos': record['new_chart_pos'],
        'chart_cipher_len': len(chart_cipher),
        'audio_pos': record['new_audio_pos'],
        'audio_cipher_len': len(audio_cipher),
        'chart_md5': chart_md5.hex(),
        'audio_md5': audio_md5.hex(),
    }


def library_summary(out, manifest_path=None, data_dir=None, pac=None):
    """Return the custom tracks in out plus slot counts."""
    data_dir = os.path.abspath(data_dir) if data_dir else default_data_dir()
    manifest_path = manifest_path or os.path.join(data_dir, 'manifest.json')
    pac_path = pac or DEFAULT_PAC
    ctx = load_context(pac_path, manifest_path, data_dir)
    tracks = load_existing(out, ctx) if os.path.exists(out) else []
    slots = supported_slots(ctx['template_obj'], data_dir)
    order = {}
    for index, host in enumerate(slots + ctx['tutorial_ids']):
        order.setdefault(host, index)
    tracks = sorted(tracks, key=lambda t: (order.get(t['host'], 10 ** 6), t['host']))
    used_slots = {t['host'] for t in tracks}
    summaries = []
    for track in tracks:
        entry = track['entry']
        song = entry.get('Song') or {}
        summaries.append({
            'host': track['host'],
            'name': song.get('Name', ''),
            'artist': song.get('Artist', ''),
            'album': song.get('Album', ''),
            'song_length': int(song.get('SongLength', 0) or 0),
            'chart_bytes': track['chart_len'],
            'audio_bytes': track['audio_len'],
        })
    return {
        'package': os.path.abspath(out),
        'exists': os.path.exists(out),
        'count': len(summaries),
        'capacity': len(slots),
        'free': len([slot for slot in slots if slot not in used_slots]),
        'tracks': summaries,
    }


def remove_tracks(out, hosts, manifest_path=None, data_dir=None, pac=None):
    """Remove tracks by host row. Delete out when the last track is removed."""
    data_dir = os.path.abspath(data_dir) if data_dir else default_data_dir()
    manifest_path = manifest_path or os.path.join(data_dir, 'manifest.json')
    pac_path = pac or DEFAULT_PAC
    ctx = load_context(pac_path, manifest_path, data_dir)
    existing = load_existing(out, ctx, allow_missing=False)
    if not existing:
        raise SystemExit('no custom tracks found in ' + out)
    wanted = list(dict.fromkeys(hosts))
    known = {t['host'] for t in existing}
    missing = [host for host in wanted if host not in known]
    if missing:
        raise SystemExit('slot not found in the package: ' + ', '.join(missing))
    removed = []
    keep = []
    for track in existing:
        if track['host'] in wanted:
            song = track['entry'].get('Song') or {}
            removed.append({'host': track['host'],
                            'name': song.get('Name', ''),
                            'artist': song.get('Artist', '')})
        else:
            keep.append(track)
    if not keep:
        os.remove(out)
        return {'package': os.path.abspath(out), 'removed': removed,
                'remaining': 0, 'deleted': True, 'size': 0}
    result = rewrite_package(pac_path, out, ctx, keep, verify='none')
    return {'package': os.path.abspath(out), 'removed': removed,
            'remaining': len(keep), 'deleted': False,
            'size': result['size'], 'track_count': result['track_count']}


def import_packages(out, sources, manifest_path=None, data_dir=None, pac=None):
    """Add tracks from other packages into out. Return what was imported."""
    data_dir = os.path.abspath(data_dir) if data_dir else default_data_dir()
    manifest_path = manifest_path or os.path.join(data_dir, 'manifest.json')
    pac_path = pac or DEFAULT_PAC
    ctx = load_context(pac_path, manifest_path, data_dir)
    existing = load_existing(out, ctx) if os.path.exists(out) else []
    imported = []
    skipped = []
    out_abs = os.path.normcase(os.path.abspath(out))
    slots = supported_slots(ctx['template_obj'], data_dir)

    for source in sources:
        src_abs = os.path.abspath(source)
        if not os.path.isfile(src_abs):
            raise SystemExit('package not found: ' + source)
        if os.path.normcase(src_abs) == out_abs:
            raise SystemExit('cannot import a package into itself: ' + source)
        src_tracks = load_existing(src_abs, ctx, allow_missing=False)
        if not src_tracks:
            skipped.append({'name': '', 'artist': '',
                            'reason': 'no custom tracks in ' + os.path.basename(src_abs)})
            continue
        for src_track in src_tracks:
            song = src_track['entry'].get('Song') or {}
            name = song.get('Name', '')
            artist = song.get('Artist', '')
            if any(same_song(t['entry'], name, artist) for t in existing):
                skipped.append({'name': name, 'artist': artist,
                                'reason': 'already in the package'})
                continue
            used = {t['host'] for t in existing}
            # Keep the original tutorial slot when it is free and allowed.
            target = None
            if (src_track['host'] in ctx['tutorial_ids'] and
                    src_track['host'] not in used):
                target = src_track['host']
            if target is None:
                target = next((slot for slot in slots if slot not in used), None)
                if target is None:
                    raise SystemExit('custom library is full: no free slot for %s - %s. '
                                     'Remove a track first.' % (name, artist))
            if target == src_track['host']:
                record = {
                    'host': target,
                    'entry': copy.deepcopy(src_track['entry']),
                    'chart_md5': src_track['chart_md5'],
                    'audio_md5': src_track['audio_md5'],
                    'chart_len': src_track['chart_len'],
                    'audio_len': src_track['audio_len'],
                    'source': ('file', src_abs,
                               src_track['chart_pos'], src_track['chart_len'],
                               src_track['audio_pos'], src_track['audio_len']),
                }
            else:
                src_id, src_asset, _art = host_material(src_track['host'], ctx)
                target_id, target_asset, _art = host_material(target, ctx)
                with open(src_abs, 'rb') as handle:
                    chart_cipher = _read_file_range(handle, src_track['chart_pos'],
                                                   src_track['chart_len'])
                    audio_cipher = _read_file_range(handle, src_track['audio_pos'],
                                                   src_track['audio_len'])
                try:
                    plain_chart = pc.decrypt_song(chart_cipher, src_track['chart_md5'],
                                                  src_id, src_asset)
                    plain_audio = pc.decrypt_song(audio_cipher, src_track['audio_md5'],
                                                  src_id, src_asset)
                except Exception as exc:
                    raise SystemExit('cannot decrypt track %s - %s from %s: %s' %
                                     (name, artist, source, exc))
                chart_md5, new_chart = pc.encrypt_song(plain_chart, target_id, target_asset)
                audio_md5, new_audio = pc.encrypt_song(plain_audio, target_id, target_asset)
                if chart_md5 != src_track['chart_md5'] or audio_md5 != src_track['audio_md5']:
                    raise SystemExit('md5 changed while moving track: ' + name)
                record = {
                    'host': target,
                    'entry': copy.deepcopy(src_track['entry']),
                    'chart_md5': chart_md5,
                    'audio_md5': audio_md5,
                    'chart_len': len(new_chart),
                    'audio_len': len(new_audio),
                    'source': ('bytes', new_chart, new_audio),
                }
            existing.append(record)
            imported.append({'host': target, 'from_host': src_track['host'],
                             'name': name, 'artist': artist,
                             'source': src_abs})

    result = {
        'package': os.path.abspath(out),
        'imported': imported,
        'skipped': skipped,
        'imported_count': len(imported),
        'skipped_count': len(skipped),
    }
    if imported:
        res = rewrite_package(pac_path, out, ctx, existing, verify='new')
        result['size'] = res['size']
        result['track_count'] = res['track_count']
        result['manifest_md5'] = res['manifest_md5']
    else:
        result['size'] = os.path.getsize(out) if os.path.exists(out) else 0
        result['track_count'] = len(existing)
    return result


def main():
    ap = argparse.ArgumentParser(
        description='Add a custom track to a STAGE TOUR custom songs package.')
    ap.add_argument('--pac', default=DEFAULT_PAC)
    ap.add_argument('--out', default=os.path.join(ROOT, 'Mods', 'songs_custom.pac'))
    ap.add_argument('--chart', default=os.path.join(ROOT, 'Mods', 'dump', 'search_game.stsg'))
    ap.add_argument('--audio', default=os.path.join(ROOT, 'Mods', 'dump', 'nf_bank.fsb'))
    ap.add_argument('--manifest', default=None,
                    help='plain manifest template (default: manifest.json in --data-dir)')
    ap.add_argument('--meta', default=None, help='song metadata JSON (from import_song.py)')
    ap.add_argument('--host', default=None,
                    help='hidden tutorial row to use (default: next free row, or the row '
                         'that holds the same Name and Artist)')
    ap.add_argument('--data-dir', default=None,
                    help='folder with manifest.json, idhashes.txt and asset folders '
                         '(default: ModKit/tools/converter_data, else Mods/dump)')
    ap.add_argument('--fresh', action='store_true',
                    help='start a new package from the base songs.pac (drops old custom tracks)')
    args = ap.parse_args()

    meta = None
    if args.meta:
        with open(args.meta, encoding='utf-8') as f:
            meta = json.load(f)
    build_package(args.pac, args.out, args.chart, args.audio, args.manifest,
                  host=args.host, meta=meta, fresh=args.fresh,
                  data_dir=args.data_dir)


if __name__ == '__main__':
    main()
