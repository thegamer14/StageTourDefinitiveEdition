"""Reader for the game's decrypted song data (STSG container).

Layout found from a dumped song:
  'STSG' | u32 version | u64 headerSize | u64 albumLength | u64 chartOffset
         | u64 chartLength | i64 extraOffset | u64 extraLength
  album art (PNG)
  'STct' | u32 version | u32 ticksPerBeat | u64 chartValue
  'STtk' | u32 payloadLength | payload   (repeated)
  extra block ('STlp') after the chart, when extraOffset is not -1.
Strings inside payloads are 7-bit-encoded length + UTF-8 bytes.
"""

import struct
import sys
import json


def parse(path):
    data = open(path, "rb").read()
    if data[:4] != b"STSG":
        raise SystemExit("not an STSG file: " + path)

    version = struct.unpack_from("<I", data, 4)[0]
    album_off = data.find(b"\x89PNG", 0)
    chart_off = data.find(b"STct")
    if chart_off < 0:
        raise SystemExit("no STct block")

    chart_version, ticks = struct.unpack_from("<II", data, chart_off + 4)
    pos = chart_off + 12

    tracks = []
    while True:
        at = data.find(b"STtk", pos)
        if at < 0:
            break
        length = struct.unpack_from("<I", data, at + 4)[0]
        payload = data[at + 8: at + 8 + length]
        first = struct.unpack_from("<I", payload)[0] if len(payload) >= 4 else 0
        tracks.append({"offset": at, "length": length, "first": first, "payload": payload})
        pos = at + 8 + length

    return {
        "version": version,
        "album_offset": album_off,
        "chart_offset": chart_off,
        "chart_version": chart_version,
        "ticks_per_beat": ticks,
        "tracks": tracks,
    }


def main():
    res = parse(sys.argv[1])
    print("version", res["version"], "chart version", res["chart_version"],
          "ticks/beat", res["ticks_per_beat"])
    print("album at", res["album_offset"], "chart at", res["chart_offset"])
    print("tracks:", len(res["tracks"]))
    for t in res["tracks"]:
        head = t["payload"][:24].hex()
        print(f"  {t['offset']:#08x} len={t['length']:5d} first={t['first']:3d}  {head}")

    if len(sys.argv) > 2:
        with open(sys.argv[2], "w") as f:
            json.dump([{"offset": t["offset"], "length": t["length"], "first": t["first"],
                        "hex": t["payload"][:4096].hex()} for t in res["tracks"]], f, indent=1)
        print("wrote", sys.argv[2])


if __name__ == "__main__":
    main()
