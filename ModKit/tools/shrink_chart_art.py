#!/usr/bin/env python3
"""Replace the PNG art inside an STSG chart and shift the chart blocks.

The game caches the host chart with a fixed read length. A large embedded
cover makes our chart larger than that buffer, so use a small cover here.
The menu cover is separate and keeps its full size.

Usage: python shrink_chart_art.py <chart.stsg> <art.png>
"""
import os
import struct
import sys


def main() -> None:
    if len(sys.argv) != 3:
        print("usage: shrink_chart_art.py <chart.stsg> <art.png>")
        raise SystemExit(2)

    chart_path, art_path = sys.argv[1], sys.argv[2]
    data = open(chart_path, "rb").read()
    art = open(art_path, "rb").read()
    if data[:4] != b"STSG":
        raise SystemExit("not an STSG chart: " + chart_path)
    if art[:8] != b"\x89PNG\r\n\x1a\n":
        raise SystemExit("not a PNG: " + art_path)

    header_size = struct.unpack_from("<Q", data, 8)[0]
    if header_size != 56:
        raise SystemExit("unexpected STSG header size: " + str(header_size))

    chart_off, chart_len = struct.unpack_from("<QQ", data, 24)
    extra_off, extra_len = struct.unpack_from("<qQ", data, 40)
    if data.find(b"STct") != chart_off:
        raise SystemExit("chart offset does not point at STct")

    chart = data[chart_off: chart_off + chart_len]
    if extra_off >= 0:
        extra = data[extra_off: extra_off + extra_len]
    else:
        extra = b""

    new_off = header_size + len(art)
    new_extra = new_off + chart_len if extra_off >= 0 else -1

    out = bytearray(data[:header_size])
    struct.pack_into("<Q", out, 16, len(art))
    struct.pack_into("<Q", out, 24, new_off)
    struct.pack_into("<Q", out, 32, chart_len)
    struct.pack_into("<q", out, 40, new_extra)
    struct.pack_into("<Q", out, 48, extra_len)
    out += art + chart + extra

    if out.find(b"STct") != new_off:
        raise SystemExit("bad rebuilt chart offset")
    if len(out) > 411152:
        raise SystemExit(f"chart is {len(out)} bytes, host buffer is 411152")

    tmp = chart_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(out)
    os.replace(tmp, chart_path)
    print(f"wrote {len(out)} bytes (art {len(art)}) to {chart_path}")


if __name__ == "__main__":
    main()
