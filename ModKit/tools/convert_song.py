#!/usr/bin/env python3
"""Convert Clone Hero / YARG song folders and Rock Band .con packages.

The converter reads a chart (notes.chart, notes.mid or song.mid), optional
song.ini and album art, and the song audio from the folder. YARG stem names
work: song (background), guitar, rhythm, bass, drums or drums_1..4, vocals or
vocals_1..2, keys, crowd and count-in. A folder with one audio file uses it
as the full mix. Rock Band .con packages (CON, LIVE or PIRS) are read too:
the songs.dta, chart, album art and MOGG audio are extracted (encrypted
MOGG types 0x0B to 0x10 are decrypted), and every song in the package is
converted.

Each conversion adds the track to Mods/songs_custom.pac (29 hidden tutorial
slots in one package). Converting the same Name and Artist again replaces
that track. Mods/native_pac.txt is set so the game loads the package.

Modes (StageTourConverter.exe, or python convert_song.py from source):
    StageTourConverter.exe <song folder | song.con> [--out PATH] [--work DIR]
                           [--fresh] [--host ID] [--no-activate]
                           [--chart PATH] [--album PATH] [--stems DIR]
    StageTourConverter.exe --list [--json] [--out PATH]
    StageTourConverter.exe --remove HOST [--out PATH]
    StageTourConverter.exe --merge OTHER.pac [OTHER.pac ...] [--out PATH]
    StageTourConverter.exe --scan-instruments MODS_DIR [--library DIR] [--json]
    StageTourConverter.exe --convert-instruments MODS_DIR [--library DIR] [--replace]
Common options: --out PATH (default Mods/songs_custom.pac), --pac PATH
(default StageTour_Data/StreamingAssets/songs.pac), --no-activate.
"""
import argparse
import json
import os
import re
import sys

if not getattr(sys, 'frozen', False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_custom_pac
import con_file
import convert_instrument
import import_song
import tool_paths

HERE = tool_paths.tool_dir()
ROOT = tool_paths.root_dir()


def data_dir():
    return tool_paths.data_dir()


def native_pac_paths(out_abs):
    """Return the Mods/native_pac.txt path and whether it points at out_abs."""
    mods = os.path.join(ROOT, 'Mods')
    flag = os.path.join(mods, 'native_pac.txt')
    if not os.path.isfile(flag):
        return flag, False
    try:
        with open(flag, encoding='utf-8-sig') as handle:
            text = handle.read().strip()
    except OSError:
        return flag, False
    if not text:
        return flag, False
    candidate = text if os.path.isabs(text) else os.path.join(mods, text)
    same = (os.path.normcase(os.path.abspath(candidate)) ==
            os.path.normcase(os.path.abspath(out_abs)))
    return flag, same


def run_mode(func):
    try:
        return func()
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return exc.code
        print('error:', exc.code, file=sys.stderr)
        return 1


def do_list(args, out):
    summary = build_custom_pac.library_summary(out, data_dir=data_dir(), pac=args.pac)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    print('package:', summary['package'])
    count = summary['count']
    if count == 0:
        print('No custom tracks in this package.')
    else:
        print('%d custom track%s. Free hidden tutorial slots: %d of %d.' %
              (count, '' if count == 1 else 's', summary['free'],
               summary['capacity']))
        for index, track in enumerate(summary['tracks'], 1):
            print('  %d. %s - %s   [slot: %s]' %
                  (index, track['name'], track['artist'], track['host']))
    if count and summary['free'] == 0:
        print('The package has no free slot. Remove a track before you add another.')
    return 0


def do_remove(args, out):
    result = build_custom_pac.remove_tracks(out, args.remove,
                                            data_dir=data_dir(), pac=args.pac)
    for track in result['removed']:
        print('removed %s - %s (slot %s)' %
              (track['name'], track['artist'], track['host']))
    out_abs = os.path.abspath(out)
    if result['deleted']:
        print('deleted', out, '(no custom tracks left)')
        if not args.no_activate:
            flag, points = native_pac_paths(out_abs)
            if points:
                try:
                    os.remove(flag)
                    print('cleared Mods/native_pac.txt because it pointed to the removed package')
                except OSError as exc:
                    print('could not clear Mods/native_pac.txt:', exc, file=sys.stderr)
    else:
        print('%d custom track%s remain in %s' %
              (result['remaining'], '' if result['remaining'] == 1 else 's', out))
    return 0


def do_merge(args, out):
    result = build_custom_pac.import_packages(out, args.merge,
                                              data_dir=data_dir(), pac=args.pac)
    for track in result['imported']:
        print('imported %s - %s -> slot %s (%s)' %
              (track['name'], track['artist'], track['host'],
               os.path.basename(track['source'])))
    for skip in result['skipped']:
        label = ('%s - %s' % (skip['name'], skip['artist'])).strip(' -')
        print('skipped %s: %s' % (label, skip['reason']))
    if result['imported_count']:
        if not args.no_activate:
            flag = import_song.activate_package(out)
            print('package selected for the game: Mods/native_pac.txt ->', flag)
        print('%d track%s imported. %d custom track%s now in %s' %
              (result['imported_count'],
               '' if result['imported_count'] == 1 else 's',
               result['track_count'],
               '' if result['track_count'] == 1 else 's', out))
    else:
        print('No new custom tracks were imported.')
    return 0


def do_scan_instruments(args):
    ns = argparse.Namespace(
        scan=os.path.abspath(args.scan_instruments),
        library=os.path.abspath(args.library) if args.library else None,
        json=args.json)
    return convert_instrument.cmd_scan(ns)


def do_convert_instruments(args):
    ns = argparse.Namespace(
        convert=os.path.abspath(args.convert_instruments),
        library=os.path.abspath(args.library) if args.library else None,
        replace=args.replace)
    return convert_instrument.cmd_convert(ns)


def do_convert(args, parser, out):
    if not args.folder:
        parser.error('song folder is required (or use --list, --remove, --merge or --convert-instruments)')
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder) and not con_file.is_con_file(folder):
        parser.error('song folder or .con file not found: ' + folder)
    if args.work:
        work = os.path.abspath(args.work)
    else:
        slug = re.sub(r'[^A-Za-z0-9_.-]+', '_',
                      os.path.basename(os.path.normpath(folder)) or 'song')
        work = os.path.join(ROOT, 'Mods', 'convert', slug)

    print('STAGE TOUR custom track converter')
    print('song source:', folder)
    print('output package:', out)

    child = [folder, '--out', out, '--work', work]
    if args.midi:
        child += ['--midi', args.midi]
    if args.album:
        child += ['--album', args.album]
    if args.stems:
        child += ['--stems', args.stems]
    if args.host:
        child += ['--host', args.host]
    if args.fresh:
        child += ['--fresh']
    if args.no_activate:
        child += ['--no-activate']
    if args.pac:
        child += ['--pac', args.pac]
    child += ['--data-dir', data_dir()]

    try:
        code = import_song.main(child)
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return exc.code
        print('error:', exc.code, file=sys.stderr)
        return 1
    if code:
        return code
    print('done')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Convert Clone Hero / YARG song folders or Rock Band .con packages into STAGE TOUR custom tracks.')
    parser.add_argument('folder', nargs='?',
                        help='Clone Hero/YARG song folder or Rock Band .con file')
    parser.add_argument('--out', default=None,
                        help='output package (default: Mods/songs_custom.pac)')
    parser.add_argument('--pac', default=None,
                        help='base songs.pac (default: StageTour_Data/StreamingAssets/songs.pac)')
    parser.add_argument('--work', default=None,
                        help='folder for generated files (default: Mods/convert/<song name>)')
    parser.add_argument('--midi', '--chart', dest='midi', default=None,
                        help='chart file, .mid or .chart (default: notes.chart, notes.mid or song.mid)')
    parser.add_argument('--album', default=None, help='album art image')
    parser.add_argument('--stems', default=None,
                        help='folder with the audio files (default: the song folder)')
    parser.add_argument('--host', default=None,
                        help='hidden tutorial row to use (default: next free row, or the '
                             'row that holds the same Name and Artist)')
    parser.add_argument('--fresh', action='store_true',
                        help='start a new package from the base songs.pac (drops old custom tracks)')
    parser.add_argument('--no-activate', action='store_true',
                        help='keep Mods/native_pac.txt unchanged')
    parser.add_argument('--list', action='store_true',
                        help='list the custom tracks in the package and exit')
    parser.add_argument('--json', action='store_true',
                        help='with --list, print JSON')
    parser.add_argument('--remove', action='append', default=[], metavar='HOST',
                        help='remove the custom track in this hidden tutorial slot')
    parser.add_argument('--merge', nargs='+', default=None, metavar='PAC',
                        help='add custom tracks from other package files')
    parser.add_argument('--scan-instruments', default=None, metavar='MODS_DIR',
                        help='scan a GHWTDE DATA/MODS folder for convertible instruments')
    parser.add_argument('--convert-instruments', default=None, metavar='MODS_DIR',
                        help='convert GHWTDE instrument mods from a DATA/MODS folder')
    parser.add_argument('--library', default=None,
                        help='instrument library folder (default: Mods/Instruments)')
    parser.add_argument('--replace', action='store_true',
                        help='with --convert-instruments, rebuild packs that are already installed')
    args = parser.parse_args(argv)

    if args.scan_instruments is not None:
        return run_mode(lambda: do_scan_instruments(args))
    if args.convert_instruments is not None:
        return run_mode(lambda: do_convert_instruments(args))

    if args.pac and not os.path.isabs(args.pac):
        args.pac = os.path.abspath(args.pac)
    if args.out:
        out = os.path.abspath(args.out)
    else:
        out = os.path.join(ROOT, 'Mods', 'songs_custom.pac')

    if args.list:
        return run_mode(lambda: do_list(args, out))
    if args.remove:
        return run_mode(lambda: do_remove(args, out))
    if args.merge:
        return run_mode(lambda: do_merge(args, out))
    return run_mode(lambda: do_convert(args, parser, out))


if __name__ == '__main__':
    raise SystemExit(main())
