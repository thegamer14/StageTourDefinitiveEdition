#!/usr/bin/env python3
"""Validate every Clone Hero / YARG folder built by export_clone_hero.py.

Checks the required files, every stem that the source bank had, the star power
events (MIDI note 116), drum note lengths and fills, vocal gaps, the charter
field, the difficulty ratings, the icon tag, the loading phrase, the two icon
images and their copies in each folder, and that the chart does not run past
the audio.

The Search now uses its full chart: guitar, bass, drums and vocals.  It plays
its own audio.
"""
from bisect import bisect_right
import filecmp
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from chartformat import parse
import decode_guitar as dg
from export_clone_hero import (FOLDER_ICONS, ICON_NAME, LOADING_PHRASE,
                               expected_diffs)
from midi_chart import read_mid, tick_to_us

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
OUT = os.path.join(ROOT, 'Mods', 'clone_hero')
STEMS = os.path.join(ROOT, 'Mods', 'dump', 'stems')
MANIFEST = os.path.join(ROOT, 'Mods', 'dump', 'manifest.json')
SEARCH_INI = os.path.join(ROOT, 'Mods', 'dump', 'nf_thesearch_source.ini')
ICON_DIR = os.path.join(ROOT, 'Mods', 'icons')
STAR_POWER = 116
FILL_LANES = (120, 121, 122, 123, 124)
GOLDEN_DIFFS = {
    'megadeth_tornadoofsouls': {
        'diff_band': '14', 'diff_guitar': '11', 'diff_bass': '7',
        'diff_drums': '10', 'diff_drums_real': '8', 'diff_keys': '14',
        'diff_vocals': '6',
    },
    'tut_D_B_1-Single_Pads': {'diff_drums': '1', 'diff_drums_real': '1'},
    'nf_thesearch': {
        'diff_band': '8', 'diff_guitar': '3', 'diff_bass': '3',
        'diff_drums': '5', 'diff_drums_real': '5', 'diff_vocals': '8',
    },
}


def duration(path):
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                             '-of', 'json', path], stdout=subprocess.PIPE, text=True)
    return float(json.loads(result.stdout)['format']['duration'])


def source_stems(song):
    folder = os.path.join(STEMS, song)
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.splitext(n)[0] for n in os.listdir(folder)
                  if n.endswith('.wav') and n not in ('count-in.wav', 'song.wav'))


def us_to_tick(tempos, division, us):
    """Convert a source microsecond time to the exported MIDI tick."""
    last_tick = 0
    last_usec = 500000
    time_us = 0.0
    for tick, usec in tempos:
        if tick == 0:
            last_usec = usec
            continue
        segment = (tick - last_tick) * last_usec / division
        if us < time_us + segment:
            return max(0, int(round(last_tick + (us - time_us) * division / last_usec)))
        time_us += segment
        last_tick = tick
        last_usec = usec
    return max(0, int(round(last_tick + (us - time_us) * division / last_usec)))


def check_drums(song, chart):
    """Compare the exported drum notes with the game's drum track.

    The old exporter used the five-fret reader for drums.  That reader
    masked off bits 6 and 7, so the blue and green cymbals vanished, and
    it wrote yellow cymbals as note 101.  This check compares the exact
    tick and note sets, including tom markers and fills.
    """
    if song == 'nf_thesearch':
        path = os.path.join(ROOT, 'Mods', 'dump', 'search_game.stsg')
    else:
        path = os.path.join(ROOT, 'Mods', 'dump', 'charts', song + '.stsg')
    if not os.path.exists(path):
        return []
    try:
        res = parse(path)
        prefix, chain = dg.read_drum_track(res['tracks'][6]['payload'])
    except Exception as exc:
        return ['drum source read failed: %s' % exc]
    drums = next((t for t in chart['tracks'] if t['name'] == 'PART DRUMS'), None)
    if drums is None:
        return ['no PART DRUMS']

    bases = [60, 72, 84, 96]
    lane_map = ((1, 0), (2, 1), (4, 2), (32, 2),
                (8, 3), (64, 3), (16, 4), (128, 4))
    expected_notes = set()
    expected_markers = set()
    for index in range(4):
        base = bases[index]
        for note in chain[index][3]:
            tick = us_to_tick(chart['tempos'], chart['division'], note['t'])
            mask = note['lane']
            for bit, lane in lane_map:
                if mask & bit:
                    expected_notes.add((tick, base + lane))
            for bit, marker in ((4, 110), (8, 111), (16, 112)):
                if mask & bit:
                    expected_markers.add((tick, marker))

    main_numbers = {bases[i] + lane for i in range(4) for lane in range(5)}
    hit_ticks = chart['division'] // 16
    actual_notes = {(start, number) for start, number, end in drums['notes']
                    if number in main_numbers}
    actual_markers = {(start, number) for start, number, end in drums['notes']
                      if number in (110, 111, 112)}
    source_note_ticks = sorted({
        us_to_tick(chart['tempos'], chart['division'], note['t'])
        for index in range(4) for note in chain[index][3]})
    expected_fills = set()
    for start, end in prefix['spans'][dg.DRUM_ACTIVATIONS]:
        on = us_to_tick(chart['tempos'], chart['division'], start)
        off = max(on + 1, us_to_tick(chart['tempos'], chart['division'], end))
        index = bisect_right(source_note_ticks, off) - 1
        if index >= 0 and source_note_ticks[index] > on:
            off = source_note_ticks[index]
        for number in FILL_LANES:
            expected_fills.add((on, number, off))
    actual_fills = {(start, number, end) for start, number, end in drums['notes']
                    if number in FILL_LANES}

    problems = []
    if expected_notes != actual_notes:
        problems.append('drum notes missing %d extra %d' %
                        (len(expected_notes - actual_notes),
                         len(actual_notes - expected_notes)))
    if expected_markers != actual_markers:
        problems.append('drum tom markers missing %d extra %d' %
                        (len(expected_markers - actual_markers),
                         len(actual_markers - expected_markers)))
    if expected_fills != actual_fills:
        problems.append('drum fills missing %d extra %d' %
                        (len(expected_fills - actual_fills),
                         len(actual_fills - expected_fills)))
    short_hits = sum(1 for start, number, end in drums['notes']
                     if number in main_numbers and end - start != hit_ticks)
    if short_hits:
        problems.append('%d drum notes are not 1/64 long' % short_hits)
    if any(number == 101 for start, number, end in drums['notes']):
        problems.append('drum note 101 used')
    return problems


def ini_value(path, key):
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                name, sep, value = line.partition('=')
                if sep and name.strip().lower() == key:
                    return value.strip()
    except OSError:
        pass
    return None


def author_text(value):
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item).strip() for item in value if str(item).strip())
    if value is None:
        return ''
    return str(value).strip()


def ini_difficulties(path):
    values = {}
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                name, sep, value = line.partition('=')
                name = name.strip().lower()
                if sep and name.startswith('diff_'):
                    values[name] = value.strip()
    except OSError:
        pass
    return values


def expected_charter(song, manifest):
    if song == 'nf_thesearch':
        return ini_value(SEARCH_INI, 'charter') or 'Harmonix, Rhythm Authors'
    row = manifest.get(song)
    if row:
        chart = row.get('Chart') or {}
        return author_text(chart.get('Author')) or 'Unknown'
    return 'Unknown'


def check_icons():
    """Check the supplied Clone Hero colour icon and YARG pure white icon."""
    problems = []
    try:
        from PIL import Image
    except Exception as exc:
        return ['Pillow is not installed: %s' % exc]
    ch_path = os.path.join(ICON_DIR, 'clone_hero', ICON_NAME + '.png')
    yarg_path = os.path.join(ICON_DIR, 'yarg', ICON_NAME + '.png')
    try:
        with Image.open(ch_path) as image:
            if image.format != 'PNG':
                problems.append('Clone Hero icon is not PNG')
            if image.size != (128, 128):
                problems.append('Clone Hero icon is %dx%d, expected 128x128' % image.size)
            rgba = image.convert('RGBA')
            data = list(rgba.get_flattened_data() if hasattr(rgba, 'get_flattened_data')
                        else rgba.getdata())
            visible = [pixel for pixel in data if pixel[3] > 0]
            if not visible:
                problems.append('Clone Hero icon is empty')
            elif not any(max(pixel[:3]) - min(pixel[:3]) > 20 for pixel in visible):
                problems.append('Clone Hero icon has no colour')
    except Exception as exc:
        problems.append('Clone Hero icon missing or bad: %s' % exc)
    try:
        with Image.open(yarg_path) as image:
            if image.format != 'PNG':
                problems.append('YARG icon is not PNG')
            if image.size != (256, 256):
                problems.append('YARG icon is %dx%d, expected 256x256' % image.size)
            rgba = image.convert('RGBA')
            data = list(rgba.get_flattened_data() if hasattr(rgba, 'get_flattened_data')
                        else rgba.getdata())
            if not any(pixel[3] > 0 for pixel in data):
                problems.append('YARG icon is empty')
            if not any(pixel[3] == 0 for pixel in data):
                problems.append('YARG icon has no transparent background')
            bad = sum(1 for pixel in data
                      if pixel[3] > 0 and pixel[:3] != (255, 255, 255))
            if bad:
                problems.append('YARG icon has %d non-white pixels' % bad)
    except Exception as exc:
        problems.append('YARG icon missing or bad: %s' % exc)
    return problems


def main():
    try:
        with open(MANIFEST, encoding='utf-8') as f:
            manifest = json.load(f)['Songs']
    except Exception:
        manifest = {}
    rows, bad = [], 0
    for folder in sorted(glob.glob(os.path.join(OUT, '*'))):
        if not os.path.isdir(folder):
            continue
        song = os.path.basename(folder)
        midi = os.path.join(folder, 'notes.mid')
        ini = os.path.join(folder, 'song.ini')
        album = os.path.join(folder, 'album.png')
        song_ogg = os.path.join(folder, 'song.ogg')
        problems = []
        notes = 0
        last_us = 0
        track_names = '?'
        star_power = 0
        vocal_notes = 0
        lyric_count = 0
        vocal_sp = 0
        vocal = None
        has_drums = False
        want_diffs = None
        if not os.path.exists(midi):
            problems.append('no midi')
        else:
            chart = read_mid(midi)
            names = {t['name'] for t in chart['tracks']}
            parts = {
                'guitar': 'PART GUITAR' in names,
                'bass': 'PART BASS' in names,
                'drums': 'PART DRUMS' in names,
                'pads': False,
                'keys': 'PART KEYS' in names,
                'vocals': 'PART VOCALS' in names,
            }
            row = manifest.get(song) or {}
            meta = dict(row.get('Song') or {})
            meta['Difficulty'] = row.get('Difficulty') or {}
            meta['Hidden'] = bool((row.get('Chart') or {}).get('Hidden'))
            want_diffs = expected_diffs(song, meta, parts)
            has_drums = any(t['name'] == 'PART DRUMS' for t in chart['tracks'])
            problems.extend(check_drums(song, chart))
            pitched = [t for t in chart['tracks'] if t['name'] in
                       ('PART GUITAR', 'PART BASS', 'PART DRUMS', 'PART KEYS')]
            notes = sum(len(t['notes']) for t in pitched)
            star_power = sum(1 for t in pitched for n in t['notes'] if n[1] == STAR_POWER)
            vocal = next((t for t in chart['tracks'] if t['name'] == 'PART VOCALS'), None)
            if vocal is not None:
                lyric_count = len(vocal['lyrics'])
                vocal_sp = sum(1 for n in vocal['notes'] if n[1] == STAR_POWER)
                pitched_vocal = [n for n in vocal['notes'] if 36 <= n[1] <= 84]
                vocal_notes = len(pitched_vocal)
                ordered_vocal = sorted(pitched_vocal)
                touches = sum(1 for first, second in zip(ordered_vocal, ordered_vocal[1:])
                              if first[2] >= second[0])
                if touches:
                    problems.append('%d vocal notes touch or overlap' % touches)
                phrases = [(s, e) for s, n, e in vocal['notes'] if n == 105]
                lyric_ticks = {s for s, t in vocal['lyrics']}
                missing = [n[0] for n in pitched_vocal if n[0] not in lyric_ticks]
                if missing:
                    problems.append('%d vocal notes have no lyric' % len(missing))
                outside = [n[0] for n in pitched_vocal
                           if not any(a <= n[0] <= b for a, b in phrases)]
                if outside:
                    problems.append('%d vocal notes outside a phrase' % len(outside))
                if vocal_notes == 0:
                    problems.append('no vocal pitch notes')
                bad_text = [t for s, t in vocal['lyrics']
                            if t != t.strip() or '[' in t or ']' in t]
                if bad_text:
                    problems.append('%d bad lyric texts' % len(bad_text))
            if not pitched and vocal is None:
                problems.append('no note track')
            last_tick = max((n[2] for t in chart['tracks'] if t['name'].startswith('PART ')
                             for n in t['notes']), default=0)
            last_us = tick_to_us(chart['tempos'], chart['division'], last_tick)
            track_names = '+'.join(t['name'].replace('PART ', '') for t in pitched
                                   if t['name'] != 'PART VOCALS')
            if vocal is not None:
                track_names = (track_names + '+' if track_names else '') + 'VOCALS'
        if os.path.exists(ini):
            charter = ini_value(ini, 'charter')
            want_charter = expected_charter(song, manifest)
            if charter != want_charter:
                problems.append('charter is %r, expected %r' % (charter, want_charter))
            if want_diffs is not None:
                want = {'diff_' + name: str(value)
                        for name, value in want_diffs.items()}
                got = ini_difficulties(ini)
                for key in sorted(set(want) | set(got)):
                    if key not in got:
                        problems.append('%s missing, expected %s' % (key, want[key]))
                    elif key not in want:
                        problems.append('%s is %s, expected no key' % (key, got[key]))
                    elif got[key] != want[key]:
                        problems.append('%s is %s, expected %s' % (key, got[key], want[key]))
                if song in GOLDEN_DIFFS and got != GOLDEN_DIFFS[song]:
                    problems.append('ratings differ from fixed list')
            if ini_value(ini, 'icon') != ICON_NAME:
                problems.append('icon is %r, expected %r' %
                                (ini_value(ini, 'icon'), ICON_NAME))
            if ini_value(ini, 'loading_phrase') != LOADING_PHRASE:
                problems.append('loading_phrase is %r, expected %r' %
                                (ini_value(ini, 'loading_phrase'), LOADING_PHRASE))
            if has_drums and ini_value(ini, 'pro_drums') not in ('True', 'true', '1'):
                problems.append('pro_drums is not True')
        if not os.path.exists(song_ogg):
            problems.append('no song.ogg')
        for stem in source_stems(song):
            if not os.path.exists(os.path.join(folder, stem + '.ogg')):
                problems.append('missing ' + stem + '.ogg')
        if os.path.exists(os.path.join(folder, 'vocals.ogg')) and vocal_notes == 0:
            problems.append('vocals.ogg without a vocal chart')
        if not os.path.exists(ini):
            problems.append('no ini')
        if not os.path.exists(album) or os.path.getsize(album) < 1000:
            problems.append('no album')
        for src, icon_file in FOLDER_ICONS:
            target = os.path.join(folder, icon_file)
            if not os.path.exists(target):
                problems.append('no ' + icon_file)
            elif not os.path.exists(src) or not filecmp.cmp(src, target, shallow=False):
                problems.append(icon_file + ' does not match ' + src)
        oggs = glob.glob(os.path.join(folder, '*.ogg'))
        length = max((duration(p) for p in oggs), default=0)
        if notes and last_us / 1_000_000 > length + 1:
            problems.append('chart longer than audio')
        if problems:
            bad += 1
        rows.append('%s notes=%d sp=%d vocals=%d lyrics=%d vsp=%d stems=%d/%.1fs chart_end=%.1fs tracks=%s %s' % (
            song, notes, star_power, vocal_notes, lyric_count, vocal_sp, len(oggs), length,
            last_us / 1_000_000, track_names,
            'BAD ' + ', '.join(problems) if problems else 'ok'))
    with open(os.path.join(OUT, 'report.txt'), 'w') as f:
        f.write('\n'.join(rows) + '\n')
    icon_problems = check_icons()
    print('%d folders, %d bad, icons %s, report: %s' %
          (len(rows), bad, 'ok' if not icon_problems else 'BAD',
           os.path.join(OUT, 'report.txt')))
    for row in rows:
        if ' BAD ' in row:
            print(row)
    for problem in icon_problems:
        print('ICON BAD', problem)
    return 1 if bad or icon_problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
