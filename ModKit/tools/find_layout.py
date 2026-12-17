"""Find the note record layout by matching decoded times to the game's own notes.

Usage: python find_layout.py <songdata.bin> <notes.txt>
"""

import struct
import sys

sys.path.insert(0, "ModKit/tools")
from chartformat import parse


def read_varint(buf, p):
    v = 0
    sh = 0
    while True:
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
        if not line or line.startswith("#") or line.startswith("counts") or line.startswith("guitar expert notes"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        label = parts[0]
        fields = dict(p.split("=", 1) for p in parts[2:] if "=" in p)
        out.setdefault(label, []).append((int(fields["tick"]), int(fields["us"]), fields["mask"], fields["style"]))
    return out


def try_layout(payload, start, varints_per_record, bytes_per_record, known):
    """Decode records and compare the time sequence with the known notes."""
    times = []
    p = start
    try:
        for i in range(len(known)):
            vals = []
            for _ in range(varints_per_record):
                v, p = read_varint(payload, p)
                vals.append(v)
            p += bytes_per_record
            times.append(vals)
    except Exception:
        return None

    # absolute first, deltas after
    acc = 0
    seq = []
    for vals in times:
        acc = vals[0] if not seq else acc + vals[0]
        seq.append(acc)
    if all(abs(a - b[1]) <= 2 for a, b in zip(seq, known)):
        return ("abs+delta", seq)
    # all absolute
    if all(abs(v[0] - b[1]) <= 2 for v, b in zip(times, known)):
        return ("absolute", [v[0] for v in times])
    return None


def main():
    res = parse(sys.argv[1])
    notes = load_notes(sys.argv[2])
    print("difficulties:", {k: len(v) for k, v in notes.items()})

    for t in res["tracks"]:
        payload = t["payload"]
        for label, known in notes.items():
            for vcount in (1, 2):
                for bcount in range(0, 9):
                    for start in range(0, 160):
                        hit = try_layout(payload, start, vcount, bcount, known)
                        if hit:
                            print(f"MATCH track {t['offset']:#x} len={t['length']} "
                                  f"difficulty={label} start={start} varints={vcount} bytes={bcount} mode={hit[0]}")
                            print("   first times:", hit[1][:6])


if __name__ == "__main__":
    main()
