#!/usr/bin/env python3
"""Build the self-contained Windows converter: ModKit/tools/StageTourConverter.exe.

PyInstaller packs the Python runtime, Pillow, cryptography, the converter
scripts and converter_data into one exe. The installed converter therefore
needs no Python install. Installer/build.py copies the exe and the bundled
ffmpeg (ModKit/tools/bin/ffmpeg.exe) into the installer payload.

Usage: python Installer/build_converter.py
"""
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
BUILD = os.path.join(HERE, 'build')
TOOLS = os.path.join(ROOT, 'ModKit', 'tools')
OUT = os.path.join(TOOLS, 'StageTourConverter.exe')
ENTRY = os.path.join(TOOLS, 'convert_song.py')
DATA = os.path.join(TOOLS, 'converter_data')
FFMPEG = os.path.join(TOOLS, 'bin', 'ffmpeg.exe')
FFMPEG_VERSION = '0.8.2'
FFMPEG_WHEEL = 'imageio_ffmpeg-0.8.2-py3-none-win_amd64.whl'
FFMPEG_MEMBER = 'imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe'
PYINSTALLER_VERSION = '6.22.3'


def build_env():
    """Use PyInstaller from the local build folder, install it there if needed."""
    local = os.path.join(BUILD, 'pyinstaller_tool')
    if not os.path.isdir(os.path.join(local, 'PyInstaller')):
        os.makedirs(local, exist_ok=True)
        subprocess.run([
            sys.executable, '-m', 'pip', 'install', '--quiet',
            '--disable-pip-version-check', '--target', local,
            'pyinstaller==' + PYINSTALLER_VERSION,
        ], check=True)
    env = os.environ.copy()
    env['PYTHONPATH'] = local + (
        os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    return env


def ensure_ffmpeg():
    """Extract the bundled ffmpeg exe from the imageio-ffmpeg wheel."""
    if os.path.isfile(FFMPEG):
        return
    wheels = os.path.join(BUILD, '_wheels')
    os.makedirs(wheels, exist_ok=True)
    wheel = os.path.join(wheels, FFMPEG_WHEEL)
    if not os.path.isfile(wheel):
        subprocess.run([
            sys.executable, '-m', 'pip', 'download', '--only-binary=:all:',
            '--no-deps', '-d', wheels, 'imageio-ffmpeg==' + FFMPEG_VERSION,
        ], check=True)
    os.makedirs(os.path.dirname(FFMPEG), exist_ok=True)
    with zipfile.ZipFile(wheel) as zf:
        with zf.open(FFMPEG_MEMBER) as src, open(FFMPEG, 'wb') as dst:
            shutil.copyfileobj(src, dst)


def main():
    ensure_ffmpeg()
    env = build_env()
    work = os.path.join(BUILD, 'pyinstaller', 'work')
    spec = os.path.join(BUILD, 'pyinstaller', 'spec')
    os.makedirs(work, exist_ok=True)
    os.makedirs(spec, exist_ok=True)
    cmd = [
        sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
        '--onefile', '--console', '--name', 'StageTourConverter',
        '--icon', os.path.join(HERE, 'icon.ico'),
        '--paths', TOOLS,
        '--add-data', DATA + os.pathsep + 'converter_data',
        '--distpath', TOOLS, '--workpath', work, '--specpath', spec,
        ENTRY,
    ]
    print('>', ' '.join(cmd))
    subprocess.run(cmd, cwd=ROOT, env=env, check=True)
    if not os.path.isfile(OUT):
        raise SystemExit('converter build did not produce ' + OUT)
    print('converter: %s (%d bytes)' % (OUT, os.path.getsize(OUT)))


if __name__ == '__main__':
    main()
