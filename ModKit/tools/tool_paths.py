import os
import shutil
import sys


def tool_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def root_dir():
    return os.path.abspath(os.path.join(tool_dir(), '..', '..'))


def data_dir():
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
