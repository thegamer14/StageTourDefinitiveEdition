#!/usr/bin/env python3
"""Import a Clone Hero / YARG song folder or Rock Band .con into a package.

The folder holds a chart (notes.chart, notes.mid or song.mid), optional
song.ini and album art, and the song audio. YARG stem names work: song
(background), guitar, rhythm, bass, drums or drums_1..4, vocals or
vocals_1..2, keys, crowd and count-in. A folder with one audio file uses it
as the full mix. A Rock Band .con package (CON, LIVE or PIRS) is read with
con_file.py first: its songs.dta, chart, album art and MOGG audio are
extracted into ready-to-import song folders (encrypted MOGG types 0x0B to
0x10 are decrypted). The importer:

1. Converts the chart to a full STAGE TOUR STSG chart with convert_chart.py.
   The tempo map, beat map, sections, drum fills, vocals and keys all come from
   the Clone Hero / YARG chart.  The album image is resized to 512x512 and
   embedded upright in the chart.
2. Converts the audio to an FSB5 bank with make_bank.py. Each stream holds
   the stem the game fades in and out; song, keys and crowd are mixed into
   the song stream.
3. Adds the track to the custom songs package with build_custom_pac.py. It
   picks the next free hidden tutorial row, or replaces the track with the
   same Name and Artist. The manifest entry and table row use the metadata and
   difficulty ratings in song.ini.

Usage:
    python import_song.py <song folder | song.con> [--chart PATH] [--album PATH]
                          [--stems DIR] [--work DIR] [--out PATH]
                          [--pac PATH] [--host ID] [--fresh]
                          [--data-dir DIR] [--no-activate]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

if not getattr(sys, 'frozen', False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_custom_pac
import con_file
import convert_chart
import make_bank
import tool_paths

HERE = tool_paths.tool_dir()
ROOT = tool_paths.root_dir()

DEFAULT_FOLDER = os.path.join(ROOT, 'Mods', 'clone_hero', 'nf_thesearch')
RATE = 44100
ALBUM_NAMES = ('album.png', 'album.jpg', 'album.jpeg', 'album.webp',
               'cover.png', 'cover.jpg', 'cover.jpeg', 'cover.webp',
               'folder.png', 'folder.jpg', 'folder.jpeg')


def read_ini(path):
    values = {}
    try:
        lines = open(path, encoding='utf-8-sig', errors='replace')
    except OSError:
        return values
    with lines:
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith(';') or line.startswith('#'):
                continue
            if line.startswith('[') and line.endswith(']'):
                continue
            if '=' not in line:
                continue
            key, value = line.split('=', 1)
            values[key.strip().lower()] = value.strip()
    return values


def number(value, default=None):
    if value is None:
        return default
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def find_album(folder, explicit):
    if explicit:
        if not os.path.exists(explicit):
            raise SystemExit('album art not found: ' + explicit)
        return os.path.abspath(explicit)
    entries = {}
    try:
        for name in os.listdir(folder):
            entries.setdefault(name.lower(), name)
    except OSError:
        pass
    for name in ALBUM_NAMES:
        actual = entries.get(name.lower())
        if actual:
            return os.path.join(folder, actual)
    return None


def find_chart(folder, explicit):
    if explicit:
        if not os.path.exists(explicit):
            raise SystemExit('chart file not found: ' + explicit)
        return os.path.abspath(explicit)
    entries = {}
    try:
        for name in os.listdir(folder):
            entries.setdefault(name.lower(), name)
    except OSError:
        pass
    for name in ('notes.chart', 'song.chart', 'notes.mid', 'song.mid',
                 'notes.midi', 'song.midi'):
        actual = entries.get(name.lower())
        if actual:
            return os.path.join(folder, actual)
    charts = sorted(entries[name] for name in entries if name.endswith('.chart'))
    if len(charts) == 1:
        return os.path.join(folder, charts[0])
    mids = sorted(entries[name] for name in entries if name.endswith('.mid') or name.endswith('.midi'))
    if len(mids) == 1:
        return os.path.join(folder, mids[0])
    raise SystemExit('chart file not found in ' + folder +
                     ' (expected notes.chart, notes.mid or song.mid)')


def make_placeholder_album(path, title, artist):
    """Make a simple cover when the song folder has no album art."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise SystemExit('album art not found; add album.png or album.jpg (Pillow is required to make a placeholder cover)')

    width = height = 512
    image = Image.new('RGB', (width, height), (24, 28, 40))
    draw = ImageDraw.Draw(image)
    for y in range(height):
        shade = int(18 + 26 * (y / height))
        draw.line([(0, y), (width, y)], fill=(shade, shade + 4, shade + 16))
    draw.rectangle([32, 32, width - 33, height - 33], outline=(230, 72, 45), width=5)

    def make_font(size):
        fonts = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
        for name in ('segoeuib.ttf', 'arialbd.ttf', 'segoeui.ttf', 'arial.ttf'):
            candidate = os.path.join(fonts, name)
            if os.path.exists(candidate):
                try:
                    return ImageFont.truetype(candidate, size)
                except Exception:
                    pass
        try:
            return ImageFont.load_default(size=size)
        except TypeError:
            return ImageFont.load_default()

    def draw_wrapped(text, font, top, color, max_lines, line_height):
        words = (text or '').split()
        lines = []
        line = ''
        for word in words:
            trial = (line + ' ' + word).strip()
            try:
                fits = draw.textlength(trial, font=font) <= width - 120
            except Exception:
                fits = len(trial) <= 20
            if fits or not line:
                line = trial
            else:
                lines.append(line)
                line = word
            if len(lines) >= max_lines:
                break
        if line and len(lines) < max_lines:
            lines.append(line)
        y = top
        for text_line in lines:
            draw.text((60, y), text_line, font=font, fill=color)
            y += line_height
        return y

    title_font = make_font(46)
    artist_font = make_font(26)
    y = draw_wrapped(title or 'Custom Track', title_font, 150, (240, 242, 248), 4, 56)
    draw_wrapped(artist or 'Unknown Artist', artist_font, y + 18, (230, 72, 45), 3, 34)
    image.save(path, 'PNG')


# Genre tags used by the shipped song catalog. The game's library filter
# drops entries whose genre list has no known tag.
GAME_GENRES = [
    'Alt', 'Blues', 'Doom', 'Emo', 'Funk', 'Glam', 'Grunge', 'Hard Rock',
    'Harsh Vox', 'Heavy Metal', 'Hip Hop', 'Indie', 'Industrial', 'Jazz',
    'K-Rock', 'Melodeath', 'Metal', 'Metalcore', 'New Wave', 'Nu Metal', 'Pop',
    'Post-Punk', 'Power Metal', 'Prog', 'Psychedelic', 'Punk', 'R&B',
    'Rap Rock', 'Rock', 'Rockabilly', 'Ska', 'Synthwave', 'Thrash',
]

GENRE_ALIASES = {
    'hip-hop': 'Hip Hop', 'hip hop': 'Hip Hop', 'hiphop': 'Hip Hop',
    'rap': 'Rap Rock', 'rap rock': 'Rap Rock', 'rapcore': 'Rap Rock',
    'alternative': 'Alt', 'alternative rock': 'Alt', 'alt rock': 'Alt',
    'r&b': 'R&B', 'r and b': 'R&B', 'rnb': 'R&B',
    'hardrock': 'Hard Rock', 'heavy metal': 'Heavy Metal',
    'nu-metal': 'Nu Metal', 'nu metal': 'Nu Metal',
    'post-punk': 'Post-Punk', 'post punk': 'Post-Punk',
    'power metal': 'Power Metal', 'power-metal': 'Power Metal',
    'progressive': 'Prog', 'progressive rock': 'Prog', 'prog rock': 'Prog',
    'psychedelic rock': 'Psychedelic', 'psychedelia': 'Psychedelic',
    'rock and roll': 'Rockabilly', 'rock & roll': 'Rockabilly',
    'k rock': 'K-Rock', 'krock': 'K-Rock',
    'glam metal': 'Glam', 'hair metal': 'Glam',
    'thrash metal': 'Thrash', 'speed metal': 'Thrash',
    'death metal': 'Melodeath', 'melodic death metal': 'Melodeath',
    'electronic': 'Synthwave', 'electronic rock': 'Synthwave',
    'edm': 'Synthwave', 'electro': 'Synthwave', 'synth': 'Synthwave',
    'punk rock': 'Punk', 'pop punk': 'Pop', 'pop-punk': 'Pop',
    'indie rock': 'Indie', 'alternative metal': 'Alt',
}

_GENRE_LOOKUP = {name.lower(): name for name in GAME_GENRES}


def game_genre(token):
    key = re.sub(r'\s+', ' ', token.strip().lower().replace('_', ' '))
    if key in _GENRE_LOOKUP:
        return _GENRE_LOOKUP[key]
    if key in GENRE_ALIASES:
        return GENRE_ALIASES[key]
    if 'metalcore' in key:
        return 'Metalcore'
    if 'metal' in key:
        return 'Metal'
    if 'punk' in key:
        return 'Punk'
    if 'rap' in key or 'hip' in key:
        return 'Hip Hop'
    if 'electronic' in key or 'synth' in key or 'house' in key or 'techno' in key:
        return 'Synthwave'
    if 'indie' in key:
        return 'Indie'
    if 'pop' in key:
        return 'Pop'
    if 'rock' in key:
        return 'Rock'
    return None


def split_genre(value):
    """Split a song.ini genre list and map it to the game's genre tags."""
    if not value:
        return ['Rock']
    result = []
    for part in re.split(r'[/,;]', value):
        part = part.strip()
        if not part:
            continue
        tag = game_genre(part)
        if tag and tag not in result:
            result.append(tag)
    return result or ['Rock']


def split_authors(value):
    if not value:
        return ['Unknown']
    parts = [part.strip() for part in re.split(r'[,;]', value) if part.strip()]
    return parts or [value.strip()]


def ini_rating(ini, *keys):
    for key in keys:
        value = number(ini.get(key))
        if value is not None and value >= 0:
            return value
    return None


def parse_year(value):
    if value is None:
        return 0
    match = re.search(r'\d{4}', str(value))
    if match:
        return int(match.group(0))
    return int(number(value, 0) or 0)


def build_meta(ini, stats, bank_ms):
    folder_name = os.path.basename(os.path.normpath(stats.get('folder', 'song')))
    chart_meta = stats.get('song_meta') or {}
    name = (ini.get('name') or chart_meta.get('name') or
            folder_name.replace('_', ' ').title() or 'Custom Song')
    artist = ini.get('artist') or chart_meta.get('artist') or 'Unknown'
    album = ini.get('album') or chart_meta.get('album') or name
    year = parse_year(ini.get('year') if ini.get('year') is not None
                      else chart_meta.get('year'))
    charter = (ini.get('charter') or ini.get('frets') or
               chart_meta.get('charter') or 'Unknown')
    if 'preview_start_time' in ini:
        preview_start = int(number(ini.get('preview_start_time'), 40000) or 0)
    else:
        preview_start = int(number(chart_meta.get('previewstart'), 40000) or 0)
        if preview_start <= 0:
            preview_start = 40000
    if 'preview_end_time' in ini:
        preview_end = number(ini.get('preview_end_time'))
    else:
        preview_end = number(chart_meta.get('previewend'))
    if preview_end is None or int(preview_end) <= preview_start:
        preview_end = preview_start + 30000
    audio_start = int(round(max(0, stats['first_note_us']) / 1000.0))

    present = {
        'guitar': bool(stats.get('has_guitar')),
        'bass': bool(stats.get('has_bass')),
        'drums': bool(stats.get('has_drums')),
        'keys': bool(stats.get('has_keys')),
        'vocals': bool(stats.get('has_vocals')),
    }
    ratings = {}
    band = ini_rating(ini, 'diff_band')
    mapping = [
        ('guitar', 'LeadGuitar', ('diff_guitar',)),
        ('bass', 'RhythmGuitar', ('diff_bass', 'diff_rhythm')),
        ('drums', 'Drums', ('diff_drums',)),
        ('drums', 'ProDrums', ('diff_drums_real', 'diff_drums')),
        ('vocals', 'Vocals', ('diff_vocals',)),
        ('keys', 'FiveLanePad', ('diff_keys',)),
    ]
    fallback = band if band is not None and band >= 0 else 1.0
    for part, key, ini_keys in mapping:
        if not present.get(part):
            ratings[key] = None
            continue
        value = ini_rating(ini, *ini_keys)
        ratings[key] = value if value is not None else fallback
    ratings['FourLanePad'] = None
    if band is None:
        values = [value for key, value in ratings.items() if value is not None]
        band = max(values) if values else 0
    ratings['Band'] = band

    return {
        'song': {
            'Name': name,
            'Artist': artist,
            'Album': album,
            'Genre': split_genre(ini.get('genre') or chart_meta.get('genre')),
            'Year': year,
            'AlbumTrack': int(number(ini.get('album_track'), 1) or 1),
            'SongLength': int(bank_ms),
            'BPM': int(stats.get('bpm') or 0),
            'Cover': False,
            'VocalGender': ('Female' if (ini.get('vocal_gender') or '').strip().lower().startswith('f') else 'Male'),
        },
        'chart': {
            'Author': split_authors(charter),
            'PreviewStart': preview_start,
            'PreviewEnd': int(preview_end),
            'AudioStart': audio_start,
        },
        'difficulty': ratings,
    }


def activate_package(out_path, mods=None):
    """Point Mods/native_pac.txt at out_path and return the stored value."""
    if mods is None:
        mods = os.path.join(ROOT, 'Mods')
    os.makedirs(mods, exist_ok=True)
    out_abs = os.path.abspath(out_path)
    rel = os.path.relpath(out_abs, mods)
    flag = rel.replace('\\', '/') if not rel.startswith('..') and not os.path.isabs(rel) else out_abs
    with open(os.path.join(mods, 'native_pac.txt'), 'w', encoding='utf-8') as handle:
        handle.write(flag + '\n')
    return flag


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Import a Clone Hero / YARG song folder or Rock Band .con into a STAGE TOUR package.')
    parser.add_argument('folder', nargs='?', default=DEFAULT_FOLDER,
                        help='Clone Hero / YARG song folder or Rock Band .con file (default: The Search)')
    parser.add_argument('--midi', '--chart', dest='midi', default=None,
                        help='chart file, .mid or .chart (default: notes.chart, notes.mid or song.mid in the folder)')
    parser.add_argument('--album', default=None, help='album art image')
    parser.add_argument('--stems', default=None,
                        help='folder with the audio files (default: the song folder)')
    parser.add_argument('--work', default=os.path.join(ROOT, 'Mods', 'dump', 'import'),
                        help='folder for the generated chart, bank and meta file')
    parser.add_argument('--out', default=os.path.join(ROOT, 'Mods', 'songs_custom.pac'))
    parser.add_argument('--pac', default=build_custom_pac.DEFAULT_PAC)
    parser.add_argument('--manifest', default=None,
                        help='plain manifest template (default: manifest.json in the data folder)')
    parser.add_argument('--data-dir', default=None,
                        help='folder with manifest.json, idhashes.txt and asset folders')
    parser.add_argument('--host', default=None,
                        help='hidden tutorial row to use (default: next free row, or the '
                             'row that holds the same Name and Artist)')
    parser.add_argument('--fresh', action='store_true',
                        help='start a new package from the base songs.pac (drops old custom tracks)')
    parser.add_argument('--no-activate', action='store_true',
                        help='keep Mods/native_pac.txt unchanged')
    args = parser.parse_args(argv)

    folder = os.path.abspath(args.folder)
    if con_file.is_con_source(folder):
        work = os.path.abspath(args.work)
        con_work = os.path.join(work, 'con')
        prepared = con_file.prepare_source(
            folder, con_work,
            stems_override=os.path.abspath(args.stems) if args.stems else None,
            midi_override=os.path.abspath(args.midi) if args.midi else None,
            album_override=os.path.abspath(args.album) if args.album else None)
        print('prepared %d song%s from %s' %
              (len(prepared), '' if len(prepared) == 1 else 's', os.path.basename(folder)))
        for index, item in enumerate(prepared):
            child = [item['folder'], '--out', args.out, '--pac', args.pac,
                     '--work', os.path.join(work, 'con_import', item['id'])]
            if args.manifest:
                child += ['--manifest', args.manifest]
            if args.data_dir:
                child += ['--data-dir', args.data_dir]
            if args.host and index == 0:
                child += ['--host', args.host]
            if args.fresh and index == 0:
                child += ['--fresh']
            if args.no_activate:
                child += ['--no-activate']
            if args.stems and len(prepared) == 1:
                child += ['--stems', os.path.abspath(args.stems)]
            if len(prepared) > 1:
                print()
                print('== song %d of %d: %s - %s' %
                      (index + 1, len(prepared), item['name'], item['artist']))
            code = main(child)
            if code:
                return code
        return 0
    if not os.path.isdir(folder):
        raise SystemExit('song folder not found: ' + folder)
    midi_path = find_chart(folder, os.path.abspath(args.midi) if args.midi else None)
    chart = convert_chart.read_chart_file(midi_path)
    chart_meta = chart.get('song') or {}
    ini_path = os.path.join(folder, 'song.ini')
    ini = read_ini(ini_path)
    album_path = find_album(folder, os.path.abspath(args.album) if args.album else None)
    audio_dir = os.path.abspath(args.stems) if args.stems else folder
    if not os.path.isdir(audio_dir):
        raise SystemExit('audio folder not found: ' + audio_dir)
    try:
        make_bank.ffmpeg_path()
    except FileNotFoundError:
        raise SystemExit('the bundled ffmpeg audio decoder was not found '
                         '(expected ModKit\\tools\\bin\\ffmpeg.exe); reinstall the mod pack')
    try:
        make_bank.select_sources(audio_dir)
    except FileNotFoundError:
        raise SystemExit('song audio not found in ' + audio_dir +
                         ' (expected stem files such as song, guitar, bass, rhythm, '
                         'drums or drums_1-4, vocals or vocals_1-2, keys, crowd, '
                         'or one full-mix audio file)')

    data_dir = os.path.abspath(args.data_dir) if args.data_dir else build_custom_pac.default_data_dir()
    manifest_path = (os.path.abspath(args.manifest) if args.manifest
                     else os.path.join(data_dir, 'manifest.json'))
    if not os.path.isdir(data_dir):
        raise SystemExit('converter data folder not found: ' + data_dir)
    if not os.path.exists(manifest_path):
        raise SystemExit('manifest template not found: ' + manifest_path)

    slug = re.sub(r'[^A-Za-z0-9_.-]+', '_',
                  os.path.basename(os.path.normpath(folder)) or 'song')
    work = os.path.abspath(args.work)
    os.makedirs(work, exist_ok=True)
    if album_path is None:
        album_path = os.path.join(work, slug + '_album.png')
        title = (ini.get('name') or chart_meta.get('name') or
                 os.path.basename(os.path.normpath(folder)).replace('_', ' ').title())
        artist = ini.get('artist') or chart_meta.get('artist') or 'Unknown Artist'
        make_placeholder_album(album_path, title, artist)
        print('no album art found; wrote placeholder cover', album_path)
    bank_path = os.path.join(work, slug + '.fsb')
    chart_path = os.path.join(work, slug + '.stsg')
    meta_path = os.path.join(work, slug + '.json')

    print('== 1. audio bank')
    try:
        bank, frames = make_bank.build_with_info(audio_dir, RATE)
    except FileNotFoundError as exc:
        raise SystemExit('missing audio file: ' + str(exc))
    except subprocess.CalledProcessError as exc:
        raise SystemExit('ffmpeg could not decode the song audio: ' + str(exc))
    with open(bank_path, 'wb') as handle:
        handle.write(bank)
    bank_ms = int(round(max(frames.values()) / float(RATE) * 1000))
    print('wrote', bank_path, 'size', len(bank), 'duration', bank_ms, 'ms')

    print('== 2. chart')
    stats = convert_chart.convert(midi_path, album_path, chart_path,
                                  length_ms=bank_ms, chart=chart)
    print('wrote', chart_path, 'size', stats['size'],
          'tempo', stats['bpm'], 'sections', stats['sections'])
    print('guitar', stats['guitar'], 'bass', stats['bass'],
          'drums', stats['drums'], 'vocals', stats['vocals'], 'keys', stats['keys'])
    print('cover', stats['cover_len'], 'bytes md5', stats['cover_md5'])
    if not any(stats.get(part) for part in ('guitar', 'bass', 'drums', 'vocals', 'keys')):
        raise SystemExit('chart has no playable notes: ' + midi_path)

    print('== 3. package')
    stats['folder'] = folder
    meta = build_meta(ini, stats, bank_ms)
    with open(meta_path, 'w', encoding='utf-8') as handle:
        json.dump(meta, handle, indent=1)
    result = build_custom_pac.build_package(
        args.pac, args.out, chart_path, bank_path, manifest_path,
        host=args.host, meta=meta, fresh=args.fresh, data_dir=data_dir)

    print('imported %s - %s into slot %s (%s)' %
          (meta['song']['Name'], meta['song']['Artist'], result['host'],
           'replaced' if result.get('replaced') else 'added'))
    print('package', args.out, 'at', result['size'], 'bytes,',
          result['track_count'], 'custom track' +
          ('' if result['track_count'] == 1 else 's'))
    if not args.no_activate:
        flag = activate_package(args.out)
        print('package selected for the game: Mods/native_pac.txt ->', flag)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
