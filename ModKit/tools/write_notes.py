"""Build a game five-fret track from a Clone Hero guitar chart.

The track payload has six metadata lists, then four note blocks. Both parts
are confirmed from `FiveFretTrack.LoadFromDat` at RVA `0x4c3b130`:

    u32 count
    repeat: varint startDelta, varint length    -> Powers
    ... Solos, FaceOffPlayer1, FaceOffPlayer2 (same layout)
    u32 count
    repeat: varint timeDelta, byte value        -> FretPositions
    ... ActiveInstrumentEvents (same layout)

Then, for Easy, Medium, Hard and Expert:

    u32 noteCount
    varint firstUs
    repeat noteCount times:
        byte lane        bits 0-5 lane mask, bit 6 (0x40) hopo
        varint holdUs
        varint deltaUs   absent on the last record

Usage:
    python write_notes.py <notes.mid> <out-prefix> [--wrap out.stsg] [--base songdata.bin]

--wrap writes a test STSG. With --base it is a full song file (the base song
with its guitar track replaced), so the game's chart loader can read it. The
six metadata lists are empty except Powers, which comes from note 116.
"""

import json
import struct
import sys

from chartformat import parse
from decode_guitar import decode_block, read_track_blocks
from midi_chart import read_mid, tick_to_us
import trackprefix

DIFFS = ["Easy", "Medium", "Hard", "Expert"]
LANE_BASE = {"Easy": 60, "Medium": 72, "Hard": 84, "Expert": 96}
GAME_BITS = [2, 4, 8, 16, 32]
LANE_NAMES = ["Green", "Red", "Yellow", "Blue", "Orange"]
CHART_TRACKS = ("PART GUITAR", "T1 GEMS")
STSG_VERSION = 26071401
CHART_VERSION = 26110701


def lane_name(mask):
    return ", ".join(LANE_NAMES[i] for i in range(5) if mask & GAME_BITS[i])


def guitar_track(chart):
    for track in chart["tracks"]:
        if track["name"] in CHART_TRACKS:
            return track
    raise SystemExit("no PART GUITAR track in the chart")


def collect(division, track, diff):
    """Return one list of (lane mask, hold ticks) per tick."""
    base = LANE_BASE[diff]
    click = division // 8
    by_tick = {}
    for start, number, end in track["notes"]:
        if not base <= number <= base + 4:
            continue
        lane = GAME_BITS[number - base]
        hold = end - start
        if hold <= click:
            hold = 0
        by_tick.setdefault(start, []).append((lane, hold))
    return by_tick


def build_records(by_tick, hopo_ticks):
    """Make the note records, with HOPO marks and chord grouping."""
    ticks = sorted(by_tick)
    records = []
    prev = None
    for tick in ticks:
        group = sorted(by_tick[tick])
        chord = len(group) > 1
        holds = {hold for _, hold in group}
        close = prev is not None and tick - prev[0] <= hopo_ticks
        same_lane = close and any(lane == prev[1] for lane, _ in group)
        hopo = close and not chord and not prev[2] and not same_lane

        if len(holds) == 1:
            mask = 0
            for lane, _ in group:
                mask |= lane
            records.append({"tick": tick, "lane": mask, "hold": holds.pop(), "hopo": hopo})
        else:
            for lane, hold in group:
                records.append({"tick": tick, "lane": lane, "hold": hold, "hopo": False})
        prev = (tick, group[0][0], chord)
    return records


def to_us(chart, records):
    for record in records:
        record["t"] = tick_to_us(chart["tempos"], chart["division"], record["tick"])
        record["holdUs"] = (
            tick_to_us(chart["tempos"], chart["division"], record["tick"] + record["hold"])
            - record["t"] if record["hold"] else 0
        )
    return records


def encode_block(records):
    if not records:
        return struct.pack("<I", 0)
    out = bytearray(struct.pack("<I", len(records)))
    out += trackprefix.write_varint(records[0]["t"])
    for i, record in enumerate(records):
        out.append(record["lane"] | (0x40 if record["hopo"] else 0))
        out += trackprefix.write_varint(record["holdUs"])
        if i < len(records) - 1:
            out += trackprefix.write_varint(records[i + 1]["t"] - record["t"])
    return bytes(out)


def collect_powers(chart, track):
    """Star power phrases are note 116, with a start tick and an end tick."""
    powers = []
    for start, number, end in track["notes"]:
        if number != 116:
            continue
        begin = tick_to_us(chart["tempos"], chart["division"], start)
        finish = tick_to_us(chart["tempos"], chart["division"], end)
        if finish > begin:
            powers.append((begin, finish))
    return powers


def check_blocks(blocks, result):
    """Decode the written blocks with the reader and compare the records."""
    pos = 0
    ok = True
    for diff in DIFFS:
        count = struct.unpack_from("<I", blocks, pos)[0]
        notes, end = decode_block(blocks, pos, count)
        want = result[diff]
        if len(notes) != len(want):
            print(f"check: {diff} has {len(notes)} records, wrote {len(want)}")
            ok = False
        else:
            for i, (got, want_one) in enumerate(zip(notes, want)):
                if (got["t"], got["lane"], got["hopo"], got["hold"]) != (
                        want_one["t"], want_one["lane"], want_one["hopo"], want_one["hold"]):
                    print(f"check: {diff} record {i} differs: {got} != {want_one}")
                    ok = False
                    break
        pos = end
    if pos != len(blocks):
        print(f"check: blocks end at {pos}, file is {len(blocks)} bytes")
        ok = False
    return ok


def check_prefix(track, blocks):
    """Read the six lists back and compare them with the bytes written."""
    got = trackprefix.decode(track)
    if trackprefix.encode(got["lists"]) != track[:got["end"]]:
        print("check: prefix does not read back the same")
        return False
    if track[got["end"]:] != blocks:
        print("check: note blocks do not start after the prefix")
        return False
    print(f"prefix {got['end']} bytes: {trackprefix.summary(got)}")
    return True


def wrap_stsg(track):
    """Test STSG with one five-fret track. Not a complete chart."""
    body = bytearray(b"STSG")
    body += struct.pack("<I", STSG_VERSION)
    body += struct.pack("<QQQQqQ", 56, 0, 56, 20 + 8 + len(track), -1, 0)
    body += b"STct" + struct.pack("<IIQ", CHART_VERSION, 480, 0)
    body += b"STtk" + struct.pack("<I", len(track)) + track
    return bytes(body)


def wrap_base(base_path, track):
    """Copy a dumped song and replace its guitar track with this one."""
    data = bytearray(open(base_path, "rb").read())
    if data[:4] != b"STSG":
        raise ValueError("the base file is not an STSG file")
    chart_off, chart_len = struct.unpack_from("<QQ", data, 24)
    extra_off = struct.unpack_from("<q", data, 40)[0]
    if data.find(b"STct") != chart_off:
        raise ValueError("the base chart offset is wrong")

    pos = chart_off + 20
    tracks = []
    while pos + 8 <= chart_off + chart_len:
        if data[pos:pos + 4] != b"STtk":
            raise ValueError(f"bad track at {pos}")
        length = struct.unpack_from("<I", data, pos + 4)[0]
        tracks.append((pos, length))
        pos += 8 + length
    if len(tracks) < 5:
        raise ValueError("the base has no guitar track")
    if pos != chart_off + chart_len:
        raise ValueError("the base chart length does not match its tracks")

    track_at, old_len = tracks[4]
    payload_at = track_at + 8
    old_end = payload_at + old_len
    try:
        read_track_blocks(bytes(data[payload_at:old_end]))
    except (ValueError, IndexError, struct.error) as exc:
        raise ValueError(f"the fifth track is not a five-fret track: {exc}")
    new = bytearray(data[:payload_at])
    new += track
    new += data[old_end:]
    delta = len(track) - old_len

    struct.pack_into("<I", new, track_at + 4, len(track))
    struct.pack_into("<Q", new, 32, chart_len + delta)
    if extra_off >= 0:
        struct.pack_into("<q", new, 40, extra_off + delta)
    return bytes(new)


def check_song(path, blocks, base):
    """Read the wrapped file with the reader and check the guitar track."""
    res = parse(path)
    index = 4 if base else 0
    if len(res["tracks"]) <= index:
        print("check: the wrapped file has no guitar track")
        return False
    payload = res["tracks"][index]["payload"]
    got = trackprefix.decode(payload)
    if payload[got["end"]:] != blocks:
        print("check: wrapped guitar track does not hold the written blocks")
        return False
    print(f"check ok: wrapped guitar track has {got['end']} prefix bytes and "
          f"{len(blocks)} note bytes")
    return True


def main():
    if len(sys.argv) < 3:
        print("usage: python write_notes.py <notes.mid> <out-prefix> "
              "[--wrap out.stsg] [--base songdata.bin]")
        return 2

    midi_path, prefix = sys.argv[1], sys.argv[2]
    wrap_path = sys.argv[sys.argv.index("--wrap") + 1] if "--wrap" in sys.argv else None
    base_path = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else None

    try:
        chart = read_mid(midi_path)
    except (ValueError, OSError, struct.error) as exc:
        print(f"cannot read {midi_path}: {exc}")
        return 2
    track = guitar_track(chart)
    hopo_ticks = chart["division"] // 3 + 1

    used = 0
    for start, number, end in track["notes"]:
        if any(base <= number <= base + 4 for base in LANE_BASE.values()):
            used += 1
    skipped = len(track["notes"]) - used

    blocks = bytearray()
    result = {}
    for diff in DIFFS:
        by_tick = collect(chart["division"], track, diff)
        records = to_us(chart, build_records(by_tick, hopo_ticks)) if by_tick else []
        data = encode_block(records)
        blocks += data
        result[diff] = [
            {"t": r["t"], "lane": r["lane"], "laneName": lane_name(r["lane"]),
             "hopo": r["hopo"], "hold": r["holdUs"]}
            for r in records
        ]
        holds = sum(1 for r in result[diff] if r["hold"])
        hopos = sum(1 for r in records if r["hopo"])
        if records:
            print(f"{diff:6} records={len(records):4d} holds={holds:4d} hopos={hopos:4d} "
                  f"first={records[0]['t']/1e6:.3f}s last={records[-1]['t']/1e6:.3f}s "
                  f"bytes={len(data)}")
        else:
            print(f"{diff:6} records=   0 (empty block, 4 bytes)")
    print(f"notes in {track['name']}: {len(track['notes'])}, in the lane ranges: {used}, "
          f"skipped: {skipped}")

    lists = trackprefix.empty()
    lists["Powers"] = collect_powers(chart, track)
    prefix_bytes = trackprefix.encode(lists)
    track_data = prefix_bytes + bytes(blocks)
    print(f"prefix {len(prefix_bytes)} bytes: {trackprefix.summary(trackprefix.decode(track_data))}")

    with open(prefix + "_blocks.bin", "wb") as f:
        f.write(blocks)
    with open(prefix + "_prefix.bin", "wb") as f:
        f.write(prefix_bytes)
    with open(prefix + "_track.bin", "wb") as f:
        f.write(track_data)
    with open(prefix + "_notes.json", "w") as f:
        json.dump(result, f, indent=1)
    print("wrote", prefix + "_blocks.bin,", prefix + "_prefix.bin,",
          prefix + "_track.bin and", prefix + "_notes.json")

    ok = check_blocks(bytes(blocks), result)
    ok = check_prefix(track_data, bytes(blocks)) and ok

    if wrap_path:
        try:
            song = wrap_base(base_path, track_data) if base_path else wrap_stsg(track_data)
        except (OSError, ValueError, struct.error) as exc:
            print(f"cannot wrap {wrap_path}: {exc}")
            return 1
        with open(wrap_path, "wb") as f:
            f.write(song)
        print("wrote", wrap_path,
              "full song file" if base_path else "test file")
        ok = check_song(wrap_path, bytes(blocks), base_path is not None) and ok

    if not ok:
        print("check FAILED")
        return 1
    print(f"check ok: {sum(len(v) for v in result.values())} records read back the same")
    return 0


if __name__ == "__main__":
    sys.exit(main())
