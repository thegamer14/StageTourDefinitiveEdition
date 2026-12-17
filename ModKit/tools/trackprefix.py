"""The six metadata lists at the start of a five-fret track.

Confirmed from `FiveFretTrack.LoadFromDat` at RVA `0x4c3b130` and from the
fields of `InstrumentTrack` and `FiveFretTrack` in the interop assembly:

    u32 count
    repeat: varint startDelta, varint length    -> Powers
    ... Solos, FaceOffPlayer1, FaceOffPlayer2 (same layout)
    u32 count
    repeat: varint timeDelta, byte value        -> FretPositions
    ... ActiveInstrumentEvents (same layout)

The spans are cumulative: start = previous end + startDelta, and
end = start + length. The event times are cumulative too.

The four note blocks start right after the six lists.
"""

import struct

SPAN_LISTS = ("Powers", "Solos", "FaceOffPlayer1", "FaceOffPlayer2")
EVENT_LISTS = ("FretPositions", "ActiveInstrumentEvents")
LISTS = SPAN_LISTS + EVENT_LISTS


def read_varint(buf, pos):
    value = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("varint runs past the end")
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, pos


def write_varint(value):
    if value < 0:
        raise ValueError("a varint cannot be negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode(payload, start=0):
    """Read the six lists. Returns {"start", "end", "lists"}."""
    pos = start
    lists = {}
    for name in LISTS:
        if pos + 4 > len(payload):
            raise ValueError("list count runs past the end")
        count = struct.unpack_from("<I", payload, pos)[0]
        pos += 4
        entries = []
        if name in SPAN_LISTS:
            run = 0
            for _ in range(count):
                delta, pos = read_varint(payload, pos)
                run += delta
                begin = run
                length, pos = read_varint(payload, pos)
                run += length
                entries.append((begin, run))
        else:
            run = 0
            for _ in range(count):
                delta, pos = read_varint(payload, pos)
                run += delta
                if pos >= len(payload):
                    raise ValueError("event value runs past the end")
                entries.append((run, payload[pos]))
                pos += 1
        lists[name] = entries
    return {"start": start, "end": pos, "lists": lists}


def encode(lists):
    """Write the six lists. Missing lists are written with count 0."""
    out = bytearray()
    for name in LISTS:
        entries = lists.get(name) or []
        out += struct.pack("<I", len(entries))
        if name in SPAN_LISTS:
            run = 0
            for begin, end in entries:
                if begin < run or end < begin:
                    raise ValueError(name + " entries are not in order")
                out += write_varint(begin - run)
                out += write_varint(end - begin)
                run = end
        else:
            run = 0
            for time, value in entries:
                if time < run:
                    raise ValueError(name + " entries are not in order")
                if not 0 <= value <= 0xFF:
                    raise ValueError(name + " value is not a byte")
                out += write_varint(time - run)
                out.append(value)
                run = time
    return bytes(out)


def empty():
    return {name: [] for name in LISTS}


def summary(result):
    return ", ".join(f"{name} {len(result['lists'][name])}" for name in LISTS)
