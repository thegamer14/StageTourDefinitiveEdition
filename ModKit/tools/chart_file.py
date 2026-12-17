#!/usr/bin/env python3
"""Read a Clone Hero / YARG .chart text file.

The returned dictionary has the same shape as midi_chart.read_mid, so the
existing STSG converter can use either source:

    {
      'format': 'chart',
      'division': resolution,
      'tempos': [(tick, microseconds_per_beat), ...],
      'timesigs': [(tick, numerator, denominator_power), ...],
      'tracks': [
        {'name': 'PART GUITAR', 'notes': [(start, number, end), ...],
         'lyrics': [(tick, text), ...]},
        ...
      ],
      'song': {'name': ..., 'artist': ..., ...},
    }

The .chart format stores notes as text events.  This reader maps the
Clone Hero / YARG sections to the MIDI track names and note numbers that
convert_chart.py already understands:

  Single -> PART GUITAR, DoubleGuitar -> PART GUITAR COOP,
  DoubleBass -> PART BASS, DoubleRhythm -> PART RHYTHM,
  Keyboard -> PART KEYS, Drums -> PART DRUMS.

Five-fret open notes (lane 7) become green notes, as Moonscraper does when it
exports a .chart to MIDI.  Forced and tap modifiers (lanes 5 and 6) are
skipped.  Drum lanes 2, 3 and 4 are toms unless the matching cymbal modifier
(66, 67 or 68) is present; tom markers 110, 111 and 112 tell convert_chart.py
to use the pad lanes.  Drum fills (S 64) become note 120 spans.

The .chart format has lyrics and phrase markers but no vocal pitch track.
Each lyric becomes an unpitched (talkie) vocal note, with a phrase span from
phrase_start to phrase_end (or the next phrase_start when phrase_end is
missing).
"""
import re

from write_notes import DIFFS, LANE_BASE

DIFFICULTIES = {name: index for index, name in enumerate(DIFFS)}

INSTRUMENTS = {
    'Single': 'PART GUITAR',
    'DoubleGuitar': 'PART GUITAR COOP',
    'DoubleBass': 'PART BASS',
    'DoubleRhythm': 'PART RHYTHM',
    'Keyboard': 'PART KEYS',
    'Drums': 'PART DRUMS',
}

# Extra names used by some older charts.
LEGACY_INSTRUMENTS = {
    'Guitar': 'PART GUITAR',
    'Bass': 'PART BASS',
    'Rhythm': 'PART RHYTHM',
    'Keys': 'PART KEYS',
}

# Drum note numbers in .chart files.
DRUM_KICK = 0
DRUM_RED = 1
DRUM_YELLOW = 2
DRUM_BLUE = 3
DRUM_GREEN = 4
DRUM_GREEN_5LANE = 5
DRUM_DOUBLE_KICK = 32
DRUM_YELLOW_CYMBAL = 66
DRUM_BLUE_CYMBAL = 67
DRUM_GREEN_CYMBAL = 68

TOM_MARKERS = {
    DRUM_YELLOW: 110,
    DRUM_BLUE: 111,
    DRUM_GREEN: 112,
}

NOTE_RE = re.compile(r'^(\d+)\s*=\s*([A-Za-z]+)\s*(.*)$')
EVENT_RE = re.compile(r'^(\d+)\s*=\s*E\s+(.*)$')
KV_RE = re.compile(r'^([^=]+?)\s*=\s*(.*)$')


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        value = value[1:-1]
        value = value.replace('\\"', '"').replace('\\\\', '\\')
    return value


def _read_sections(text):
    """Return {section name: [lines]} for the first copy of each section."""
    sections = {}
    current = None
    seen = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('[') and line.endswith(']'):
            name = line[1:-1].strip()
            if name in seen:
                current = None
            else:
                seen.add(name)
                sections[name] = []
                current = name
            continue
        if line in ('{', '}'):
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def _parse_song(lines):
    values = {}
    for line in lines:
        match = KV_RE.match(line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        values[key] = _unquote(match.group(2))
    return values


def _parse_sync(lines):
    tempos = {}
    timesigs = {}
    for line in lines:
        match = NOTE_RE.match(line)
        if not match:
            continue
        tick = int(match.group(1))
        kind = match.group(2).upper()
        rest = match.group(3).strip().split()
        if not rest:
            continue
        if kind == 'B':
            try:
                value = float(rest[0])
            except ValueError:
                continue
            if value <= 0:
                continue
            # Standard .chart files store milli-BPM (137000 = 137 BPM).
            # Accept plain BPM too for older hand-written charts.
            if value < 1000:
                value *= 1000.0
            usec = int(round(60_000_000_000.0 / value))
            if usec > 0:
                tempos[tick] = usec
        elif kind == 'TS':
            try:
                num = int(rest[0])
                denpow = int(rest[1]) if len(rest) > 1 else 2
            except ValueError:
                continue
            if 1 <= num <= 32 and 0 <= denpow <= 7:
                timesigs[tick] = (num, denpow)
    return (sorted(tempos.items()),
            [(tick, num, denpow) for tick, (num, denpow) in sorted(timesigs.items())])


def _normalise_event_text(text):
    text = _unquote(text)
    # The .chart spec allows [event] as another spelling of event.
    if text.startswith('[') and text.endswith(']'):
        inner = text[1:-1].strip()
        if (inner.startswith('section ') or inner.startswith('section_') or
                inner.startswith('prc_') or inner in
                ('phrase_start', 'phrase_end', 'coda', 'end') or
                inner.startswith('lyric ')):
            text = inner
    return text


def _parse_events(lines):
    sections = []
    lyrics = []
    phrases = []
    max_tick = 0
    for line in lines:
        match = EVENT_RE.match(line)
        if not match:
            continue
        tick = int(match.group(1))
        max_tick = max(max_tick, tick)
        text = _normalise_event_text(match.group(2))
        section_name = None
        for prefix in ('section ', 'section_', 'prc_'):
            if text.startswith(prefix):
                section_name = text[len(prefix):].strip()
                break
        if section_name is not None:
            if section_name:
                sections.append((tick, '[section ' + section_name + ']'))
        elif text == 'phrase_start':
            phrases.append((tick, 'start'))
        elif text == 'phrase_end':
            phrases.append((tick, 'end'))
        elif text.startswith('lyric '):
            lyric = text[len('lyric '):]
            if lyric:
                lyrics.append((tick, lyric))
    return sections, lyrics, phrases, max_tick


def _parse_section(lines):
    notes = []
    spans = []
    for line in lines:
        match = NOTE_RE.match(line)
        if not match:
            continue
        tick = int(match.group(1))
        kind = match.group(2).upper()
        rest = match.group(3).strip().split()
        if not rest:
            continue
        if kind == 'N':
            try:
                value = int(rest[0])
                length = int(rest[1]) if len(rest) > 1 else 0
            except ValueError:
                continue
            notes.append((tick, value, max(0, length)))
        elif kind == 'S':
            try:
                value = int(rest[0])
                length = int(rest[1]) if len(rest) > 1 else 0
            except ValueError:
                continue
            spans.append((tick, value, max(0, length)))
    return notes, spans


def _section_key(name):
    for diff in DIFFICULTIES:
        if name.startswith(diff):
            rest = name[len(diff):]
            if rest in INSTRUMENTS:
                return diff, INSTRUMENTS[rest]
            if rest in LEGACY_INSTRUMENTS:
                return diff, LEGACY_INSTRUMENTS[rest]
    return None


def _build_five_fret(diff, notes, spans):
    base = LANE_BASE[diff]
    out = []
    for tick, value, length in notes:
        if 0 <= value <= 4:
            lane = value
        elif value == 7:
            lane = 0  # open note -> green
        else:
            continue  # forced (5), tap (6) and other modifiers
        out.append((tick, base + lane, tick + length))
    for tick, value, length in spans:
        if value == 2 and length > 0:
            out.append((tick, 116, tick + length))
    return out


def _build_drums(diff, notes, spans):
    base = LANE_BASE[diff]
    cymbals = set()
    for tick, value, _length in notes:
        if value in (DRUM_YELLOW_CYMBAL, DRUM_BLUE_CYMBAL, DRUM_GREEN_CYMBAL):
            cymbals.add((tick, value))

    out = []
    playable = False
    for tick, value, _length in notes:
        if value == DRUM_KICK or value == DRUM_DOUBLE_KICK:
            lane = 0
        elif value == DRUM_RED:
            lane = 1
        elif value == DRUM_YELLOW:
            lane = 2
            if (tick, DRUM_YELLOW_CYMBAL) not in cymbals:
                out.append((tick, TOM_MARKERS[DRUM_YELLOW], tick))
        elif value == DRUM_BLUE:
            lane = 3
            if (tick, DRUM_BLUE_CYMBAL) not in cymbals:
                out.append((tick, TOM_MARKERS[DRUM_BLUE], tick))
        elif value == DRUM_GREEN:
            lane = 4
            if (tick, DRUM_GREEN_CYMBAL) not in cymbals:
                out.append((tick, TOM_MARKERS[DRUM_GREEN], tick))
        elif value == DRUM_GREEN_5LANE:
            lane = 5
        else:
            continue
        playable = True
        out.append((tick, base + lane, tick))
    for tick, value, length in spans:
        if value == 64:
            out.append((tick, 120, tick + max(1, length)))
    return out, playable


def _build_vocals(lyrics, phrase_events, max_tick):
    if not lyrics:
        return None
    phrases = []
    open_start = None
    phrase_events = sorted(phrase_events, key=lambda item: item[0])
    for tick, kind in phrase_events:
        if kind == 'start':
            if open_start is not None:
                phrases.append((open_start, tick))
            open_start = tick
        elif kind == 'end' and open_start is not None:
            phrases.append((open_start, tick))
            open_start = None
    if open_start is not None:
        last_tick = max([max_tick] + [tick for tick, _ in lyrics])
        phrases.append((open_start, max(open_start + 1, last_tick)))
    if not phrases:
        first = min(tick for tick, _ in lyrics)
        last = max([max_tick] + [tick for tick, _ in lyrics])
        phrases = [(first, max(first + 1, last))]

    phrases = [(start, end) for start, end in phrases if end > start]
    phrases.sort()
    lyrics = sorted(lyrics)
    notes = []
    vocal_lyrics = []
    for index, (start, end) in enumerate(phrases):
        next_start = phrases[index + 1][0] if index + 1 < len(phrases) else None
        inside = []
        seen = set()
        for tick, text in lyrics:
            if tick < start or tick > end:
                continue
            if tick == end and next_start == tick:
                continue
            if tick in seen or not text or text.startswith('['):
                continue
            seen.add(tick)
            inside.append((tick, text))
        if not inside:
            continue
        notes.append((start, 105, end))
        for pos, (tick, text) in enumerate(inside):
            next_tick = inside[pos + 1][0] if pos + 1 < len(inside) else end
            finish = next_tick if next_tick > tick else tick + 1
            notes.append((tick, 60, finish))
            vocal_lyrics.append((tick, text + '#'))
    if not notes:
        return None
    return {
        'name': 'PART VOCALS',
        'notes': notes,
        'lyrics': vocal_lyrics,
    }


def read_chart(path):
    """Read a .chart file and return a MIDI-shaped chart dictionary."""
    with open(path, 'rb') as handle:
        raw = handle.read()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('latin-1')

    sections = _read_sections(text)
    song = _parse_song(sections.get('Song', []))
    try:
        division = int(float(song.get('resolution', '192')))
    except ValueError:
        division = 192
    if division <= 0:
        division = 192

    tempos, timesigs = _parse_sync(sections.get('SyncTrack', []))
    if not tempos:
        tempos = [(0, 500000)]
    if not timesigs:
        timesigs = [(0, 4, 2)]

    event_sections, lyrics, phrase_events, max_tick = _parse_events(
        sections.get('Events', []))

    tracks = []
    if event_sections:
        tracks.append({
            'name': 'EVENTS',
            'notes': [],
            'lyrics': event_sections,
        })

    # Collect all difficulty sections for each instrument.
    grouped = {}
    for name, lines in sections.items():
        key = _section_key(name)
        if key is None:
            continue
        diff, instrument = key
        notes, spans = _parse_section(lines)
        grouped.setdefault(instrument, []).append((diff, notes, spans))
        for tick, _value, length in notes:
            max_tick = max(max_tick, tick + length)
        for tick, _value, length in spans:
            max_tick = max(max_tick, tick + length)

    for instrument in ('PART GUITAR', 'PART GUITAR COOP', 'PART BASS',
                       'PART RHYTHM', 'PART KEYS', 'PART DRUMS'):
        entries = grouped.get(instrument)
        if not entries:
            continue
        if instrument == 'PART DRUMS':
            track_notes = []
            playable = False
            for diff, notes, spans in entries:
                built, has_notes = _build_drums(diff, notes, spans)
                track_notes.extend(built)
                playable = playable or has_notes
            if not playable:
                continue
        else:
            track_notes = []
            playable = False
            for diff, notes, spans in entries:
                built = _build_five_fret(diff, notes, spans)
                track_notes.extend(built)
                if any(60 <= number <= 127 and number not in (116,)
                       for _tick, number, _end in built):
                    playable = True
            if not playable:
                continue
        tracks.append({
            'name': instrument,
            'notes': track_notes,
            'lyrics': [],
        })

    vocal = _build_vocals(lyrics, phrase_events, max_tick)
    if vocal is not None:
        tracks.append(vocal)

    return {
        'format': 'chart',
        'division': division,
        'tempos': tempos,
        'timesigs': timesigs,
        'tracks': tracks,
        'song': song,
    }


if __name__ == '__main__':
    import sys
    for filename in sys.argv[1:]:
        chart = read_chart(filename)
        print(filename)
        print('  division', chart['division'], 'tempos', len(chart['tempos']),
              'timesigs', len(chart['timesigs']))
        for track in chart['tracks']:
            print('  %-18s notes %5d lyrics %5d' %
                  (track['name'], len(track['notes']), len(track['lyrics'])))
