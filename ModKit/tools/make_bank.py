#!/usr/bin/env python3
"""Build an FSB5 bank for a STAGE TOUR custom song at 44.1 kHz mono PCM16.

The game wraps an FSB5 bank in a 192-byte header. This script writes only the
FSB5 part; the runtime copies the game header before the bank.

Audio follows the YARG / Clone Hero stem rules:

- Recognized file base names: song (background audio), guitar, rhythm, bass,
  drums, vocals, keys, crowd, count-in, numbered drums_1..drums_9 and
  vocals_1..vocals_9.
- Numbered drums replace drums; numbered vocals replace vocals.
- rhythm becomes bass when bass is missing, else guitar when guitar is
  missing. If guitar and bass both exist, rhythm is mixed into the "song"
  stream so its audio is kept.
- song, keys, crowd and a leftover rhythm are mixed into the "song" stream.
  The other streams keep their own names so the game can fade stems in and
  out.
- A folder with only one audio file (besides count-in) uses that file as the
  full mix in the "song" stream. Files named preview.* are ignored.

Supported file types, in the order preferred when the same stem exists in
more than one type: .opus, .ogg, .mp3, .wav, .aiff, .aif, .flac, .m4a, .aac.
"""
import hashlib
import os
import struct
import subprocess
import sys

import tool_paths

RATE = 44100
RATES = {4000: 0, 8000: 1, 11000: 2, 11025: 3, 16000: 4, 22050: 5,
         24000: 6, 32000: 7, 44100: 8, 48000: 9, 96000: 10}
CODEC_PCM16 = 2
NAMES = ["bass", "count-in", "drums", "guitar", "song", "vocals"]
EXTS = (".opus", ".ogg", ".mp3", ".wav", ".aiff", ".aif", ".flac", ".m4a",
        ".aac")
NAMED = ("song", "keys", "crowd", "guitar", "rhythm", "bass", "vocals",
         "drums")
NUMBERED = (("drums", "drums"), ("vocals", "vocals"))


def entries(folder: str):
    table = {}
    try:
        for entry in os.listdir(folder):
            table.setdefault(entry.lower(), entry)
    except OSError:
        pass
    return table


def locate(folder: str, name: str, table=None):
    """Find a stem by base name with any supported audio extension."""
    if table is None:
        table = entries(folder)
    for ext in EXTS:
        actual = table.get((name + ext).lower())
        if actual:
            path = os.path.join(folder, actual)
            if os.path.exists(path):
                return path
    return None


def locate_numbered(folder: str, base: str, table=None):
    """Find numbered stems such as drums_1..drums_4 or voc_1..voc_2."""
    if table is None:
        table = entries(folder)
    found = []
    for index in range(1, 10):
        path = None
        for prefix in (base + "_", base):
            path = locate(folder, prefix + str(index), table)
            if path:
                break
        if path:
            found.append(path)
    return found


def candidate_files(folder, table):
    """One best audio file per base name, except count-in and preview."""
    best = {}
    for lower, actual in table.items():
        base, ext = os.path.splitext(lower)
        if ext not in EXTS or base in ("count-in", "preview"):
            continue
        rank = EXTS.index(ext)
        path = os.path.join(folder, actual)
        if base not in best or rank < best[base][0]:
            best[base] = (rank, path)
    return {base: item[1] for base, item in best.items()}


def select_sources(folder: str):
    """Choose which streams go into the bank, without duplicating audio.

    Return ({stream name: [audio paths]}, description).
    """
    table = entries(folder)
    candidates = candidate_files(folder, table)
    if not candidates:
        raise FileNotFoundError(os.path.join(folder, "song.ogg"))
    count_in = locate(folder, "count-in", table)

    if len(candidates) == 1:
        path = next(iter(candidates.values()))
        chosen = {"song": [path]}
        if count_in:
            chosen["count-in"] = [count_in]
        return chosen, "single audio file (full mix): " + os.path.basename(path)

    named = {name: locate(folder, name, table) for name in NAMED}
    numbered = {base: locate_numbered(folder, base, table)
                for base, _ in NUMBERED}
    if not any(named.values()) and not any(numbered.values()):
        raise FileNotFoundError(os.path.join(folder, "song.ogg"))

    chosen = {}
    background = [named[name] for name in ("song", "keys", "crowd")
                  if named[name]]
    guitar = named["guitar"]
    bass = named["bass"]
    rhythm = named["rhythm"]
    if rhythm:
        if bass is None:
            bass = rhythm
        elif guitar is None:
            guitar = rhythm
        else:
            background.append(rhythm)
    if background:
        chosen["song"] = background
    if guitar:
        chosen["guitar"] = [guitar]
    if bass:
        chosen["bass"] = [bass]

    for base, _ in NUMBERED:
        if numbered[base]:
            chosen[base] = numbered[base]
        elif named[base]:
            chosen[base] = [named[base]]

    if not chosen:
        raise FileNotFoundError(os.path.join(folder, "song.ogg"))
    if count_in:
        chosen["count-in"] = [count_in]

    parts = []
    for name in NAMES:
        if name not in chosen:
            continue
        files = chosen[name]
        parts.append(name if len(files) == 1 else "%s x%d" % (name, len(files)))
    return chosen, "stems (" + ", ".join(parts) + ")"


def ffmpeg_path() -> str:
    """Find the bundled ffmpeg, STAGE_TOUR_FFMPEG, or ffmpeg in PATH."""
    return tool_paths.ffmpeg_path()


def pcm(path: str, rate: int) -> bytes:
    out = subprocess.run(
        [ffmpeg_path(), "-v", "error", "-i", path, "-f", "s16le", "-ac", "1",
         "-ar", str(rate), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return out


def pcm_mix(paths, rate: int) -> bytes:
    """Decode one or more files to mono PCM16 and sum them without scaling."""
    if len(paths) == 1:
        return pcm(paths[0], rate)
    count = len(paths)
    chain = "".join("[%d:a]aformat=channel_layouts=mono[a%d];" % (i, i)
                    for i in range(count))
    labels = "".join("[a%d]" % i for i in range(count))
    graph = (chain + labels +
             "amix=inputs=%d:duration=longest:dropout_transition=0:normalize=0[out]"
             % count)
    cmd = [ffmpeg_path(), "-v", "error"]
    for path in paths:
        cmd += ["-i", path]
    cmd += ["-filter_complex", graph, "-map", "[out]", "-ar", str(rate),
            "-f", "s16le", "-"]
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout


def find(folder: str, name: str, fallback: bool = False):
    """Return the path of one audio stream. The fallback argument is ignored."""
    path = locate(folder, name)
    if path:
        return path
    if name == "count-in":
        return None
    raise FileNotFoundError(os.path.join(folder, name + ".ogg"))


def build_with_info(folder: str, rate: int, fallback: bool = False):
    if rate not in RATES:
        raise SystemExit(f"unsupported rate {rate}")
    rate_index = RATES[rate]
    sources, mode = select_sources(folder)
    print("streams:", mode)
    data = {}
    frames_by_name = {}
    for name in NAMES:
        if name in sources:
            files = sources[name]
            data[name] = pcm_mix(files, rate)
            if not data[name] and name != "count-in":
                raise SystemExit(f"{name} audio has no samples: {files[0]}")
        elif name == "count-in":
            data[name] = b"\x00\x00" * (rate // 2)
        else:
            continue
        # FMOD rejects a stream with zero samples. Give the count-in stream a
        # short silence when the source has nothing to resample.
        if name == "count-in" and len(data[name]) < 2:
            data[name] = b"\x00\x00" * (rate // 2)
        frames = len(data[name]) // 2
        frames_by_name[name] = frames
        if name in sources:
            print(f"{name}: {frames} frames ({frames / rate:.2f}s) <- " +
                  ", ".join(os.path.basename(p) for p in sources[name]))
        else:
            print(f"{name}: {frames} frames ({frames / rate:.2f}s) <- silence")

    names = [name for name in NAMES if name in data]
    count = len(names)

    # FSB5 sample data starts after header + sample headers + names.
    name_table = bytearray(b"\x00" * (4 * count))
    offsets = []
    for name in names:
        offsets.append(len(name_table))
        name_table += name.encode("ascii") + b"\x00"
    struct.pack_into("<" + "I" * count, name_table, 0, *offsets)
    while (60 + 8 * count + len(name_table)) % 32:
        name_table += b"\x00"

    blobs = []
    offsets = []
    pos = 0
    for name in names:
        blob = data[name]
        off = (pos + 31) // 32 * 32
        offsets.append(off)
        pos = off + len(blob)
        blobs.append((off, blob))
    data_size = (pos + 31) // 32 * 32

    headers = bytearray()
    for (off, blob) in blobs:
        samples = len(blob) // 2
        v = (samples << 34) | ((off // 32) << 7) | (rate_index << 1)
        headers += struct.pack("<Q", v)

    sample_headers_size = len(headers)
    base = bytearray()
    base += b"FSB5"
    base += struct.pack("<IIIIII", 1, count, sample_headers_size,
                        len(name_table), data_size, CODEC_PCM16)
    # Match the vanilla FSB5 header layout: data version 1, flags 0, an
    # 8-byte compatibility hash and a 16-byte GUID (MD5 of headers + base).
    # Data version 0 made FMOD play streams at wrong offsets.
    base += struct.pack("<II", 1, 0)
    base += b"\x00" * 8
    base += b"\x00" * 16
    base[44:60] = hashlib.md5(bytes(headers) + bytes(base)).digest()

    out = bytearray(base + headers + name_table)
    data_start = len(out)
    out += b"\x00" * data_size
    for off, blob in blobs:
        out[data_start + off:data_start + off + len(blob)] = blob
    assert len(out) == data_start + data_size, (len(out), data_start + data_size)
    return bytes(out), frames_by_name


def build(folder: str, rate: int, fallback: bool = False) -> bytes:
    return build_with_info(folder, rate, fallback)[0]


def main() -> None:
    if len(sys.argv) not in (3, 4):
        print("usage: make_bank.py <song folder> <out.fsb> [rate]")
        raise SystemExit(2)
    rate = int(sys.argv[3]) if len(sys.argv) == 4 else RATE
    try:
        bank, _frames = build_with_info(sys.argv[1], rate)
    except FileNotFoundError as exc:
        raise SystemExit("missing audio file: " + str(exc))
    with open(sys.argv[2], "wb") as f:
        f.write(bank)
    print(f"wrote {len(bank)} bytes to {sys.argv[2]}")


if __name__ == "__main__":
    main()
