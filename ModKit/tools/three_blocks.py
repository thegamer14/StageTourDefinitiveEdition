"""Test the three-block note layout.

For each note track, decode N tick deltas, then N microsecond deltas, and
compare the second block with the note times read from the game.

Usage: python three_blocks.py <songdata.bin> <notes.txt>
"""

import struct
import sys

sys.path.insert(0, "ModKit/tools")
from chartformat import parse


def read_varint(buf, p):
    v = 0
    sh = 0
    while True:
        if p >= len(buf):
            raise IndexError
        b = buf[p]
        p += 1
        v |= (b & 0x7F) << sh
        sh += 7
        if b < 0x80:
            return v, p


def load_notes(path):
    out = {}
    for line in open(path):
        line = line.strip()
        if "\t" not in line:
            continue
        parts = line.split("\t")
        if len(parts) < 3 or "=" not in parts[2]:
            continue
        fields = dict(p.split("=", 1) for p in parts[2:] if "=" in p)
        if "tick" in fields and "us" in fields:
            out.setdefault(parts[0], []).append((int(fields["tick"]), int(fields["us"])))
    return out


def decode_block(buf, start, count, absolute_first):
    vals = []
    p = start
    for i in range(count):
        v, p = read_varint(buf, p)
        vals.append(v)
    if not absolute_first:
        acc = 0
        seq = []
        for v in vals:
            acc += v
            seq.append(acc)
        return seq, p
    acc = vals[0]
    seq = [acc]
    for v in vals[1:]:
        acc += v
        seq.append(acc)
    return seq, p


def main():
    res = parse(sys.argv[1])
    notes = load_notes(sys.argv[2])
    for label, known in notes.items():
        want_ticks = [k[0] for k in known]
        want_us = [k[1] for k in known]
        for t in res["tracks"]:
            payload = t["payload"]
            for start in range(0, 200):
                for first in ("ticks", "us"):
                    for mode in (True, False):
                        try:
                            if first == "ticks":
                                ticks, p = decode_block(payload, start, len(known), mode)
                                us, p2 = decode_block(payload, p, len(known), mode)
                            else:
                                us, p = decode_block(payload, start, len(known), mode)
                                ticks, p2 = decode_block(payload, p, len(known), mode)
                        except Exception:
                            continue
                        if all(abs(a - b) <= 2 for a, b in zip(ticks, want_ticks)) and \
                           all(abs(a - b) <= 2 for a, b in zip(us, want_us)):
                            print(f"MATCH track={t['offset']:#x} difficulty={label} start={start} "
                                  f"first={first} absolute={mode} elements_at={p2}")
                            return


if __name__ == "__main__":
    main()
