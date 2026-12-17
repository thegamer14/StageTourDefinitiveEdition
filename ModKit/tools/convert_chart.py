#!/usr/bin/env python3
"""Convert a Clone Hero / YARG chart (.mid or .chart) into a STAGE TOUR STSG chart.

The output is a full ten-track chart in the game's own format:

    tempo, beat map, sections, venue, guitar, bass, drums,
    lead vocals, four-lane keys, five-lane keys

Notes are stored in microseconds, converted with the chart tempo map.  The
tempo track, the beat map and the sections come from the chart too, so a
120 BPM song gets 120 BPM beat lines.  Missing parts become empty tracks, the
same way the shipped tutorial charts store them.

The album art is decoded with Pillow (including JPEG EXIF rotation), resized
to 512x512 and saved upright at the start of the STSG file.  The game's own
`LoadAlbumArt` reads it from there, so the library shows it the right way up.

Usage:
    python convert_chart.py <notes.mid|notes.chart> <album.png> <out.stsg> [--length-ms N]
"""
import argparse
import io
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from chartformat import parse
import chart_file
import decode_guitar as dg
from midi_chart import read_mid, tick_to_us
import trackprefix
from trackprefix import read_varint, write_varint
from write_notes import (DIFFS, LANE_BASE, GAME_BITS, build_records,
                         encode_block, to_us)
import vocals as vocal_reader

STSG_VERSION = 26071401
CHART_VERSION = 26110701
TPB = 480
HEADER_SIZE = 56
COVER_SIZE = 512
EMPTY_VENUE = b'\x00' * 32
PAD_BITS = [1, 2, 4, 8, 16]
DRUM_KICK = 1
DRUM_SNARE = 2
DRUM_YELLOW_PAD = 4
DRUM_BLUE_PAD = 8
DRUM_GREEN_PAD = 16
DRUM_YELLOW_CYMBAL = 32
DRUM_BLUE_CYMBAL = 64
DRUM_GREEN_CYMBAL = 128
DRUM_TOM_MARKERS = {110: DRUM_YELLOW_PAD, 111: DRUM_BLUE_PAD, 112: DRUM_GREEN_PAD}


# ---------------------------------------------------------------- helpers

def find_track(chart, names):
    """Return the first track whose name matches, in the order given."""
    for want in names:
        want = want.strip().upper()
        for track in chart['tracks']:
            if (track['name'] or '').strip().upper() == want:
                return track
    return None


def normalise_spans(spans):
    """Sort spans and merge any overlap into one span."""
    out = []
    for start, end in sorted(spans):
        if end <= start:
            end = start + 1
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def encode_spans(spans):
    out = bytearray(struct.pack('<I', len(spans)))
    run = 0
    for begin, end in spans:
        if begin < run or end < begin:
            raise ValueError('span list is not in order')
        out += write_varint(begin - run)
        out += write_varint(end - begin)
        run = end
    return bytes(out)


def encode_values(times):
    out = bytearray(struct.pack('<I', len(times)))
    run = 0
    for time in times:
        if time < run:
            raise ValueError('value list is not in order')
        out += write_varint(time - run)
        run = time
    return bytes(out)


def encode_phrases(rows):
    out = bytearray(struct.pack('<I', len(rows)))
    run = 0
    for begin, end, kind in rows:
        if begin < run or end < begin:
            raise ValueError('phrase list is not in order')
        out += write_varint(begin - run)
        out += write_varint(end - begin)
        out.append(kind)
        run = end
    return bytes(out)


def encode_lyrics(rows):
    out = bytearray(struct.pack('<I', len(rows)))
    run = 0
    for time, text in rows:
        if time < run:
            raise ValueError('lyric list is not in order')
        raw = text.encode('utf-8')
        if len(raw) > 255:
            raise ValueError('lyric is too long: ' + text)
        out += write_varint(time - run)
        out.append(len(raw))
        out += raw
        run = time
    return bytes(out)


def encode_spline(rows):
    out = bytearray(struct.pack('<I', len(rows)))
    run = 0
    for time, raw in rows:
        if time < run:
            raise ValueError('spline list is not in order')
        out += write_varint(time - run)
        out.append(raw & 0xFF)
        run = time
    return bytes(out)


# ---------------------------------------------------------------- cover art

def make_cover(album_path, size=COVER_SIZE):
    """Return an upright square PNG for the song chart."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        data = open(album_path, 'rb').read()
        if data[:8] != b'\x89PNG\r\n\x1a\n':
            raise SystemExit('Pillow is needed to convert non-PNG album art: ' + album_path)
        width, height = struct.unpack('>II', data[16:24])
        if width != size or height != size:
            raise SystemExit('Pillow is needed to resize album art to %dx%d' % (size, size))
        return data

    with Image.open(album_path) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode == 'P' and 'transparency' in image.info:
            image = image.convert('RGBA')
        elif image.mode in ('RGBA', 'LA'):
            image = image.convert('RGBA')
        else:
            image = image.convert('RGB')
        if image.size != (size, size):
            image = image.resize((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        image.save(buf, format='PNG')
        return buf.getvalue()


# ---------------------------------------------------------------- tempo/map

def build_tempo_track(chart):
    """Tempo list plus time signatures, in the game's TempoTrack layout."""
    entries = []
    for tick, usec in sorted(chart['tempos']):
        if entries and entries[-1][0] == tick:
            entries[-1] = (tick, int(usec))
        else:
            entries.append((tick, int(usec)))
    if not entries or entries[0][0] != 0:
        entries.insert(0, (0, 500000))
    elif entries[0][1] != 500000:
        # Shipped charts start with the default 500000 tempo entry.
        entries.insert(0, (0, 500000))

    sigs = []
    for tick, num, denpow in sorted(chart.get('timesigs') or []):
        if sigs and sigs[-1][0] == tick:
            sigs[-1] = (tick, int(num), int(denpow))
        else:
            sigs.append((tick, int(num), int(denpow)))
    if not sigs or sigs[0][0] != 0:
        sigs.insert(0, (0, 4, 2))

    scale = TPB / float(chart['division'])
    out = bytearray(struct.pack('<I', len(entries)))
    previous = 0
    for tick, usec in entries:
        scaled = int(round(tick * scale))
        if scaled < previous:
            scaled = previous
        out += write_varint(scaled - previous)
        out += struct.pack('<i', usec)
        previous = scaled

    out += struct.pack('<I', len(sigs))
    previous = 0
    for tick, num, denpow in sigs:
        scaled = int(round(tick * scale))
        if scaled < previous:
            scaled = previous
        if not (1 <= num <= 32 and 0 <= denpow <= 7):
            raise ValueError('bad time signature %d/%d' % (num, 2 ** denpow))
        out += write_varint(scaled - previous)
        out.append(num)
        out.append(denpow)
        previous = scaled

    real = next((usec for tick, usec in entries if tick == 0 and usec != 500000),
                entries[0][1])
    bpm = int(round(60_000_000.0 / real))
    return bytes(out), entries, sigs, bpm


def build_beat_map(chart, end_us, sigs):
    """One entry per beat: (cumulative us, 0 on a measure start else 1)."""
    division = chart['division']
    points = []
    for tick, num, denpow in sigs:
        if points and points[-1][0] == tick:
            points[-1] = (tick, int(num), int(denpow))
        else:
            points.append((tick, int(num), int(denpow)))
    if not points or points[0][0] != 0:
        points.insert(0, (0, 4, 2))

    out = bytearray()
    previous_us = 0
    count = 0
    point_index = 0
    measure_len = 4
    beats_in_measure = 0
    beat = 0
    while True:
        tick = beat * division
        us = tick_to_us(chart['tempos'], division, tick)
        if beat > 0 and us > end_us:
            break
        while point_index < len(points) and points[point_index][0] <= tick:
            _, num, denpow = points[point_index]
            point_index += 1
            measure_len = max(1, int(round(num * 4.0 / (2 ** denpow))))
            beats_in_measure = 0
        flag = 0 if beats_in_measure == 0 else 1
        out += write_varint(us - previous_us)
        out.append(flag)
        previous_us = us
        count += 1
        beats_in_measure = (beats_in_measure + 1) % measure_len
        beat += 1
        if count > 2_000_000:
            break
    return struct.pack('<I', count) + bytes(out), count


# ---------------------------------------------------------------- sections

def build_sections(chart):
    """Section names from section and Rock Band prc text events.

    Charts with no section markers get one default section at time 0 so the
    game's vocal logic always has a section to index.
    """
    rows = []
    for track in chart['tracks']:
        for tick, text in track['lyrics']:
            raw = (text or '').strip()
            if not (raw.startswith('[') and raw.endswith(']')):
                continue
            inner = raw[1:-1].strip()
            low = inner.lower()
            if low.startswith('section '):
                name = inner[len('section '):].strip()
            elif low.startswith('section_'):
                name = inner[len('section_'):].strip()
            elif low.startswith('prc_'):
                name = inner[len('prc_'):].replace('_', ' ').strip().title()
            else:
                continue
            if not name:
                continue
            if not low.startswith('prc_'):
                name = name[0].upper() + name[1:]
            us = tick_to_us(chart['tempos'], chart['division'], tick)
            rows.append((us, name))
    rows.sort(key=lambda row: (row[0], row[1]))
    rows = [row for index, row in enumerate(rows)
            if index == 0 or row != rows[index - 1]]
    if not rows:
        rows.append((0, 'Song'))
    out = bytearray(struct.pack('<I', len(rows)))
    previous = 0
    for us, name in rows:
        if us < previous:
            raise ValueError('section list is not in order')
        data = name.encode('utf-8')
        if len(data) > 255:
            raise ValueError('section name is too long: ' + name)
        out += write_varint(us - previous)
        out.append(len(data))
        out += data
        previous = us
    return bytes(out), len(rows)


# ---------------------------------------------------------------- five fret

def collect_five(division, track, diff, bits):
    """Return one list of (lane mask, hold ticks) per tick."""
    base = LANE_BASE[diff]
    click = division // 8
    by_tick = {}
    for start, number, end in track['notes']:
        if not base <= number <= base + len(bits) - 1:
            continue
        lane = bits[number - base]
        hold = end - start
        if hold <= click:
            hold = 0
        by_tick.setdefault(start, []).append((lane, hold))
    return by_tick


def collect_powers(chart, track, number=116):
    spans = []
    for start, note, end in track['notes']:
        if note != number:
            continue
        begin = tick_to_us(chart['tempos'], chart['division'], start)
        finish = tick_to_us(chart['tempos'], chart['division'], end)
        if finish > begin:
            spans.append((begin, finish))
    return normalise_spans(spans)


def build_five_fret(chart, track):
    blocks = bytearray()
    counts = []
    for diff in DIFFS:
        by_tick = collect_five(chart['division'], track, diff, GAME_BITS)
        records = (to_us(chart, build_records(by_tick, chart['division'] // 3 + 1))
                   if by_tick else [])
        blocks += encode_block(records)
        counts.append(len(records))
    lists = trackprefix.empty()
    lists['Powers'] = collect_powers(chart, track)
    prefix = trackprefix.encode(lists)
    return prefix + bytes(blocks), counts


def build_pad(chart, track):
    """Five-lane pad track: one Powers span list, one empty list, four blocks."""
    blocks = bytearray()
    counts = []
    for diff in DIFFS:
        by_tick = collect_five(chart['division'], track, diff, PAD_BITS)
        records = (to_us(chart, build_records(by_tick, 0))
                   if by_tick else [])
        blocks += encode_block(records)
        counts.append(len(records))
    prefix = encode_spans(collect_powers(chart, track)) + struct.pack('<I', 0)
    return prefix + bytes(blocks), counts


# ---------------------------------------------------------------- drums

def encode_drum_block(records):
    out = bytearray(struct.pack('<I', len(records)))
    previous = 0
    for record in records:
        out += write_varint(record['t'] - previous)
        out.append(record['lane'] & 0xFF)
        out.append(0)  # dynamics: normal
        previous = record['t']
    return bytes(out)


def drum_tom_spans(track):
    spans = {number: [] for number in DRUM_TOM_MARKERS}
    for start, number, end in track['notes']:
        if number in spans:
            spans[number].append((start, end))
    return spans


def marker_covers(spans, tick):
    for start, end in spans:
        if start <= tick and (tick < end or (start == end and tick == start)):
            return True
    return False


def build_fill_spans(chart, track):
    ticks = sorted({(start, end) for start, number, end in track['notes']
                    if number == 120 and end > start})
    spans = [(tick_to_us(chart['tempos'], chart['division'], start),
              tick_to_us(chart['tempos'], chart['division'], end))
             for start, end in ticks]
    return normalise_spans(spans)


def build_drums(chart, track):
    fill_rows = build_fill_spans(chart, track)
    span_lists = [encode_spans([]) for _ in range(len(dg.DRUM_SPAN_LISTS))]
    span_lists[dg.DRUM_ACTIVATIONS] = encode_spans(fill_rows)
    prefix = b''.join(span_lists) + struct.pack('<I', 0) * 3
    tom_spans = drum_tom_spans(track)

    blocks = bytearray()
    counts = []
    for diff in DIFFS:
        base = LANE_BASE[diff]
        by_tick = {}
        for start, number, end in track['notes']:
            if not base <= number <= base + 5:
                continue
            if number == base + 0:
                lane = DRUM_KICK
            elif number == base + 1:
                lane = DRUM_SNARE
            elif number == base + 2:
                lane = (DRUM_YELLOW_PAD if marker_covers(tom_spans[110], start)
                        else DRUM_YELLOW_CYMBAL)
            elif number == base + 3:
                lane = (DRUM_BLUE_PAD if marker_covers(tom_spans[111], start)
                        else DRUM_BLUE_CYMBAL)
            elif number == base + 4:
                lane = (DRUM_GREEN_PAD if marker_covers(tom_spans[112], start)
                        else DRUM_GREEN_CYMBAL)
            else:
                lane = DRUM_GREEN_PAD
            by_tick.setdefault(start, []).append(lane)

        records = []
        for tick in sorted(by_tick):
            mask = 0
            for lane in by_tick[tick]:
                mask |= lane
            records.append({'tick': tick, 'lane': mask, 'hold': 0})
        records = to_us(chart, records)
        blocks += encode_drum_block(records)
        counts.append(len(records))
    return bytes(prefix) + bytes(blocks) + struct.pack('<I', 0), counts, len(fill_rows)


# ---------------------------------------------------------------- vocals

def build_vocals(chart, track):
    """Lead vocal track with lyrics, pitch spline, phrases and percussion."""
    lyrics_at = {}
    for tick, text in track['lyrics']:
        if (text or '').startswith('['):
            continue
        if tick not in lyrics_at:
            lyrics_at[tick] = text

    notes = []
    for start, number, end in track['notes']:
        if number in (105, 116):
            continue
        if not 36 <= number <= 84:
            continue
        text = lyrics_at.get(start, '')
        talkie = text.endswith('#')
        if talkie:
            text = text[:-1]
        if not text:
            # A pitch change inside a syllable has no new lyric.
            if not notes:
                continue
            text = '+'
        pitch = 0 if talkie else max(0, min(127, number))
        notes.append((start, end, pitch, text))

    notes.sort()
    lyric_rows = []
    spline_rows = []
    for start, end, pitch, text in notes:
        start_us = tick_to_us(chart['tempos'], chart['division'], start)
        end_us = tick_to_us(chart['tempos'], chart['division'], end)
        if end_us <= start_us:
            end_us = start_us + 1
        lyric_rows.append((start_us, text))
        spline_rows.append((start_us, 0x80 | pitch))
        spline_rows.append((end_us, pitch))
    spline_rows.sort(key=lambda row: (row[0], 0 if row[1] < 0x80 else 1))

    phrase_rows = []
    power_rows = []
    range_rows = []
    lyric_shift_times = []
    playable_percussion = []
    sound_only_percussion = []
    for start, number, end in track['notes']:
        if number == 105:
            begin = tick_to_us(chart['tempos'], chart['division'], start)
            finish = tick_to_us(chart['tempos'], chart['division'], end)
            if finish > begin:
                phrase_rows.append((begin, finish, 0))
        elif number == 116:
            begin = tick_to_us(chart['tempos'], chart['division'], start)
            finish = tick_to_us(chart['tempos'], chart['division'], end)
            if finish > begin:
                power_rows.append((begin, finish))
        elif number == 0:
            begin = tick_to_us(chart['tempos'], chart['division'], start)
            finish = tick_to_us(chart['tempos'], chart['division'], end)
            if finish > begin:
                range_rows.append((begin, finish))
        elif number == 1:
            lyric_shift_times.append(tick_to_us(chart['tempos'], chart['division'], start))
        elif number == 96:
            playable_percussion.append(tick_to_us(chart['tempos'], chart['division'], start))
        elif number == 97:
            sound_only_percussion.append(tick_to_us(chart['tempos'], chart['division'], start))

    phrase_rows.sort()
    power_rows = normalise_spans(power_rows)
    range_rows = normalise_spans(range_rows)
    lyric_shift_times = sorted(set(lyric_shift_times))
    playable_percussion = sorted(set(playable_percussion))
    sound_only_percussion = sorted(set(sound_only_percussion))

    powered = []
    for begin, end, kind in phrase_rows:
        if any(a <= begin < b for a, b in power_rows):
            kind = 1
        powered.append((begin, end, kind))

    out = bytearray()
    out += encode_phrases(powered)            # VocalPhrases 1
    out += encode_phrases([])                 # VocalPhrases 2 (lead)
    out += encode_spans(range_rows)           # RangeShifts
    out += encode_values(lyric_shift_times)   # LyricShifts
    out += encode_spans(power_rows)           # PowerWindows
    out += encode_spans(power_rows)           # PowerPhrases
    out += struct.pack('<I', 0)               # TuningInMidiCents
    out += encode_lyrics(lyric_rows)          # Lyrics, part 0
    out += encode_spline(spline_rows)         # NoteSpline, part 0
    out += encode_values(playable_percussion)
    out += encode_values(sound_only_percussion)
    out += struct.pack('<I', 0)               # KeySignatures
    stats = {
        'lyrics': len(lyric_rows),
        'spline': len(spline_rows),
        'phrases': len(powered),
        'power': len(power_rows),
    }
    return bytes(out), stats


# ---------------------------------------------------------------- convert

def _note_range(chart):
    first = None
    last = 0
    division = chart['division']
    for track in chart['tracks']:
        name = (track['name'] or '').strip().upper()
        if name not in ('PART GUITAR', 'T1 GEMS', 'PART GUITAR COOP',
                        'PART BASS', 'PART RHYTHM', 'PART BASS COOP',
                        'PART DRUMS', 'PART KEYS', 'PART VOCALS'):
            continue
        for start, number, end in track['notes']:
            begin_us = tick_to_us(chart['tempos'], division, start)
            end_us = tick_to_us(chart['tempos'], division, end)
            if first is None or begin_us < first:
                first = begin_us
            if end_us > last:
                last = end_us
    return first, last


def read_chart_file(path):
    """Read a MIDI or .chart file, chosen by extension and file header."""
    ext = os.path.splitext(path)[1].lower()
    if ext == '.chart':
        return chart_file.read_chart(path)
    if ext in ('.mid', '.midi'):
        return read_mid(path)
    try:
        with open(path, 'rb') as handle:
            head = handle.read(4)
    except OSError:
        head = b''
    if head == b'MThd':
        return read_mid(path)
    return chart_file.read_chart(path)


def convert(midi_path, album_path, out_path, length_ms=None, chart=None):
    """Convert one MIDI or .chart file and cover image into an STSG file."""
    if chart is None:
        chart = read_chart_file(midi_path)
    if not os.path.exists(album_path):
        raise SystemExit('album art not found: ' + album_path)

    guitar = find_track(chart, ['PART GUITAR', 'T1 GEMS', 'PART GUITAR COOP'])
    bass = find_track(chart, ['PART BASS', 'PART RHYTHM', 'PART BASS COOP'])
    drums = find_track(chart, ['PART DRUMS'])
    keys = find_track(chart, ['PART KEYS'])
    vocal = find_track(chart, ['PART VOCALS'])

    first_note, last_note = _note_range(chart)
    length_us = int(length_ms * 1000) if length_ms else 0
    end_us = max(last_note, length_us)

    tempo_payload, tempo_entries, sigs, bpm = build_tempo_track(chart)
    beat_payload, beat_count = build_beat_map(chart, end_us, sigs)
    sections_payload, section_count = build_sections(chart)

    payloads = [tempo_payload, beat_payload, sections_payload, EMPTY_VENUE]
    stats = {
        'bpm': bpm,
        'sections': section_count,
        'beats': beat_count,
        'first_note_us': first_note or 0,
        'last_note_us': last_note,
        'guitar': None,
        'bass': None,
        'drums': None,
        'drum_fills': 0,
        'vocals': None,
        'keys': None,
        'song_meta': chart.get('song') or {},
    }
    if guitar is not None:
        payload, counts = build_five_fret(chart, guitar)
        payloads.append(payload)
        stats['guitar'] = counts
    else:
        payloads.append(b'')
    if bass is not None:
        payload, counts = build_five_fret(chart, bass)
        payloads.append(payload)
        stats['bass'] = counts
    else:
        payloads.append(b'')
    if drums is not None:
        payload, counts, fills = build_drums(chart, drums)
        payloads.append(payload)
        stats['drums'] = counts
        stats['drum_fills'] = fills
    else:
        payloads.append(b'')
    if vocal is not None:
        payload, vocal_stats = build_vocals(chart, vocal)
        payloads.append(payload)
        stats['vocals'] = vocal_stats
    else:
        payloads.append(b'')
    payloads.append(b'')  # four-lane pad has no Clone Hero track
    if keys is not None:
        payload, counts = build_pad(chart, keys)
        payloads.append(payload)
        stats['keys'] = counts
    else:
        payloads.append(b'')
    if len(payloads) != 10:
        raise AssertionError('chart must have ten tracks')

    cover = make_cover(album_path)
    if cover[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('album art did not encode to a PNG')

    body = bytearray(b'STct' + struct.pack('<IIQ', CHART_VERSION, TPB, 0))
    for payload in payloads:
        body += b'STtk' + struct.pack('<I', len(payload)) + payload
    chart_offset = HEADER_SIZE + len(cover)
    header = b'STSG' + struct.pack('<IQQQQqQ', STSG_VERSION, HEADER_SIZE,
                                   len(cover), chart_offset, len(body), -1, 0)
    data = header + cover + bytes(body)
    if len(data) - chart_offset != len(body):
        raise AssertionError('chart offset mismatch')

    tmp = out_path + '.tmp'
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(tmp, 'wb') as handle:
        handle.write(data)
    os.replace(tmp, out_path)

    # Read back with our readers and check every track.
    parsed = parse(out_path)
    if len(parsed['tracks']) != 10:
        raise AssertionError('readback found %d tracks' % len(parsed['tracks']))
    for index, (want, got) in enumerate(zip(payloads, parsed['tracks'])):
        if got['payload'] != want:
            raise AssertionError('track %d does not read back the same' % index)
    stored_cover = data[HEADER_SIZE:chart_offset]
    if stored_cover != cover:
        raise AssertionError('cover does not read back the same')

    if stats['guitar'] is not None:
        pre, chain = dg.read_track_blocks(parsed['tracks'][4]['payload'])
        if [item[1] for item in chain] != stats['guitar']:
            raise AssertionError('guitar counts changed on readback')
    if stats['bass'] is not None:
        pre, chain = dg.read_track_blocks(parsed['tracks'][5]['payload'])
        if [item[1] for item in chain] != stats['bass']:
            raise AssertionError('bass counts changed on readback')
    if stats['drums'] is not None:
        pre, chain = dg.read_drum_track(parsed['tracks'][6]['payload'])
        if [item[1] for item in chain] != stats['drums']:
            raise AssertionError('drum counts changed on readback')
    if stats['vocals'] is not None:
        decoded = vocal_reader.decode(parsed['tracks'][7]['payload'])
        if decoded.end != len(parsed['tracks'][7]['payload']):
            raise AssertionError('vocal track has a tail')
    if stats['keys'] is not None:
        counts = read_pad_counts(parsed['tracks'][9]['payload'])
        if counts != stats['keys']:
            raise AssertionError('key counts changed on readback')

    import hashlib
    stats.update({
        'path': out_path,
        'size': len(data),
        'chart_len': len(body),
        'cover_len': len(cover),
        'cover_md5': hashlib.md5(cover).hexdigest(),
        'has_guitar': guitar is not None,
        'has_bass': bass is not None,
        'has_drums': drums is not None,
        'has_keys': keys is not None,
        'has_vocals': vocal is not None,
    })
    return stats


def read_pad_counts(payload):
    """Read the four note counts of a pad track payload."""
    pos = 0
    count = struct.unpack_from('<I', payload, pos)[0]
    pos += 4
    for _ in range(count):
        _, pos = read_varint(payload, pos)
        _, pos = read_varint(payload, pos)
    second = struct.unpack_from('<I', payload, pos)[0]
    pos += 4
    if second != 0:
        raise ValueError('pad second list is not empty')
    counts = []
    for _ in range(4):
        count = struct.unpack_from('<I', payload, pos)[0]
        _, pos = dg.decode_block(payload, pos, count)
        counts.append(count)
    if pos != len(payload):
        raise ValueError('pad blocks end at %d, payload is %d' % (pos, len(payload)))
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Convert a Clone Hero / YARG chart (.mid or .chart) to a STAGE TOUR STSG chart.')
    parser.add_argument('midi', help='Clone Hero / YARG notes.mid or notes.chart')
    parser.add_argument('album', help='album art image (PNG or JPEG)')
    parser.add_argument('out', help='output .stsg file')
    parser.add_argument('--length-ms', type=int, default=None,
                        help='song audio length in ms, used for the beat map')
    args = parser.parse_args(argv)

    stats = convert(args.midi, args.album, args.out, args.length_ms)
    print('wrote', args.out, 'size', stats['size'])
    print('tempo %s BPM, %d beat(s), %d section(s)' %
          (stats['bpm'], stats['beats'], stats['sections']))
    print('cover %d bytes md5 %s' % (stats['cover_len'], stats['cover_md5']))
    print('guitar', stats['guitar'], 'bass', stats['bass'],
          'drums', stats['drums'], 'fills', stats['drum_fills'])
    print('vocals', stats['vocals'], 'keys', stats['keys'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
