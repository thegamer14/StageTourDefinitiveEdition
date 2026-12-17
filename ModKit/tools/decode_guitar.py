"""Decode the note blocks of a dumped song and name the tracks.

A five fret track holds four blocks, in this order: Easy, Medium, Hard,
Expert. Each block starts exactly where the one before it ends.

Block layout:

    u32 noteCount
    varint firstUs
    repeat noteCount times:
        byte lane        bits 0-5 lane mask, bit 6 (0x40) hopo
        varint holdUs    sustain length, 0 for a plain note
        varint deltaUs   gap to the next note; the last record has none

The game joins records with the same time into one chord note. That is why the
Expert block of jeffbuckley_grace has 1510 records but the game holds 1506
Expert notes.

Track names come from the `counts` lines in the notes dump, for example
`counts guitar E/M/H/X = 384/575/892/1506`. A track is named when its block
counts agree; the Expert count may be up to 16 higher because of chord joins.

Usage: python decode_guitar.py <songdata.bin> [notes.txt] [out.json]
"""

import json
import re
import struct
import sys

sys.path.insert(0, "ModKit/tools")
from chartformat import parse
import trackprefix
from trackprefix import read_varint

LANES = {2: "Green", 4: "Red", 8: "Yellow", 16: "Blue", 32: "Orange"}
DIFFS = ["Easy", "Medium", "Hard", "Expert"]
COUNT_LINE = re.compile(r"^counts (\w+) E/M/H/X = (\d+)/(\d+)/(\d+)/(\d+)")


def lane_name(mask):
    return ", ".join(LANES[b] for b in (2, 4, 8, 16, 32) if mask & b)


def decode_block(payload, start, count):
    """Decode one block. Returns (notes, end offset)."""
    if count == 0:
        return [], start + 4
    first, p = read_varint(payload, start + 4)
    notes = []
    t = first
    for i in range(count):
        lane = payload[p]
        hold, p = read_varint(payload, p + 1)
        notes.append({
            "t": t,
            "lane": lane & 0x3F,
            "laneName": lane_name(lane & 0x3F),
            "hopo": bool(lane & 0x40),
            "hold": hold,
        })
        if i < count - 1:
            delta, p = read_varint(payload, p)
            t += delta
    return notes, p


def guess(payload, start):
    """Decode a block candidate. Returns (notes, end) or None."""
    if start + 5 > len(payload):
        return None
    count = struct.unpack_from("<I", payload, start)[0]
    if not 20 <= count <= 5000:
        return None
    try:
        first, _ = read_varint(payload, start + 4)
        notes, end = decode_block(payload, start, count)
    except (ValueError, IndexError, struct.error):
        return None
    if len(notes) != count or not 100_000 <= first <= 60_000_000:
        return None
    if notes[-1]["t"] > 400_000_000:
        return None
    if any(notes[i]["t"] > notes[i + 1]["t"] for i in range(count - 1)):
        return None
    return notes, end


def read_track_blocks(payload):
    """Read the six lists, then exactly four blocks.

    Returns (prefix, chain) where chain is the same shape as find_chain.
    Raises ValueError when the payload is not a five-fret track.
    """
    pre = trackprefix.decode(payload)
    pos = pre["end"]
    chain = []
    for _ in range(4):
        if pos + 4 > len(payload):
            raise ValueError("note count runs past the end")
        count = struct.unpack_from("<I", payload, pos)[0]
        notes, end = decode_block(payload, pos, count)
        chain.append((pos, count, end, notes))
        pos = end
    if pos != len(payload):
        raise ValueError(f"blocks end at {pos}, payload is {len(payload)}")
    return pre, chain


def find_chain(payload):
    """Find the longest run of blocks where each ends on the next one."""
    cands = set()
    for i in range(0, max(0, len(payload) - 8)):
        if struct.unpack_from("<I", payload, i)[0] < 20:
            continue
        if guess(payload, i):
            cands.add(i)

    best = []
    for start in sorted(cands):
        chain = []
        pos = start
        while True:
            got = guess(payload, pos)
            if not got:
                break
            notes, end = got
            chain.append((pos, len(notes), end, notes))
            if end == len(payload) or end not in cands:
                break
            pos = end
        if len(chain) > len(best):
            best = chain
    return best


DRUM_LANES = {
    1: "Kick",
    2: "Snare",
    4: "YellowPad",
    8: "BluePad",
    16: "GreenPad",
    32: "YellowCymbal",
    64: "BlueCymbal",
    128: "GreenCymbal",
}
DRUM_SPAN_LISTS = (
    "Powers", "Solos", "SingleLanes", "DoubleLanes",
    "Activations", "DiscoFlips", "FaceOffPlayer1", "FaceOffPlayer2",
)
DRUM_ACTIVATIONS = 4


def drum_lane_names(mask):
    return [name for bit, name in DRUM_LANES.items() if mask & bit]


def merge_spans(spans):
    """Merge overlapping or touching spans into one span."""
    merged = []
    for start, end in sorted(spans):
        if end <= start:
            end = start + 1
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def read_drum_prefix(payload, start=0):
    """Read the 11 lists at the start of a FourLaneDrumTrack payload.

    The native loader reads eight span lists, then three lists:

        u32 count, repeat: varint startDelta, varint length
        u32 count, repeat: varint timeDelta, byte value, float32 value
        u32 count, repeat: varint timeDelta, byte value
        u32 count, repeat: varint timeDelta, byte value

    The eight span lists are Powers, Solos, SingleLanes, DoubleLanes,
    Activations, DiscoFlips, FaceOffPlayer1 and FaceOffPlayer2.  Drum fills
    are the Activations list at index 4.  Span times are cumulative:
    start = previous end + startDelta, then end = start + length.
    """
    pos = start
    spans = []
    for _ in range(8):
        if pos + 4 > len(payload):
            raise ValueError("drum list count runs past the end")
        count = struct.unpack_from("<I", payload, pos)[0]
        pos += 4
        entries = []
        run = 0
        for _ in range(count):
            delta, pos = read_varint(payload, pos)
            length, pos = read_varint(payload, pos)
            run += delta
            entries.append((run, run + length))
            run += length
        spans.append(entries)

    if pos + 4 > len(payload):
        raise ValueError("drum list count runs past the end")
    count = struct.unpack_from("<I", payload, pos)[0]
    pos += 4
    list_a = []
    for _ in range(count):
        time, pos = read_varint(payload, pos)
        if pos + 5 > len(payload):
            raise ValueError("drum list entry runs past the end")
        value = payload[pos]
        amount = struct.unpack_from("<f", payload, pos + 1)[0]
        pos += 5
        list_a.append((time, value, amount))

    lists = []
    for _ in range(2):
        if pos + 4 > len(payload):
            raise ValueError("drum list count runs past the end")
        count = struct.unpack_from("<I", payload, pos)[0]
        pos += 4
        entries = []
        for _ in range(count):
            time, pos = read_varint(payload, pos)
            if pos >= len(payload):
                raise ValueError("drum list entry runs past the end")
            entries.append((time, payload[pos]))
            pos += 1
        lists.append(entries)

    return {"start": start, "end": pos, "spans": spans,
            "list_a": list_a, "list_b": lists[0], "list_c": lists[1]}


def decode_drum_block(payload, start):
    """Decode one FourLaneDrumTrack difficulty block.

    u32 count, then per note: varint deltaUs, byte laneMask, byte dynamics.
    The first delta is absolute from zero; later deltas are from the note
    before.  Drum notes have no hold.
    """
    if start + 4 > len(payload):
        raise ValueError("drum note count runs past the end")
    count = struct.unpack_from("<I", payload, start)[0]
    pos = start + 4
    notes = []
    time = 0
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        time += delta
        if pos + 2 > len(payload):
            raise ValueError("drum note runs past the end")
        notes.append({"t": time, "lane": payload[pos], "dynamics": payload[pos + 1]})
        pos += 2
    return notes, pos


def read_drum_track(payload):
    """Read a complete FourLaneDrumTrack payload.

    Returns (prefix, chain).  chain has the same shape as find_chain:
    (start, count, end, notes).  The four blocks are Easy, Medium, Hard and
    Expert.  A DrumFlags list follows the blocks: count, then cumulative
    varint timeDelta and a flag byte.  The flags belong to notes at those
    times (1 PlusKickOnly, 2 NonPlusKickOnly, 4 Flam); they are not fills.
    prefix['flags'] holds this list.  Drum fills are the Activations spans in
    prefix['spans'][DRUM_ACTIVATIONS].
    """
    prefix = read_drum_prefix(payload)
    pos = prefix["end"]
    chain = []
    for _ in range(4):
        start = pos
        notes, pos = decode_drum_block(payload, pos)
        chain.append((start, len(notes), pos, notes))
    if pos + 4 > len(payload):
        raise ValueError("drum flag count runs past the end")
    count = struct.unpack_from("<I", payload, pos)[0]
    pos += 4
    flags = []
    time = 0
    for _ in range(count):
        delta, pos = read_varint(payload, pos)
        time += delta
        if pos >= len(payload):
            raise ValueError("drum flag runs past the end")
        flags.append((time, payload[pos]))
        pos += 1
    if pos != len(payload):
        raise ValueError("drum blocks end at %d, payload is %d" % (pos, len(payload)))
    prefix["flags"] = flags
    return prefix, chain


def load_game(path):
    """Read the counts and the 40-note samples from a notes dump."""
    counts = {}
    samples = {}
    try:
        lines = open(path)
    except OSError:
        return counts, samples
    for line in lines:
        m = COUNT_LINE.match(line)
        if m:
            counts[m.group(1)] = [int(x) for x in m.groups()[1:]]
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3 or "=" not in parts[2] or parts[0] not in DIFFS:
            continue
        f = dict(x.split("=", 1) for x in parts[2:] if "=" in x)
        if "us" in f:
            samples.setdefault(parts[0], []).append((int(f["us"]), f["mask"]))
    return counts, samples


def name_track(records, notes, counts):
    """Name a track from the game's counts, or from its lane bits."""
    for name, want in counts.items():
        if len(want) != len(records):
            continue
        if all(records[i] == want[i] for i in range(3)) and 0 <= records[3] - want[3] <= 16:
            return name

    lanes = 0
    for note in notes:
        lanes |= note["lane"]
    if lanes == 0x0F:
        return "four-lane pad"
    if lanes == 0x1F:
        return "five-lane pad"
    return None


def main():
    if len(sys.argv) < 2:
        print("usage: python decode_guitar.py <songdata.bin> [notes.txt] [out.json]")
        return 2

    try:
        res = parse(sys.argv[1])
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            print(f"cannot read {sys.argv[1]}: not an STSG file")
        else:
            print(f"cannot read {sys.argv[1]}: {exc}")
        return 2

    counts, samples = load_game(sys.argv[2]) if len(sys.argv) > 2 else ({}, {})
    guitar = {}
    tracks = []

    for t in res["tracks"]:
        payload = t["payload"]
        prefix = None
        try:
            prefix, chain = read_track_blocks(payload)
        except (ValueError, IndexError, struct.error):
            chain = find_chain(payload)
            if not chain:
                continue
            if len(chain) == 1 and chain[0][2] != len(payload):
                continue
        lanes = 0
        for item in chain:
            for note in item[3]:
                lanes |= note["lane"]
        tracks.append({"offset": t["offset"], "chain": chain, "lanes": lanes,
                       "prefix": prefix, "payload": payload})

    # A chart file with one five-fret track can only be the guitar.
    five_tracks = [t for t in tracks if t["prefix"] is not None]
    lone_five = len(five_tracks) == 1

    for t in tracks:
        chain = t["chain"]
        records = [c[1] for c in chain]
        all_notes = [n for c in chain for n in c[3]]
        name = name_track(records, all_notes, counts)
        if name is None and lone_five:
            name = "guitar"
        print(f"track {t['offset']:#08x} {name or '(unnamed)'}")
        pre = t["prefix"]
        if pre is not None:
            print(f"  prefix {pre['start']}..{pre['end']}: {trackprefix.summary(pre)}")
        for i, (start, count, end, notes) in enumerate(chain):
            diff = DIFFS[i] if len(chain) == len(DIFFS) else f"block {i + 1}"
            extra = ""
            if name == "guitar":
                sample = samples.get(diff, [])
                hit = sum(1 for k, n in enumerate(notes[:40])
                          if k < len(sample) and n["t"] == sample[k][0]
                          and n["laneName"] == sample[k][1])
                extra = f" first40={hit}/40" if sample else ""
                guitar[diff] = notes
            print(f"  {diff:6} start={start} records={count} end={end}{extra}")

    if not tracks:
        print("no note block found")
        return 1

    if len(sys.argv) > 3:
        if not guitar:
            print("no guitar track found, so no JSON written")
            return 1
        with open(sys.argv[3], "w") as f:
            json.dump(guitar, f, indent=1)
        print("wrote", sys.argv[3], "with", ", ".join(f"{k} {len(v)}" for k, v in guitar.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
