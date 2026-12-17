#!/usr/bin/env python3
"""Build The Search game chart from the supplied source chart.

The source is the original Clone Hero / Rock Band MIDI, not the exported
YARG copy.  It has the real EVENTS section track, the Pro Drums track and
the full vocal track.  It has no keys track.

The chart converter lives in convert_chart.py.  This wrapper keeps the old
paths and command: it writes a candidate file by default and replaces the
working chart with --install.

Track order in a game chart (confirmed from 128 shipped charts):
  0 sync/tempo, 1 beat map, 2 sections, 3 venue,
  4 five-fret guitar, 5 five-fret bass, 6 four-lane drums,
  7 lead vocals, 8 four-lane pad (keys), 9 five-lane pad (keys).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)

import convert_chart

SOURCE = os.path.join(ROOT, 'Mods', 'dump', 'nf_thesearch_source.mid')
COVER = os.path.join(ROOT, 'Mods', 'clone_hero', 'nf_thesearch', 'album.png')
CANDIDATE = os.path.join(ROOT, 'Mods', 'dump', 'search_candidate.stsg')
INSTALL = os.path.join(ROOT, 'Mods', 'dump', 'search_game.stsg')
LENGTH_MS = 205953


def main():
    install = '--install' in sys.argv
    out_path = INSTALL if install else CANDIDATE
    stats = convert_chart.convert(SOURCE, COVER, out_path, length_ms=LENGTH_MS)
    print('wrote', out_path, 'size', stats['size'])
    print('guitar', stats['guitar'], 'bass', stats['bass'])
    print('drums', stats['drums'], 'fills', stats['drum_fills'])
    print('vocals', stats['vocals'])
    print('sections', stats['sections'], 'tempo', stats['bpm'],
          'beats', stats['beats'])
    print('cover', stats['cover_len'], 'bytes md5', stats['cover_md5'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
