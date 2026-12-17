#!/usr/bin/env python3
"""Build Stage Tour Definitive Edition: launcher, payload zip and Setup.exe.

Outputs:
  Installer/dist/StageTourDefinitiveEdition-Setup.exe
  Website/public/version.json (download metadata for the site)

The build is local and needs the .NET 8 SDK (for the launcher) and the
Microsoft.NETFramework.ReferenceAssemblies NuGet package (for Setup). It
rebuilds ModKit/tools/StageTourConverter.exe with build_converter.py when the
exe is missing or older than its sources; PyInstaller is fetched into
Installer/build/pyinstaller_tool when needed.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
BUILD = os.path.join(HERE, 'build')
DIST = os.path.join(HERE, 'dist')
VERSION = '2.1'

TOOLS = [
    'convert_song.py', 'convert_instrument.py', 'import_song.py', 'convert_chart.py', 'chart_file.py',
    'build_custom_pac.py', 'pac_crypto.py', 'make_bank.py', 'tool_paths.py',
    'con_file.py', 'mogg_crypto.py', 'hmx_image.py',
    'chartformat.py', 'decode_guitar.py', 'midi_chart.py', 'trackprefix.py',
    'vocals.py', 'write_notes.py',
]


def run(cmd, cwd=None):
    print('>', ' '.join(cmd))
    result = subprocess.run(cmd, cwd=cwd or ROOT)
    if result.returncode != 0:
        raise SystemExit('command failed: ' + ' '.join(cmd))


def clean_dir(path):
    if os.path.isdir(path):
        shutil.rmtree(path)
    os.makedirs(path, exist_ok=True)


def ensure_converter():
    """Build StageTourConverter.exe when missing or older than its sources."""
    converter = os.path.join(ROOT, 'ModKit', 'tools', 'StageTourConverter.exe')
    ffmpeg = os.path.join(ROOT, 'ModKit', 'tools', 'bin', 'ffmpeg.exe')
    sources = [os.path.join(ROOT, 'ModKit', 'tools', name) for name in TOOLS]
    sources.append(os.path.join(HERE, 'build_converter.py'))
    sources.append(os.path.join(ROOT, 'ModKit', 'tools', 'THIRD-PARTY-NOTICES.txt'))
    for folder in (os.path.join(ROOT, 'ModKit', 'tools', 'converter_data'),
                   os.path.join(ROOT, 'ModKit', 'tools', 'bin'),
                   os.path.join(ROOT, 'ModKit', 'tools', 'licenses')):
        for base, _dirs, names in os.walk(folder):
            sources += [os.path.join(base, name) for name in names]
    rebuild = '--rebuild-converter' in sys.argv
    if os.path.isfile(converter) and not rebuild:
        stamp = os.path.getmtime(converter)
        rebuild = any(os.path.isfile(p) and os.path.getmtime(p) > stamp for p in sources)
    if rebuild or not os.path.isfile(converter) or not os.path.isfile(ffmpeg):
        run([sys.executable, os.path.join(HERE, 'build_converter.py')], cwd=ROOT)
    if not os.path.isfile(converter) or not os.path.isfile(ffmpeg):
        raise SystemExit('converter build is incomplete; run python Installer/build_converter.py')
    return converter, ffmpeg


def build_launcher():
    out = os.path.join(BUILD, 'launcher')
    clean_dir(out)
    run([
        'dotnet', 'publish', os.path.join('Launcher', 'StageTourLauncher.csproj'),
        '-c', 'Release', '-r', 'win-x64', '--self-contained', 'true',
        '-p:PublishSingleFile=true',
        '-p:IncludeNativeLibrariesForSelfExtract=true',
        '-p:EnableCompressionInSingleFile=true',
        '-p:DebugType=None', '-p:DebugSymbols=false',
        '-o', out,
    ], cwd=ROOT)
    exe = os.path.join(out, 'StageTourModLauncher.exe')
    if not os.path.isfile(exe):
        raise SystemExit('launcher publish did not produce ' + exe)
    return exe


def build_plugin():
    run(['dotnet', 'build', os.path.join('ModKit', 'StageTourModKit.csproj'), '-c', 'Release', '-v', 'q'], cwd=ROOT)
    dll = os.path.join(ROOT, 'ModKit', 'bin', 'Release', 'net6.0', 'StageTourModKit.dll')
    if not os.path.isfile(dll):
        raise SystemExit('plugin build did not produce ' + dll)
    return dll


def stage_payload(launcher_exe, plugin_dll):
    stage = os.path.join(BUILD, 'payload')
    clean_dir(stage)

    bepinex_zip = os.path.join(HERE, 'bepinex.zip')
    if not os.path.isfile(bepinex_zip):
        raise SystemExit('missing ' + bepinex_zip)
    with zipfile.ZipFile(bepinex_zip, 'r') as zf:
        for info in zf.infolist():
            name = info.filename.replace('\\', '/')
            if not name or name.endswith('/'):
                continue
            if name in ('BepInEx/LogOutput.log', 'BepInEx/ErrorLog.log'):
                continue
            if name.startswith('BepInEx/cache/') or name.startswith('BepInEx/interop/') or name.startswith('BepInEx/unity-libs/'):
                continue
            dest = os.path.join(stage, name.replace('/', os.sep))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info, 'r') as src, open(dest, 'wb') as out:
                shutil.copyfileobj(src, out)

    # Plugin goes into BepInEx/plugins.
    plugins = os.path.join(stage, 'BepInEx', 'plugins')
    os.makedirs(plugins, exist_ok=True)
    shutil.copy2(plugin_dll, os.path.join(plugins, 'StageTourModKit.dll'))

    # Launcher (self-contained, one file) at the game root.
    shutil.copy2(launcher_exe, os.path.join(stage, 'StageTourModLauncher.exe'))

    # Quick guide at the game root.
    shutil.copy2(os.path.join(HERE, 'README.txt'), os.path.join(stage, 'StageTourDefinitiveEdition-README.txt'))

    # Converter tools and template data.
    tools_src = os.path.join(ROOT, 'ModKit', 'tools')
    tools_dst = os.path.join(stage, 'ModKit', 'tools')
    os.makedirs(tools_dst, exist_ok=True)
    for name in TOOLS:
        src = os.path.join(tools_src, name)
        if not os.path.isfile(src):
            raise SystemExit('missing tool ' + src)
        shutil.copy2(src, os.path.join(tools_dst, name))
    converter_src = os.path.join(tools_src, 'StageTourConverter.exe')
    if not os.path.isfile(converter_src):
        raise SystemExit('missing converter: ' + converter_src)
    shutil.copy2(converter_src, os.path.join(tools_dst, 'StageTourConverter.exe'))
    bin_src = os.path.join(tools_src, 'bin')
    bin_dst = os.path.join(tools_dst, 'bin')
    os.makedirs(bin_dst, exist_ok=True)
    for name in ('ffmpeg.exe', 'FFMPEG-LICENSE.txt', 'FFMPEG-README.txt'):
        src = os.path.join(bin_src, name)
        if not os.path.isfile(src):
            raise SystemExit('missing bundled decoder file: ' + src)
        shutil.copy2(src, os.path.join(bin_dst, name))
    licenses_src = os.path.join(tools_src, 'licenses')
    if not os.path.isdir(licenses_src):
        raise SystemExit('missing license folder: ' + licenses_src)
    shutil.copytree(licenses_src, os.path.join(tools_dst, 'licenses'))
    notices_src = os.path.join(tools_src, 'THIRD-PARTY-NOTICES.txt')
    if not os.path.isfile(notices_src):
        raise SystemExit('missing third-party notices: ' + notices_src)
    shutil.copy2(notices_src, os.path.join(tools_dst, 'THIRD-PARTY-NOTICES.txt'))
    shutil.copytree(os.path.join(tools_src, 'converter_data'), os.path.join(tools_dst, 'converter_data'))

    # Input dumps for the Controls tab. Do not ship bindings.json: keep the
    # player's own keys (or the game defaults on a fresh install).
    controls_dst = os.path.join(stage, 'Mods', 'controls')
    os.makedirs(controls_dst, exist_ok=True)
    for name in ('PlayerActions.json', 'DefaultInputActions.json'):
        src = os.path.join(ROOT, 'Mods', 'controls', name)
        if not os.path.isfile(src):
            raise SystemExit('missing input dump ' + src)
        shutil.copy2(src, os.path.join(controls_dst, name))

    # Docs and folder manifest examples.
    os.makedirs(os.path.join(stage, 'Mods'), exist_ok=True)
    shutil.copy2(os.path.join(ROOT, 'Mods', 'README.md'), os.path.join(stage, 'Mods', 'README.md'))
    shutil.copy2(os.path.join(ROOT, 'Mods', 'manifest.example.json'), os.path.join(stage, 'Mods', 'manifest.example.json'))

    # Ported instrument packs ship with the installer. They stay out of git,
    # but the public installer payload includes the local Mods/Instruments tree.
    # Copy only runtime files (manifest, model and textures) so authoring
    # folders such as src/ with blend files, scripts and logs do not ship.
    instruments_src = os.path.join(ROOT, 'Mods', 'Instruments')
    if not os.path.isdir(instruments_src):
        raise SystemExit('missing instrument packs: ' + instruments_src)
    instruments_dst = os.path.join(stage, 'Mods', 'Instruments')
    if os.path.exists(instruments_dst):
        shutil.rmtree(instruments_dst)
    os.makedirs(instruments_dst)
    staged_packs = 0
    for pack in sorted(os.listdir(instruments_src)):
        src_pack = os.path.join(instruments_src, pack)
        if not os.path.isdir(src_pack):
            continue
        manifest = os.path.join(src_pack, 'manifest.json')
        model = os.path.join(src_pack, 'model.bin')
        if not os.path.isfile(manifest) or not os.path.isfile(model):
            raise SystemExit('instrument pack is incomplete: ' + src_pack)
        dst_pack = os.path.join(instruments_dst, pack)
        os.makedirs(dst_pack, exist_ok=True)
        shutil.copy2(manifest, dst_pack)
        shutil.copy2(model, dst_pack)
        tex_src = os.path.join(src_pack, 'textures')
        if os.path.isdir(tex_src):
            tex_dst = os.path.join(dst_pack, 'textures')
            os.makedirs(tex_dst, exist_ok=True)
            for name in sorted(os.listdir(tex_src)):
                src_file = os.path.join(tex_src, name)
                if name.lower().endswith('.png') and os.path.isfile(src_file):
                    shutil.copy2(src_file, tex_dst)
        staged_packs += 1
    if staged_packs == 0:
        raise SystemExit('no instrument packs found in ' + instruments_src)
    print('instrument packs staged: %d' % staged_packs)

    # Keep user data out of the package.
    for forbidden in ('Mods/native_pac.txt', 'Mods/songs_custom.pac', 'Mods/controls/bindings.json'):
        p = os.path.join(stage, forbidden.replace('/', os.sep))
        if os.path.exists(p):
            os.remove(p)
    return stage


def make_zip(stage, zip_path):
    files = []
    for base, dirs, names in os.walk(stage):
        dirs.sort()
        for name in sorted(names):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, stage).replace(os.sep, '/')
            files.append((full, rel))
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for full, rel in files:
            zf.write(full, rel)
    print('payload.zip: %d files, %.1f MB' % (len(files), os.path.getsize(zip_path) / 1048576.0))
    return len(files)


def build_setup():
    out = os.path.join(BUILD, 'setup')
    clean_dir(out)
    run([
        'dotnet', 'build', os.path.join(HERE, 'StageTourDefinitiveEdition.Setup.csproj'),
        '-c', 'Release', '-v', 'q', '-o', out,
    ], cwd=HERE)
    exe = os.path.join(out, 'StageTourDefinitiveEdition-Setup.exe')
    if not os.path.isfile(exe):
        raise SystemExit('setup build did not produce ' + exe)
    return exe


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def sync_site_fallbacks(meta):
    """Keep the no-JS fallback values in the site HTML in step with version.json."""
    public = os.path.join(ROOT, 'Website', 'public')
    if not os.path.isdir(public):
        return
    size = '%.1f MB' % meta['megabytes']
    for name in ('index.html', 'disclaimer.html'):
        path = os.path.join(public, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as f:
            html = f.read()
        html = re.sub(r'(<(?:span|strong) data-version>)[^<]*(</(?:span|strong)>)',
                      lambda m: m.group(1) + meta['version'] + m.group(2), html)
        html = re.sub(r'(<(?:span|strong) data-size>)[^<]*(</(?:span|strong)>)',
                      lambda m: m.group(1) + size + m.group(2), html)
        html = re.sub(r'(<code data-sha>)[^<]*(</code>)',
                      lambda m: m.group(1) + meta['sha256'] + m.group(2), html)
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(html)


def check_versions():
    """Keep the launcher and setup assembly versions equal to VERSION."""
    for rel in ('Launcher/StageTourLauncher.csproj',
                'Installer/StageTourDefinitiveEdition.Setup.csproj'):
        path = os.path.join(ROOT, rel.replace('/', os.sep))
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        match = re.search(r'<Version>\s*([^<\s]+)\s*</Version>', text)
        if not match or match.group(1) != VERSION:
            raise SystemExit('%s version does not match VERSION %s' % (rel, VERSION))


def main():
    os.makedirs(BUILD, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)

    check_versions()
    ensure_converter()
    plugin_dll = build_plugin()
    launcher_exe = build_launcher()
    stage = stage_payload(launcher_exe, plugin_dll)
    payload_zip = os.path.join(BUILD, 'payload.zip')
    make_zip(stage, payload_zip)

    setup_exe = build_setup()
    final_exe = os.path.join(DIST, 'StageTourDefinitiveEdition-Setup.exe')
    shutil.copy2(setup_exe, final_exe)

    size = os.path.getsize(final_exe)
    digest = sha256(final_exe)
    meta = {
        'name': 'Stage Tour Definitive Edition',
        'version': VERSION,
        'filename': 'StageTourDefinitiveEdition-Setup.exe',
        'bytes': size,
        'megabytes': round(size / 1048576.0, 1),
        'sha256': digest,
        'url': '/download',
        'built': time.strftime('%Y-%m-%d', time.gmtime()),
        'requires': 'Windows 10 or 11 (64-bit) and Stage Tour on Steam',
    }
    public = os.path.join(ROOT, 'Website', 'public')
    os.makedirs(public, exist_ok=True)
    with open(os.path.join(public, 'version.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=2)
        f.write('\n')
    sync_site_fallbacks(meta)

    print('Setup: %s (%.1f MB)' % (final_exe, size / 1048576.0))
    print('SHA-256:', digest)


if __name__ == '__main__':
    main()
