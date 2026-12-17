import struct, sys
sys.path.insert(0, "ModKit/tools")
from chartformat import parse


def varint(d, p):
    shift = 0
    v = 0
    while True:
        b = d[p]
        p += 1
        v |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            return v, p


res = parse(sys.argv[1])
print("ticks/beat", res["ticks_per_beat"])
for t in res["tracks"]:
    payload = t["payload"]
    length, count = struct.unpack_from("<II", payload, 0) if len(payload) >= 8 else (0, 0)
    print(f"\n--- track at {t['offset']:#x} len={t['length']} first_u32={length} second_u32={count}")
    p = 8
    vals = []
    try:
        while p < len(payload) and len(vals) < 24:
            v, p = varint(payload, p)
            vals.append(v)
    except Exception as e:
        print("  stop:", e)
    print("  first varints:", vals)
    print("  head hex:", payload[:48].hex())
