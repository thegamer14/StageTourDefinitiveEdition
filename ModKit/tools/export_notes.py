#!/usr/bin/env python3
"""Export note-level data from every decrypted STSG chart to JSON.

Each chart has up to five instrument tracks (guitar, rhythm, drums, four-lane
pad, five-lane pad), each with Easy/Medium/Hard/Expert blocks. Notes keep their
game timing in microseconds, lane bits, hopo flag and sustain length.
"""
import csv
import glob
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
from chartformat import parse
import decode_guitar as dg

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
CHARTS = os.path.join(ROOT, 'Mods', 'dump', 'charts')
OUT = os.path.join(ROOT, 'Mods', 'dump', 'notes')
DIFFS = ['Easy', 'Medium', 'Hard', 'Expert']
FIVE = {2: 'Green', 4: 'Red', 8: 'Yellow', 16: 'Blue', 32: 'Orange'}


def lane_names(mask, five_fret):
    if not five_fret:
        return dg.drum_lane_names(mask)
    return [name for bit, name in FIVE.items() if mask & bit]


def decode_track(payload, index=None):
    """Return (kind, has_prefix, lanes, difficulties) or None.

    Track 6 is the FourLaneDrumTrack.  Its prefix and note blocks are not
    the five-fret layout, so it needs its own reader.  The old fallback
    masked lane bits 6 and 7 and dropped the blue and green cymbals.
    """
    if index == 6:
        try:
            prefix, chain = dg.read_drum_track(payload)
        except (ValueError, IndexError, struct.error):
            return None
        kind = 'drums'
        has_prefix = True
        lanes = 0
        for item in chain:
            for note in item[3]:
                lanes |= note['lane']
        difficulties = {}
        for diff, (start, count, end, notes) in zip(DIFFS, chain):
            difficulties[diff] = [{
                'us': note['t'],
                'laneMask': note['lane'],
                'lanes': dg.drum_lane_names(note['lane']),
                'hopo': False,
                'holdUs': 0,
                'dynamics': note['dynamics'],
            } for note in notes]
        return kind, has_prefix, lanes, difficulties

    try:
        prefix, chain = dg.read_track_blocks(payload)
        has_prefix = True
    except (ValueError, IndexError, struct.error):
        chain = dg.find_chain(payload)
        has_prefix = False
    if len(chain) != 4:
        return None

    lanes = 0
    for item in chain:
        for note in item[3]:
            lanes |= note['lane']

    if lanes == 0x0F:
        kind = 'fourLanePad'
    elif lanes == 0x1F:
        kind = 'fiveLanePad'
    elif lanes and not (lanes & ~0x3E):
        kind = 'fiveFret'
    else:
        kind = 'other'

    five = kind in ('fiveFret', 'fourLanePad', 'fiveLanePad')
    difficulties = {}
    for diff, (start, count, end, notes) in zip(DIFFS, chain):
        difficulties[diff] = [{
            'us': note['t'],
            'laneMask': note['lane'],
            'lanes': lane_names(note['lane'], five),
            'hopo': note['hopo'],
            'holdUs': note['hold'],
        } for note in notes]
    return kind, has_prefix, lanes, difficulties


def export_song(path):
    res = parse(path)
    song = os.path.splitext(os.path.basename(path))[0]
    counters = {'fiveFret': 0, 'drums': 0, 'fourLanePad': 0, 'fiveLanePad': 0, 'other': 0}
    tracks = []
    for index, track in enumerate(res['tracks']):
        decoded = decode_track(track['payload'], index)
        if decoded is None:
            continue
        kind, has_prefix, lanes, difficulties = decoded
        if kind == 'fiveFret':
            names = ['guitar', 'rhythm', 'bass']
            index = min(counters['fiveFret'], 2)
            name = names[index]
            counters['fiveFret'] += 1
        else:
            name = kind
            counters[kind] += 1
            if counters[kind] > 1:
                name = '%s%d' % (kind, counters[kind])
        tracks.append({
            'type': name,
            'kind': kind,
            'offset': track['offset'],
            'hasPrefix': has_prefix,
            'laneMask': lanes,
            'difficulties': difficulties,
        })
    data = {
        'id': song,
        'ticksPerBeat': res['ticks_per_beat'],
        'tracks': tracks,
    }
    out = os.path.join(OUT, song + '.json')
    with open(out, 'w') as f:
        json.dump(data, f, separators=(',', ':'))
    counts = {t['type']: sum(len(v) for v in t['difficulties'].values()) for t in tracks}
    return song, tracks, counts


def main():
    os.makedirs(OUT, exist_ok=True)
    paths = sorted(glob.glob(os.path.join(CHARTS, '*.stsg')))
    rows = []
    report = []
    for path in paths:
        song, tracks, counts = export_song(path)
        rows.append({'id': song, 'tracks': len(tracks),
                     'notes': sum(counts.values()),
                     'types': ' '.join('%s=%d' % (k, v) for k, v in counts.items())})
        report.append('%s tracks=%d notes=%d %s' % (
            song, len(tracks), sum(counts.values()),
            ' '.join('%s=%d' % (k, v) for k, v in counts.items())))
    with open(os.path.join(OUT, 'index.csv'), 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['id', 'tracks', 'notes', 'types'])
        writer.writeheader()
        writer.writerows(rows)
    with open(os.path.join(OUT, 'report.txt'), 'w') as f:
        f.write('\n'.join(report) + '\n')
    print('%d charts, %d notes, output %s' % (
        len(rows), sum(r['notes'] for r in rows), OUT))


if __name__ == '__main__':
    main()
