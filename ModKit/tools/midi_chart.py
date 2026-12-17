"""Small reader for a Clone Hero / Guitar Hero .mid chart.

No external packages. It reads the header, the tempo map, and the notes and
lyrics of each track, so a chart can be turned into the game's note blocks.

Note numbers used here (standard 5-fret guitar):
    Easy 60-64, Medium 72-76, Hard 84-88, Expert 96-100
    lane order is Green, Red, Yellow, Blue, Orange.
"""

import struct


def read_vlq(data, p):
    v = 0
    while True:
        b = data[p]
        p += 1
        v = (v << 7) | (b & 0x7F)
        if b < 0x80:
            return v, p


def parse_track(body):
    """Return (name, tempos, notes, lyrics) for one MTrk body.

    tempos is a list of (tick, microseconds per beat).
    notes is a list of (start tick, note number, end tick).
    lyrics is a list of (tick, text) text events.
    """
    p = 0
    tick = 0
    status = None
    name = None
    tempos = []
    timesigs = []
    open_notes = {}
    notes = []
    lyrics = []

    while p < len(body):
        delta, p = read_vlq(body, p)
        tick += delta
        b = body[p]

        if b == 0xFF:
            kind = body[p + 1]
            length, p = read_vlq(body, p + 2)
            data = body[p:p + length]
            p += length
            if kind == 0x03 and name is None:
                name = data.decode("latin1", "replace")
            elif kind == 0x05 or kind == 0x01:
                lyrics.append((tick, data.decode("utf-8", "replace")))
            elif kind == 0x51 and length == 3:
                tempos.append((tick, int.from_bytes(data, "big")))
            elif kind == 0x58 and length >= 2:
                timesigs.append((tick, data[0], data[1]))
            elif kind == 0x2F:
                break
            continue

        if b in (0xF0, 0xF7):
            length, p = read_vlq(body, p + 1)
            p += length
            continue

        if b & 0x80:
            status = b
            p += 1
        if status is None:
            raise ValueError("note event without a status byte")

        high = status & 0xF0
        if high in (0x80, 0x90):
            number = body[p]
            velocity = body[p + 1]
            p += 2
            if high == 0x90 and velocity > 0:
                open_notes.setdefault(number, []).append(tick)
            else:
                starts = open_notes.get(number)
                if starts:
                    notes.append((starts.pop(0), number, tick))
        elif high in (0xA0, 0xB0, 0xE0):
            p += 2
        else:
            p += 1

    return name, tempos, timesigs, notes, lyrics


def read_mid(path):
    data = open(path, "rb").read()
    if data[:4] != b"MThd":
        raise ValueError("not a MIDI file: " + path)
    fmt, count, division = struct.unpack(">HHH", data[8:14])
    pos = 14
    tracks = []
    all_tempos = []
    all_timesigs = []
    for _ in range(count):
        if data[pos:pos + 4] != b"MTrk":
            raise ValueError("missing MTrk at " + str(pos))
        length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + length]
        pos += 8 + length
        name, tempos, timesigs, notes, lyrics = parse_track(body)
        all_tempos.extend(tempos)
        all_timesigs.extend(timesigs)
        tracks.append({"name": name, "notes": notes, "lyrics": lyrics,
                       "timesigs": timesigs})

    if not all_tempos:
        all_tempos = [(0, 500000)]
    all_tempos.sort()
    if not all_timesigs:
        all_timesigs = [(0, 4, 2)]
    all_timesigs = sorted(set(all_timesigs))
    return {"format": fmt, "division": division, "tempos": all_tempos,
            "timesigs": all_timesigs, "tracks": tracks}


def tick_to_us(tempos, division, tick):
    """Convert a tick position to microseconds from the start of the chart."""
    us = 0.0
    last_tick = 0
    last_tempo = 500000
    for at, tempo in tempos:
        if at >= tick:
            break
        us += (at - last_tick) * last_tempo / division
        last_tick = at
        last_tempo = tempo
    us += (tick - last_tick) * last_tempo / division
    return int(round(us))


if __name__ == "__main__":
    import sys

    chart = read_mid(sys.argv[1])
    print("format", chart["format"], "division", chart["division"], "tempos", chart["tempos"])
    for track in chart["tracks"]:
        print(f"  {track['name']!r} notes={len(track['notes'])}")
