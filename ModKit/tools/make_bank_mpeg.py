#!/usr/bin/env python3
"""Build a small FSB5 MPEG bank that fits the host tutorial pair.

The host song owns (2970705920, 1321904). Its bank has two streams,
"count-in" and "song". This script writes the same two streams as MPEG
frames at 48 kbps stereo, pads the bank to the host length and updates the
data size, so the game reads a valid FSB5 at that position.

Usage: make_bank_mpeg.py <stems folder> <out.fsb> [target length]
"""
import os
import struct
import subprocess
import sys
import tempfile

RATE = 44100
RATE_INDEX = 8
CODEC_MPEG = 11
NAMES = ["count-in", "song"]
STEMS = ["bass", "drums", "guitar", "song", "vocals"]
TARGET = 1321904

BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]


def run(args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def mp3_frames(data):
    """Walk MPEG-1 Layer III frames and return them padded to 4 bytes."""
    pos = 0
    if data[:3] == b"ID3":
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        pos = 10 + size
    frames = []
    while pos + 4 <= len(data):
        if data[pos] != 0xFF or (data[pos + 1] & 0xE0) != 0xE0:
            pos += 1
            continue
        b1, b2, b3 = data[pos + 1], data[pos + 2], data[pos + 3]
        version = (b1 >> 3) & 0x03
        layer = (b1 >> 1) & 0x03
        bitrate_index = b2 >> 4
        rate_index = (b2 >> 2) & 0x03
        padding = (b2 >> 1) & 0x01
        if version != 3 or layer != 1 or bitrate_index in (0, 15) or rate_index == 3:
            pos += 1
            continue
        bitrate = BITRATES[bitrate_index] * 1000
        sample_rate = [44100, 48000, 32000, 0][rate_index]
        length = 144 * bitrate // sample_rate + padding
        if pos + length > len(data):
            break
        frame = data[pos:pos + length]
        while len(frame) % 4:
            frame += b"\x00"
        frames.append(frame)
        pos += length
    return frames


def encode(src, out, bitrate, seconds=None):
    args = ["ffmpeg", "-v", "error", "-y"]
    if src is None:
        args += ["-f", "lavfi", "-i", "anullsrc=r=%d:cl=stereo" % RATE]
        if seconds:
            args += ["-t", str(seconds)]
    else:
        args += ["-i", src]
    args += ["-ar", str(RATE), "-ac", "2", "-c:a", "libmp3lame",
             "-b:a", bitrate, "-write_xing", "0", "-id3v2_version", "0",
             "-f", "mp3", out]
    run(args)


def main():
    if len(sys.argv) not in (3, 4):
        print("usage: make_bank_mpeg.py <stems folder> <out.fsb> [target length]")
        raise SystemExit(2)
    folder, out_path = sys.argv[1], sys.argv[2]
    target = int(sys.argv[3]) if len(sys.argv) == 4 else TARGET

    with tempfile.TemporaryDirectory() as tmp:
        mix = os.path.join(tmp, "mix.mp3")
        inputs = []
        for name in STEMS:
            path = os.path.join(folder, name + ".wav")
            if not os.path.exists(path):
                raise SystemExit("missing stem: " + path)
            inputs += ["-i", path]
        run(["ffmpeg", "-v", "error", "-y"] + inputs + [
            "-filter_complex",
            "".join("[%d:a]" % i for i in range(len(STEMS))) +
            "amix=inputs=%d:normalize=0[a]" % len(STEMS),
            "-map", "[a]", "-ar", str(RATE), "-ac", "2",
            "-c:a", "libmp3lame", "-b:a", "48k", "-write_xing", "0",
            "-id3v2_version", "0", "-f", "mp3", mix])
        count = os.path.join(tmp, "count.mp3")
        encode(None, count, "32k", 0.5)

        song_frames = mp3_frames(open(mix, "rb").read())
        count_frames = mp3_frames(open(count, "rb").read())
        duration = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", mix],
            check=True, stdout=subprocess.PIPE).stdout)
        song_samples = int(round(duration * RATE))
        count_samples = RATE // 2

    print("count-in frames", len(count_frames), "song frames", len(song_frames))
    blobs = [b"".join(count_frames), b"".join(song_frames)]
    samples = [count_samples, song_samples]

    name_table = bytearray(b"\x00" * (4 * len(NAMES)))
    offsets = []
    for name in NAMES:
        offsets.append(len(name_table))
        name_table += name.encode("ascii") + b"\x00"
    struct.pack_into("<" + "I" * len(NAMES), name_table, 0, *offsets)
    while len(name_table) % 32:
        name_table += b"\x00"

    offsets = []
    pos = 0
    for blob in blobs:
        off = (pos + 31) // 32 * 32
        offsets.append(off)
        pos = off + len(blob)
    data_size = (pos + 31) // 32 * 32

    headers = bytearray()
    for samples_count, off in zip(samples, offsets):
        # bits 0 extra=0, 1-4 rate, 5-6 channels (1 = stereo), 7+ offset/32,
        # 34+ sample count.
        value = (samples_count << 34) | (1 << 5) | (RATE_INDEX << 1) | ((off // 32) << 7)
        headers += struct.pack("<Q", value)

    base = bytearray()
    base += b"FSB5"
    base += struct.pack("<IIIIII", 1, len(NAMES), len(headers), len(name_table),
                        data_size, CODEC_MPEG)
    base += b"\x00" * 8 + b"\x00" * 16 + struct.pack("<II", 0, 0x31)
    out = bytearray(base + headers + name_table)
    data_start = len(out)
    out += b"\x00" * data_size
    for off, blob in zip(offsets, blobs):
        out[data_start + off:data_start + off + len(blob)] = blob
    assert len(out) == data_start + data_size

    if len(out) > target:
        raise SystemExit("bank is %d bytes, over target %d" % (len(out), target))
    out += b"\x00" * (target - len(out))
    struct.pack_into("<I", out, 0x14, target - 0x3C - len(headers) - len(name_table))
    with open(out_path, "wb") as f:
        f.write(out)
    print("wrote %d bytes to %s" % (len(out), out_path))


if __name__ == "__main__":
    main()
