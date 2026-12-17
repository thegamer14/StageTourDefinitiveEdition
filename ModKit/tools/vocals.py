"""Decode the game's VocalsTrack payload.

The layout is from `VocalsTrack.LoadLeadFromDat` at RVA 0x4c4fde0:

    PhraseList1       u32 count, then (varint startDelta, varint length, byte type)
    PhraseList2       same (lead, one part) -- HarmonyLines (pairs) when 3 parts
    RangeShifts       u32 count, then (varint startDelta, varint length)
    LyricShifts       u32 count, then (varint timeDelta)
    PowerWindows      u32 count, then (varint startDelta, varint length)
    PowerPhrases      u32 count, then (varint startDelta, varint length)
    Tuning            u32
    for each part:
        Lyrics        u32 count, then (varint timeDelta, byte len, UTF-8)
        NoteSpline    u32 count, then (varint timeDelta, byte rawValue)
    PlayablePercussion u32 count, then (varint timeDelta)
    SoundOnlyPercussion u32 count, then (varint timeDelta)
    KeySignatures     u32 count, then (int64 time, int64 key, byte mode)

A spline point raw value keeps the vocal state in bit 7 and the pitch in
bits 0-6: 0xB2 is pitch 50 with state On, 0x32 is pitch 50 with state Off.
"""
import struct

from trackprefix import read_varint


class VocalTrack:
    def __init__(self):
        self.phrases1 = []
        self.phrases2 = []
        self.harmony_lines = []
        self.range_shifts = []
        self.lyric_shifts = []
        self.power_windows = []
        self.power_phrases = []
        self.tuning = 0
        self.parts = []
        self.playable_percussion = []
        self.sound_only_percussion = []
        self.key_signatures = []
        self.end = 0


def u32(payload, pos):
    return struct.unpack_from('<I', payload, pos)[0], pos + 4


def span_list(payload, pos):
    count, pos = u32(payload, pos)
    run = 0
    rows = []
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        length, pos = read_varint(payload, pos)
        run += delta
        rows.append((run, run + length))
        run += length
    return rows, pos


def value_list(payload, pos):
    count, pos = u32(payload, pos)
    run = 0
    rows = []
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        run += delta
        rows.append(run)
    return rows, pos


def phrase_list(payload, pos):
    count, pos = u32(payload, pos)
    run = 0
    rows = []
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        length, pos = read_varint(payload, pos)
        kind = payload[pos]
        pos += 1
        run += delta
        rows.append((run, run + length, kind))
        run += length
    return rows, pos


def lyric_list(payload, pos):
    count, pos = u32(payload, pos)
    run = 0
    rows = []
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        run += delta
        size = payload[pos]
        pos += 1
        text = payload[pos:pos + size].decode('utf-8')
        pos += size
        rows.append((run, text))
    return rows, pos


def spline_list(payload, pos):
    count, pos = u32(payload, pos)
    run = 0
    rows = []
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        run += delta
        rows.append((run, payload[pos]))
        pos += 1
    return rows, pos


def key_list(payload, pos):
    count, pos = u32(payload, pos)
    rows = []
    for _ in range(count):
        if pos + 17 > len(payload):
            raise ValueError('key signature runs past the end')
        time, key = struct.unpack_from('<qq', payload, pos)
        mode = payload[pos + 16]
        pos += 17
        rows.append((time, key, mode))
    return rows, pos


def decode(payload, parts=1):
    """Decode a vocal track with the given number of parts (1 lead, 3 harmony)."""
    track = VocalTrack()
    pos = 0
    track.phrases1, pos = phrase_list(payload, pos)
    if parts == 1:
        track.phrases2, pos = phrase_list(payload, pos)
    else:
        track.harmony_lines, pos = span_list(payload, pos)
    track.range_shifts, pos = span_list(payload, pos)
    track.lyric_shifts, pos = value_list(payload, pos)
    track.power_windows, pos = span_list(payload, pos)
    track.power_phrases, pos = span_list(payload, pos)
    track.tuning, pos = u32(payload, pos)
    for _ in range(parts):
        lyrics, pos = lyric_list(payload, pos)
        spline, pos = spline_list(payload, pos)
        track.parts.append({'lyrics': lyrics, 'spline': spline})
    track.playable_percussion, pos = value_list(payload, pos)
    track.sound_only_percussion, pos = value_list(payload, pos)
    track.key_signatures, pos = key_list(payload, pos)
    track.end = pos
    return track


def find(payload):
    """Try 1 to 3 parts and return the decode that uses the whole payload."""
    for parts in (1, 3):
        try:
            track = decode(payload, parts)
        except Exception:
            continue
        if track.end == len(payload) and track.parts and track.parts[0]['lyrics']:
            return track
    return None


def chart_notes(track, limit_us=None):
    """Turn part 0 into (start_us, end_us, pitch, lyric) notes.

    An On point with no lyric is a pitch change inside a syllable, so its
    lyric is `+` (a slide).  An empty lyric is also written as `+`.
    """
    if not track.parts:
        return []
    part = track.parts[0]
    lyric_at = {}
    for us, text in part['lyrics']:
        if us not in lyric_at:
            lyric_at[us] = text
    notes = []
    current = None

    def close(end_us):
        nonlocal current
        if current is None:
            return
        start_us, note_pitch, text = current
        if end_us <= start_us:
            end_us = start_us + 1
        if limit_us is not None:
            if start_us >= limit_us:
                current = None
                return
            end_us = min(end_us, limit_us)
        notes.append((start_us, end_us, note_pitch, text or '+'))
        current = None

    for us, raw in part['spline']:
        if raw & 0x80:
            close(us)
            text = lyric_at.get(us)
            current = (us, raw & 0x7F, '+' if text is None else text)
        elif current is not None and current[1] == (raw & 0x7F):
            close(us)
    last = part['spline'][-1][0] + 1 if part['spline'] else 1
    close(limit_us if limit_us is not None else last)
    return notes
