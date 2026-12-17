#!/usr/bin/env python3
"""Shared paths for the converter, in source form or frozen exe form."""
import os
import shutil
import sys


def tool_dir():
    """Folder that holds the tools: the exe folder when frozen, else this folder."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def root_dir():
    """Game root: two folders above ModKit/tools."""
    return os.path.abspath(os.path.join(tool_dir(), '..', '..'))


def data_dir():
    """Template folder: beside the tools, inside the frozen exe, else Mods/dump."""
    base = tool_dir()
    packaged = os.path.join(base, 'converter_data')
    if os.path.isdir(packaged):
        return packaged
    if getattr(sys, 'frozen', False):
        bundled = os.path.join(getattr(sys, '_MEIPASS', ''), 'converter_data')
        if os.path.isdir(bundled):
            return bundled
    return os.path.join(root_dir(), 'Mods', 'dump')


def ffmpeg_path():
    """Find the bundled ffmpeg, STAGE_TOUR_FFMPEG, or ffmpeg in PATH."""
    env = os.environ.get('STAGE_TOUR_FFMPEG')
    if env and os.path.isfile(env):
        return env
    base = tool_dir()
    for candidate in (os.path.join(base, 'bin', 'ffmpeg.exe'),
                      os.path.join(base, 'ffmpeg.exe')):
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which('ffmpeg')
    if found:
        return found
    raise FileNotFoundError('ffmpeg not found (looked for ' +
                            os.path.join(base, 'bin', 'ffmpeg.exe') +
                            ' and in PATH)')
