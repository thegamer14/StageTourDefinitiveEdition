#!/usr/bin/env python3
"""Build clean Clone Hero / YARG folders from the decrypted STSG charts and stems.

Each folder gets notes.mid, song.ini, album.png, both icon images, the full
song mix (song.ogg) and the four instrument stems (guitar, bass, drums,
vocals).

Star power phrases are read from the six metadata lists at the start of each
five-fret track (the `Powers` list, in microseconds) and written as MIDI note
116, which Clone Hero and YARG read as star power.

The game's vocal track becomes `PART VOCALS`: a lyric text event and a pitch
note for every point on the pitch curve, note 105 for each phrase, and note
116 for each vocal star power phrase. Pitch 0 is an unpitched talkie note.
Vocal notes that touch the next note are shortened by a 1/64 note to leave a
small gap.

Drums use Pro Drums: main notes 96-100 and tom markers 110-112. Each hit note
is a 1/64 note long. Drum fills are the game's Activations spans, written on
all five fill lanes 120-124. A fill ends at the last drum note inside its
span when the raw activation end has no note (early crash).

The charter in song.ini comes from manifest Chart.Author.  The Search uses the
charter in its source ini file.

Difficulty ratings come from the manifest Difficulty Expert values, rounded to
the nearest whole number.  The Search uses the diff values in its source ini
file.  Every song.ini sets icon = stagetour and
loading_phrase = Brought to you by Pteryla.
"""
from bisect import bisect_right
import glob
import json
import os
import shutil
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(__file__))
from chartformat import parse
import decode_guitar as dg
import vocals
from trackprefix import read_varint

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
CHARTS = os.path.join(ROOT, 'Mods', 'dump', 'charts')
STEMS = os.path.join(ROOT, 'Mods', 'dump', 'stems')
ART = os.path.join(ROOT, 'Mods', 'dump', 'art')
OUT = os.path.join(ROOT, 'Mods', 'clone_hero')
ICON_DIR = os.path.join(ROOT, 'Mods', 'icons')
MANIFEST = os.path.join(ROOT, 'Mods', 'dump', 'manifest.json')
TPB = 480
BASES = [60, 72, 84, 96]
FIVE_BITS = [2, 4, 8, 16, 32]
DIFFS = ['Easy', 'Medium', 'Hard', 'Expert']
# Clone Hero / YARG Pro Drums: yellow, blue and green notes are cymbals
# unless a tom marker covers them.  Red is always the snare.
# (DrumLaneMask bit, lane offset from the difficulty base, tom marker)
DRUM_MAP = [
    (1, 0, None), (2, 1, None),
    (4, 2, 110), (32, 2, None),
    (8, 3, 111), (64, 3, None),
    (16, 4, 112), (128, 4, None),
]
STAR_POWER_NOTE = 116
PHRASE_NOTE = 105
FILL_LANES = (120, 121, 122, 123, 124)
SIXTY_FOURTH = TPB // 16  # 1/64 note = 30 ticks at 480 TPB
STEM_NAMES = ['guitar', 'bass', 'drums', 'vocals']
SEARCH_SOURCE_INI = os.path.join(ROOT, 'Mods', 'dump', 'nf_thesearch_source.ini')


def vlq(value):
    out = bytearray([value & 0x7F])
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def tempo_map(tracks):
    """Read the tempo track: u32 count, then (varint tickDelta, int32 usec)."""
    for track in tracks:
        data = track['payload']
        if len(data) < 8:
            continue
        count = struct.unpack_from('<I', data)[0]
        if not 10 <= count <= 2000:
            continue
        pos, tick, rows = 4, 0, []
        try:
            for _ in range(count):
                delta, pos = read_varint(data, pos)
                if pos + 4 > len(data):
                    raise ValueError
                usec = struct.unpack_from('<i', data, pos)[0]
                pos += 4
                tick += delta
                rows.append((tick, usec))
            if pos > len(data) or any(not 100000 <= u <= 2000000 for _, u in rows):
                continue
        except Exception:
            continue
        if not rows:
            continue
        if rows[0][0] != 0:
            rows.insert(0, (0, 500000))
        result = []
        time_us, prev_tick, prev_usec = 0, 0, rows[0][1]
        for tick, usec in rows:
            time_us += (tick - prev_tick) * prev_usec / TPB
            result.append((tick, int(time_us), usec))
            prev_tick, prev_usec = tick, usec
        collapsed = {}
        for row in result:
            collapsed[row[0]] = row
        return [collapsed[tick] for tick in sorted(collapsed)]
    return [(0, 0, 500000)]


def us_to_tick(tempo, us):
    segment = tempo[0]
    for row in tempo:
        if row[1] <= us:
            segment = row
        else:
            break
    tick, start, usec = segment
    return max(0, int(round(tick + (us - start) * TPB / usec)))


def midi_track(name, events):
    data = bytearray()
    data += b'\x00\xff\x03' + vlq(len(name)) + name.encode('ascii')
    last = 0
    for tick, order, msg in sorted(events, key=lambda e: (e[0], e[1])):
        data += vlq(max(0, tick - last)) + msg
        last = max(last, tick)
    data += b'\x00\xff\x2f\x00'
    return b'MTrk' + struct.pack('>I', len(data)) + data


def note_events(tempo, difficulties, channel, mapper, limit_us=None):
    events = set()
    for diff_index, diff in enumerate(DIFFS):
        for note in difficulties.get(diff, []):
            if limit_us is not None and note['us'] >= limit_us:
                continue
            hold = note['holdUs']
            if limit_us is not None and note['us'] + hold > limit_us:
                hold = max(0, limit_us - note['us'])
            on = us_to_tick(tempo, note['us'])
            off = max(on + 1, us_to_tick(tempo, note['us'] + hold))
            for note_number in mapper(note['laneMask'], diff_index):
                events.add((on, 1, bytes([0x90 | channel, note_number, 100])))
                events.add((off, 0, bytes([0x80 | channel, note_number, 0])))
    return events


def sp_events(tempo, powers, channel, limit_us=None):
    """Star power phrases as note 116 on/off events."""
    return span_events(tempo, powers, channel, STAR_POWER_NOTE, limit_us)


def span_events(tempo, spans, channel, number, limit_us=None):
    """Turn (start_us, end_us) spans into note on/off events."""
    events = set()
    for start_us, end_us in spans:
        if limit_us is not None and start_us >= limit_us:
            continue
        if limit_us is not None:
            end_us = min(end_us, limit_us)
        on = us_to_tick(tempo, start_us)
        off = max(on + 1, us_to_tick(tempo, end_us))
        events.add((on, 2, bytes([0x90 | channel, number, 100])))
        events.add((off, 0, bytes([0x80 | channel, number, 0])))
    return events


def lyric_message(text):
    data = text.encode('utf-8')
    return b'\xff\x05' + vlq(len(data)) + data


def vocal_events(tempo, track, limit_us=None):
    """Build PART VOCALS: lyrics, pitch notes, phrases, talkies and star power.

    The game stores a pitch curve.  Each On point starts a note; a point with
    no lyric is a pitch change in the same syllable and gets the lyric `+`.
    Pitch 0 is an unpitched (talkie) note, written as note 60 with `#`.
    """
    events = set()
    events |= span_events(tempo, [(a, b) for a, b, _ in track.phrases1],
                          0, PHRASE_NOTE, limit_us)
    events |= span_events(tempo, track.power_phrases, 0, STAR_POWER_NOTE, limit_us)
    events |= span_events(tempo, track.range_shifts, 0, 0, limit_us)
    for us in track.lyric_shifts:
        if limit_us is not None and us >= limit_us:
            continue
        on = us_to_tick(tempo, us)
        events.add((on, 2, bytes([0x90, 1, 100])))
        events.add((on + 1, 0, bytes([0x80, 1, 0])))
    for us in track.playable_percussion:
        if limit_us is not None and us >= limit_us:
            continue
        on = us_to_tick(tempo, us)
        events.add((on, 2, bytes([0x90, 96, 100])))
        events.add((on + 1, 0, bytes([0x80, 96, 0])))
    for us in track.sound_only_percussion:
        if limit_us is not None and us >= limit_us:
            continue
        on = us_to_tick(tempo, us)
        events.add((on, 2, bytes([0x90, 97, 100])))
        events.add((on + 1, 0, bytes([0x80, 97, 0])))

    last_end = {}
    rows = []
    for start_us, end_us, note_pitch, text in vocals.chart_notes(track, limit_us):
        if note_pitch == 0:
            number = 60
            text = (text if text not in ('', '+') else '') + '#'
        elif 36 <= note_pitch <= 84:
            number = note_pitch
        else:
            continue
        text = text.strip().replace('[', '(').replace(']', ')') or '+'
        on = us_to_tick(tempo, start_us)
        if number in last_end and on < last_end[number]:
            on = last_end[number]
        off = max(on + 1, us_to_tick(tempo, end_us))
        last_end[number] = off
        rows.append([on, off, number, text])
    rows.sort(key=lambda row: (row[0], row[1]))
    # Leave a 1/64 note between touching notes.  Very short notes become one
    # tick long so they keep a gap and stay valid MIDI notes.
    for index in range(len(rows) - 1):
        on, off, number, text = rows[index]
        next_on = rows[index + 1][0]
        if off >= next_on:
            rows[index][1] = max(on + 1, next_on - SIXTY_FOURTH)
    for on, off, number, text in rows:
        events.add((on, 1, lyric_message(text)))
        events.add((on, 2, bytes([0x90, number, 100])))
        events.add((off, 0, bytes([0x80, number, 0])))
    return events


def five_map(mask, diff):
    return [BASES[diff] + i for i, bit in enumerate(FIVE_BITS) if mask & bit]


def drum_events(tempo, difficulties, channel, limit_us=None):
    """Write a Pro Drums track for Clone Hero / YARG.

    Main notes: 96/97/98/99/100 on Expert, one octave lower per difficulty.
    Yellow, blue and green are cymbals by default.  A pad note also gets
    tom marker 110, 111 or 112 at the same tick.  Note 101 is not used:
    it is a 5-lane green note, not a 4-lane drum note.  Every hit note is
    a 1/64 note long (30 ticks at 480 TPB).
    """
    events = set()
    markers = set()
    for diff_index, diff in enumerate(DIFFS):
        base = BASES[diff_index]
        for note in difficulties.get(diff, []):
            if limit_us is not None and note['us'] >= limit_us:
                continue
            mask = note['laneMask']
            on = us_to_tick(tempo, note['us'])
            off = on + SIXTY_FOURTH
            lanes = set()
            for bit, lane, marker in DRUM_MAP:
                if mask & bit:
                    lanes.add(base + lane)
                    if marker is not None:
                        markers.add((on, marker))
            for number in lanes:
                events.add((on, 1, bytes([0x90 | channel, number, 100])))
                events.add((off, 0, bytes([0x80 | channel, number, 0])))
    # A tom marker applies to every difficulty at its tick.  Write one
    # zero-length marker for each color that any difficulty uses as a pad.
    for on, number in markers:
        events.add((on, 1, bytes([0x90 | channel, number, 100])))
        events.add((on, 2, bytes([0x80 | channel, number, 0])))
    return events


def fill_events(tempo, fills, channel, limit_us=None, note_ticks=()):
    """Write drum fills on MIDI notes 120-124.

    `fills` holds (start_us, end_us) spans from the drum track Activations
    list.  Clone Hero and YARG read notes 120-124 as the five fill lanes, so
    each span becomes one note on every lane with the same start and end
    tick.  If the activation end has no note (an early crash), the fill ends
    at the last drum note inside the span.  A span with no notes keeps its
    raw activation end.
    """
    note_ticks = sorted(set(note_ticks))
    events = set()
    for start_us, end_us in fills:
        if limit_us is not None and start_us >= limit_us:
            continue
        if limit_us is not None:
            end_us = min(end_us, limit_us)
        on = us_to_tick(tempo, start_us)
        off = max(on + 1, us_to_tick(tempo, end_us))
        if note_ticks:
            index = bisect_right(note_ticks, off) - 1
            if index >= 0 and note_ticks[index] > on:
                off = note_ticks[index]
        for number in FILL_LANES:
            events.add((on, 2, bytes([0x90 | channel, number, 100])))
            events.add((off, 0, bytes([0x80 | channel, number, 0])))
    return events


def keys_map(mask, diff):
    return [BASES[diff] + i for i, bit in enumerate([1, 2, 4, 8, 16]) if mask & bit]


def write_midi(path, tempo, tracks):
    tempo_events = []
    last_tick = -1
    for tick, _, usec in tempo:
        if tick == last_tick:
            continue
        last_tick = tick
        tempo_events.append((tick, 0, b'\xff\x51\x03' + usec.to_bytes(3, 'big')))
    chunks = [midi_track('TEMPO', tempo_events)]
    for name, events in tracks:
        chunks.append(midi_track(name, events))
    header = b'MThd' + struct.pack('>IHHH', 6, 1, len(chunks), TPB)
    with open(path, 'wb') as f:
        f.write(header + b''.join(chunks))


def audio_ready(src, dst):
    """Skip an existing audio file only when it is newer than its source."""
    return (os.path.exists(dst) and os.path.getsize(dst) > 1000 and
            os.path.getmtime(dst) >= os.path.getmtime(src))


def convert_audio(src, dst, sources=None):
    cmd = ['ffmpeg', '-v', 'error', '-y']
    if sources and len(sources) > 1:
        for src_path in sources:
            cmd += ['-i', src_path]
        cmd += ['-filter_complex', 'amix=inputs=%d:normalize=0' % len(sources)]
    else:
        cmd += ['-i', src]
    cmd += ['-map_metadata', '-1', '-c:a', 'libvorbis', '-q:a', '5', dst]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return result.returncode == 0, (result.stderr or '')[-300:]


def decode_track(payload, index=None):
    """Return (kind, difficulties, powers, solos, fills) or None.

    Track 6 is the FourLaneDrumTrack.  It has its own prefix and note
    layout, and its lane mask uses all eight bits.  The old five-fret
    fallback masked off the blue and green cymbals.
    """
    if index == 6:
        try:
            prefix, chain = dg.read_drum_track(payload)
        except (ValueError, IndexError, struct.error):
            return None
        kind = 'drums'
        difficulties = {}
        for diff, (start, count, end, notes) in zip(DIFFS, chain):
            difficulties[diff] = [{
                'us': note['t'],
                'laneMask': note['lane'],
                'dynamics': note['dynamics'],
                'hopo': False,
                'holdUs': 0,
            } for note in notes]
        powers = list(prefix['spans'][0])
        fills = list(prefix['spans'][dg.DRUM_ACTIVATIONS])
        return kind, difficulties, powers, [], fills

    try:
        prefix, chain = dg.read_track_blocks(payload)
    except (ValueError, IndexError, struct.error):
        prefix = None
        chain = dg.find_chain(payload)
    if len(chain) != 4:
        return None
    lanes = 0
    for item in chain:
        for note in item[3]:
            lanes |= note['lane']
    if lanes == 0x0F:
        kind = 'fourLanePad'
    elif lanes == 0x1F:
        kind = 'fiveLanePad'
    elif lanes and not (lanes & ~0x3E):
        kind = 'fiveFret'
    else:
        kind = 'other'
    difficulties = {}
    for diff, (start, count, end, notes) in zip(DIFFS, chain):
        difficulties[diff] = [{
            'us': note['t'],
            'laneMask': note['lane'],
            'hopo': note['hopo'],
            'holdUs': note['hold'],
        } for note in notes]
    powers = list(prefix['lists']['Powers']) if prefix else []
    solos = list(prefix['lists']['Solos']) if prefix else []
    return kind, difficulties, powers, solos, []


ICON_NAME = 'stagetour'
LOADING_PHRASE = 'Brought to you by Pteryla'
FOLDER_ICONS = (
    (os.path.join(ICON_DIR, 'clone_hero', ICON_NAME + '.png'), ICON_NAME + '.png'),
    (os.path.join(ICON_DIR, 'yarg', ICON_NAME + '.png'), ICON_NAME + '_white.png'),
)
SEARCH_DIFF_KEYS = {
    'band': 'diff_band',
    'guitar': 'diff_guitar',
    'bass': 'diff_bass',
    'rhythm': 'diff_rhythm',
    'drums': 'diff_drums',
    'drums_real': 'diff_drums_real',
    'keys': 'diff_keys',
    'vocals': 'diff_vocals',
}


def ini_value(path, key):
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                name, sep, value = line.partition('=')
                if sep and name.strip().lower() == key:
                    return value.strip()
    except OSError:
        pass
    return None


def ini_int(path, key):
    try:
        return int(ini_value(path, key))
    except (TypeError, ValueError):
        return -1


def rating_int(value):
    if value is None:
        return None
    return max(0, int(float(value) + 0.5))


def expert_rating(difficulty, instrument):
    data = (difficulty or {}).get(instrument) or {}
    if 'Rating' in data:
        return rating_int(data.get('Rating'))
    expert = data.get('Expert') or {}
    return rating_int(expert.get('Rating'))


def expected_diffs(song_id, meta, parts):
    """Return the song.ini difficulty keys for the exported instrument parts.

    Manifest ratings stay on the game's own scale, so they are only rounded
    to whole numbers (values above 10 stay above 10).  Only present parts get
    a key.  Hidden tutorial charts have a fixed placeholder ProDrums rating of
    5, so they use their Drums rating for diff_drums_real.  diff_band is the
    highest part rating and is written only for multi-part charts.
    """
    if song_id == 'nf_thesearch':
        source = {name: ini_int(SEARCH_SOURCE_INI, key)
                  for name, key in SEARCH_DIFF_KEYS.items()}
        diffs = {}
        if parts.get('guitar') and source['guitar'] >= 0:
            diffs['guitar'] = source['guitar']
        if parts.get('bass') and source['bass'] >= 0:
            diffs['bass'] = source['bass']
        if parts.get('drums'):
            if source['drums'] >= 0:
                diffs['drums'] = source['drums']
            if source['drums_real'] >= 0:
                diffs['drums_real'] = source['drums_real']
        if parts.get('keys') and source['keys'] >= 0:
            diffs['keys'] = source['keys']
        if parts.get('vocals') and source['vocals'] >= 0:
            diffs['vocals'] = source['vocals']
        present = [name for name in ('guitar', 'bass', 'rhythm', 'drums',
                                     'keys', 'vocals') if name in diffs]
        if len(present) > 1 and source['band'] >= 0:
            diffs['band'] = source['band']
        return diffs
    difficulty = (meta or {}).get('Difficulty') or {}
    lead = expert_rating(difficulty, 'LeadGuitar')
    groove = expert_rating(difficulty, 'RhythmGuitar')
    drums = expert_rating(difficulty, 'Drums')
    pro_drums = expert_rating(difficulty, 'ProDrums')
    four_pad = expert_rating(difficulty, 'FourLanePad')
    five_pad = expert_rating(difficulty, 'FiveLanePad')
    vocals = expert_rating(difficulty, 'Vocals')
    hidden = bool((meta or {}).get('Hidden'))
    diffs = {}
    if parts.get('guitar'):
        rating = lead if lead is not None else groove
        if rating is not None:
            diffs['guitar'] = rating
    if parts.get('bass') and groove is not None:
        diffs['bass'] = groove
    if parts.get('drums'):
        if drums is not None:
            diffs['drums'] = drums
        real = drums if hidden and drums is not None else pro_drums
        if real is not None:
            diffs['drums_real'] = real
    elif parts.get('pads'):
        pad = four_pad if four_pad is not None else five_pad
        if pad is not None:
            diffs['drums'] = pad
            diffs['drums_real'] = pad
    if parts.get('keys') and five_pad is not None:
        diffs['keys'] = five_pad
    if parts.get('vocals') and vocals is not None:
        diffs['vocals'] = vocals
    present = [name for name in ('guitar', 'bass', 'rhythm', 'drums',
                                 'keys', 'vocals') if name in diffs]
    if len(present) > 1:
        diffs['band'] = max(diffs.values())
    return diffs


def author_text(value):
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item).strip() for item in value if str(item).strip())
    if value is None:
        return ''
    return str(value).strip()


def song_meta(song_id):
    if song_id == 'nf_thesearch':
        return {'Name': 'The Search', 'Artist': 'NF', 'Album': 'The Search',
                'Year': 2019, 'Genre': 'Hip-Hop/Rap',
                'Charter': ini_value(SEARCH_SOURCE_INI, 'charter') or
                           'Harmonix, Rhythm Authors'}
    try:
        with open(MANIFEST, encoding='utf-8') as f:
            data = json.load(f)
        row = data['Songs'].get(song_id)
        if row:
            meta = dict(row['Song'])
            chart = row.get('Chart') or {}
            meta['Charter'] = author_text(chart.get('Author')) or 'Unknown'
            meta['Difficulty'] = row.get('Difficulty') or {}
            meta['Hidden'] = bool(chart.get('Hidden'))
            return meta
    except Exception:
        pass
    name = song_id.replace('_', ' ').title()
    return {'Name': name, 'Artist': 'Unknown', 'Album': name, 'Year': 0,
            'Genre': 'Rock', 'Charter': 'Unknown'}


def wav_seconds(path):
    try:
        import wave
        w = wave.open(path)
        frames, rate = w.getnframes(), w.getframerate()
        w.close()
        return frames / rate if rate else 0
    except Exception:
        return 0


def build_song(song_id, chart_path):
    folder = os.path.join(OUT, song_id)
    os.makedirs(folder, exist_ok=True)
    res = parse(chart_path)
    tempo = tempo_map(res['tracks'])
    length = int(wav_seconds(os.path.join(STEMS, song_id, 'song.wav')) * 1000)
    if not length:
        length = int(max([wav_seconds(os.path.join(STEMS, song_id, stem + '.wav'))
                          for stem in STEM_NAMES] or [0]) * 1000)
    limit_us = max(0, length) * 1000
    five, drums, pads, keys, vocal = [], None, None, None, None
    for index, track in enumerate(res['tracks']):
        payload = track['payload']
        row = decode_track(payload, index)
        if row is None:
            if vocal is None:
                vocal = vocals.find(payload)
            continue
        kind, difficulties, powers, solos, fills = row
        if kind == 'fiveFret':
            five.append((difficulties, powers, solos))
        elif kind == 'drums' and drums is None:
            drums = (difficulties, powers, fills)
        elif kind == 'fourLanePad' and pads is None:
            pads = (difficulties, powers)
        elif kind == 'fiveLanePad' and keys is None:
            keys = (difficulties, powers)

    tracks = []
    if five:
        tracks.append(('PART GUITAR',
                       note_events(tempo, five[0][0], 0, five_map, limit_us) |
                       sp_events(tempo, five[0][1], 0, limit_us)))
    if len(five) > 1:
        bass = five[2] if len(five) > 2 else five[1]
        tracks.append(('PART BASS',
                       note_events(tempo, bass[0], 1, five_map, limit_us) |
                       sp_events(tempo, bass[1], 1, limit_us)))
    if drums is not None:
        drum_sp = drums[1] or picks(five)
        drum_ticks = sorted({us_to_tick(tempo, note['us'])
                             for notes in drums[0].values() for note in notes
                             if limit_us is None or note['us'] < limit_us})
        tracks.append(('PART DRUMS',
                       drum_events(tempo, drums[0], 9, limit_us) |
                       fill_events(tempo, drums[2], 9, limit_us, drum_ticks) |
                       sp_events(tempo, drum_sp, 9, limit_us)))
    elif pads is not None:
        # The four-lane pad tutorials have no five-fret prefix; they are drums.
        tracks.append(('PART DRUMS',
                       note_events(tempo, pads[0], 9, five_map, limit_us) |
                       sp_events(tempo, picks(five), 9, limit_us)))
    if keys is not None:
        tracks.append(('PART KEYS', note_events(tempo, keys[0], 2, keys_map, limit_us)))
    if vocal is not None:
        tracks.append(('PART VOCALS', vocal_events(tempo, vocal, limit_us)))
    if not tracks:
        # A few tutorials have no note data at all; keep their audio playable.
        tracks.append(('PART GUITAR', set()))
    write_midi(os.path.join(folder, 'notes.mid'), tempo, tracks)

    meta = song_meta(song_id)
    name = str(meta.get('Name', song_id))
    artist = str(meta.get('Artist', 'Unknown'))
    album = str(meta.get('Album', name))
    charter = str(meta.get('Charter') or 'Unknown')
    year = meta.get('Year', 0) or 0
    genre = meta.get('Genre', 'Rock')
    if isinstance(genre, (list, tuple)):
        genre = ', '.join(str(item) for item in genre)
    parts = {
        'guitar': bool(five),
        'bass': len(five) > 1,
        'drums': drums is not None,
        'pads': drums is None and pads is not None,
        'keys': keys is not None,
        'vocals': vocal is not None,
    }
    diffs = expected_diffs(song_id, meta, parts)
    ini = ['[song]', 'name = ' + name, 'artist = ' + artist, 'album = ' + album,
           'year = %s' % year, 'genre = ' + genre, 'charter = ' + charter,
           'icon = ' + ICON_NAME, 'loading_phrase = ' + LOADING_PHRASE]
    for key in ('band', 'guitar', 'bass', 'rhythm', 'drums', 'drums_real',
                'keys', 'vocals'):
        if key in diffs:
            ini.append('%s = %d' % (SEARCH_DIFF_KEYS[key], diffs[key]))
    ini += ['pro_drums = True',
            'preview_start_time = 40000', 'song_length = %d' % length]
    with open(os.path.join(folder, 'song.ini'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(ini) + '\n')

    if song_id == 'nf_thesearch':
        art = os.path.join(ROOT, 'Mods', 'dump', 'thesearch_cover.png')
    else:
        art = os.path.join(ART, song_id + '.png')
    if os.path.exists(art):
        shutil.copyfile(art, os.path.join(folder, 'album.png'))
    for src, icon_file in FOLDER_ICONS:
        if not os.path.exists(src):
            raise RuntimeError('missing icon ' + src)
        shutil.copyfile(src, os.path.join(folder, icon_file))

    made = []
    song_wav = os.path.join(STEMS, song_id, 'song.wav')
    if os.path.exists(song_wav) and os.path.getsize(song_wav) > 1000:
        dst = os.path.join(folder, 'song.ogg')
        if not audio_ready(song_wav, dst):
            ok, err = convert_audio(song_wav, dst)
            if not ok:
                raise RuntimeError('ffmpeg failed for %s song: %s' % (song_id, err))
        made.append('song')
    for stem in STEM_NAMES:
        wav = os.path.join(STEMS, song_id, stem + '.wav')
        if not os.path.exists(wav) or os.path.getsize(wav) < 1000:
            continue
        dst = os.path.join(folder, stem + '.ogg')
        if not audio_ready(wav, dst):
            ok, err = convert_audio(wav, dst)
            if not ok:
                raise RuntimeError('ffmpeg failed for %s %s: %s' % (song_id, stem, err))
        made.append(stem)
    if 'song' not in made:
        # Tutorials have no full mix; make one from the stems that do exist.
        sources = [os.path.join(STEMS, song_id, stem + '.wav') for stem in STEM_NAMES
                   if os.path.exists(os.path.join(STEMS, song_id, stem + '.wav'))
                   and os.path.getsize(os.path.join(STEMS, song_id, stem + '.wav')) > 1000]
        if not sources:
            raise ValueError('no song audio for ' + song_id)
        dst = os.path.join(folder, 'song.ogg')
        if not audio_ready(sources[0], dst):
            ok, err = convert_audio(sources[0], dst, sources)
            if not ok:
                raise RuntimeError('ffmpeg mix failed for %s: %s' % (song_id, err))
        made.append('song')
    sp = 0
    vnotes = 0
    for track_name, events in tracks:
        if track_name == 'PART VOCALS':
            vnotes = sum(1 for tick, order, msg in events
                         if (msg[0] & 0xF0) == 0x90 and 36 <= (msg[1] & 0x7F) <= 84)
            continue
        if track_name not in ('PART GUITAR', 'PART BASS', 'PART DRUMS'):
            continue
        for tick, order, msg in events:
            if (msg[0] & 0xF0) == 0x90 and (msg[1] & 0x7F) == STAR_POWER_NOTE:
                sp += 1
    return song_id, len(tracks), sp, name, artist, '+'.join(made), vnotes


def picks(five):
    return five[0][1] if five else []


def prepare_search():
    """The Search has its own full chart, built from the supplied song folder."""
    folder = os.path.join(STEMS, 'nf_thesearch')
    if not os.path.isdir(folder) or len([p for p in os.listdir(folder) if p.endswith('.wav')]) < 6:
        return None
    return os.path.join(ROOT, 'Mods', 'dump', 'search_game.stsg')


def main(argv=None):
    want = set(argv[1:]) if argv else set()
    jobs = [(os.path.splitext(os.path.basename(p))[0], p)
            for p in sorted(glob.glob(os.path.join(CHARTS, '*.stsg')))]
    nf = prepare_search()
    if nf:
        jobs.append(('nf_thesearch', nf))
    if want:
        jobs = [job for job in jobs if job[0] in want]
    os.makedirs(OUT, exist_ok=True)
    done, failed = 0, []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(build_song, song, path): song for song, path in jobs}
        for future in futures:
            song = futures[future]
            try:
                result = future.result()
                done += 1
                print('%3d/%3d %s tracks=%d starpower=%d vocals=%d %s - %s [%s]' %
                      (done, len(jobs), result[0], result[1], result[2], result[6], result[3],
                       result[4], result[5]), flush=True)
            except Exception as exc:
                failed.append((song, str(exc)))
                print('FAIL', song, exc, flush=True)
    print('built %d of %d, failed %d' % (done, len(jobs), len(failed)))
    for song, error in failed:
        print('FAILED', song, error)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
