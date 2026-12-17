# Stage Tour Definitive Edition

All-in-one mod pack for **Stage Tour** on Windows. One installer finds your Steam copy and adds the mod loader, Mod Launcher, custom track converter, 551 ported instrument packs (416 guitars, 73 basses and 62 drum sets), mod folders and key bindings that stay bound.

**Download:** https://stde.freebuff.site  
**Website source:** `Website/`

## VirusTotal check

The `StageTourModLauncher.exe` bundled with **v1.8** was checked on VirusTotal. The v2.1 launcher has not been scanned yet.

| Item | Value |
| --- | --- |
| File | `StageTourModLauncher.exe` (v1.8) |
| Size | 68.64 MB |
| Result | **0 / 61** security vendors flagged this file as malicious |
| SHA-256 | `9c94abf7d57b2e665445271b57033537eab75d75798a9c0e83e35131f4b7ff18` |
| Report | https://www.virustotal.com/gui/file/9c94abf7d57b2e665445271b57033537eab75d75798a9c0e83e35131f4b7ff18/detection |

The report screenshot is in [`Website/public/assets/virustotal-check.webp`](Website/public/assets/virustotal-check.webp).

This scan covers `StageTourModLauncher.exe`, not the installer wrapper. The installer is new and not code-signed, so Windows SmartScreen can show a warning. Use the official website or this repository to check the files.

## What is in this repository

| Path | Contents |
| --- | --- |
| `Launcher/` | C# source for `StageTourModLauncher.exe` (Windows Forms, .NET 8): Play with mods, Play without mods, Convert track, Convert instruments, Mod folders, Controls and updates |
| `Installer/` | C# source for `StageTourDefinitiveEdition-Setup.exe`, payload build script (`build.py`), converter build script and logo assets |
| `ModKit/` | C# source for the BepInEx 6 IL2CPP plugin (`StageTourModKit.dll`): custom tracks, ported instrument packs (models, textures, A-Z lists, drum placement), controls, lip sync and flow fixes |
| `ModKit/PacExtract/` | Standalone .NET tool source that decrypts and extracts `songs.pac` for inspection; its `keys.bin` table is generated from your own game copy (not included) |
| `ModKit/tools/` | Python track and GHWTDE instrument converter scripts, chart/audio helpers, build notes and third-party notices |
| `Website/` | Public website: static HTML/CSS/JS in `public/`, Worker entrypoint and local preview server |
| `StageTourDefinitiveEdition-README.txt` | Player readme installed with the mod pack |

## Build from source

You need Windows, .NET 8 SDK (and .NET 6 SDK for PacExtract), Python 3 and a copy of Stage Tour with BepInEx 6 installed for the Mod Kit references.

A full installer build also needs local files that are not part of this repository:

- `Installer/bepinex.zip`: the BepInEx 6.0.0-be.793 x64 IL2CPP archive to bundle in Setup.
- `ModKit/tools/converter_data/`: converter template manifest, default art and extracted data from your own game copy.
- `ModKit/PacExtract/keys.bin`: generated from your own game copy before building PacExtract.
- `Mods/Instruments/`: the ported guitar, bass and drum set packs bundled into the installer payload. The public installer includes them; they are not committed to this repository. Only runtime files (`manifest.json`, `model.bin`, `textures/*.png`) are packed; authoring folders such as `src/` are left out.
- `Mods/README.md`, `Mods/manifest.example.json` and `Mods/controls/PlayerActions.json`, `Mods/controls/DefaultInputActions.json`: the shipped `Mods` docs, example manifest and the game's input action dumps.

The script downloads PyInstaller and the FFmpeg wheel into `Installer/build/` when needed.

### Mod Launcher

```bash
cd Launcher
dotnet build -c Release
```

### Mod Kit plugin

The plugin references Unity and game interop DLLs from `BepInEx/` in the game folder. By default `GameRoot` is the parent folder of `ModKit/`. Set it if your game is elsewhere:

```bash
cd ModKit
dotnet build -c Release -p:GameRoot="C:\Program Files (x86)\Steam\steamapps\common\STAGE TOUR"
```

Copy `bin/Release/net6.0/StageTourModKit.dll` to `BepInEx/plugins/` in the game folder.

### PacExtract

Generate `keys.bin` from your own game copy first (needs `StageTour_Data/StreamingAssets/songs.pac`, `Mods/dump/idhashes.txt` and `Mods/dump/assets/<song>.png`):

```bash
python ModKit/tools/make_pac_keys.py
cd ModKit/PacExtract
dotnet build -c Release
```

### Installer and website metadata

```bash
python Installer/build.py
```

This builds the plugin, publishes the self-contained Mod Launcher, packs the payload (including `Mods/Instruments/`), builds `Installer/dist/StageTourDefinitiveEdition-Setup.exe` and writes `Website/public/version.json` (version, size and SHA-256 shown on the site). It expects the local inputs above (`Installer/bepinex.zip`, `ModKit/tools/converter_data/`, `Mods/Instruments/` and the `Mods/` docs and controls files) to exist first and stops with a missing-file error if any is absent.

### Website local preview

```bash
node Website/dev-server.mjs
```

Open `http://127.0.0.1:8787`. The dev server serves `/download` from `Installer/dist/StageTourDefinitiveEdition-Setup.exe` when that file exists.

## Not included in this repository

- Game files and game data from Stage Tour, including the generated PacExtract key table (`ModKit/PacExtract/keys.bin`) and extracted converter template data (`ModKit/tools/converter_data/`).
- Music, songs, custom track packs, venues and characters. Instrument packs are kept out of this repository too, but the public installer bundles the ported packs from `Mods/Instruments/`.
- BepInEx and .NET runtime binaries, the `Installer/bepinex.zip` payload archive, prebuilt executables, compiled build output and bundled converter binaries.
- Temporary debug scaffolding and raw dumped game bytes.
- Deployment files and credentials for the website.

See `ModKit/tools/THIRD-PARTY-NOTICES.txt` and `ModKit/tools/licenses/` for third-party components used by the converter.

## Notes

- This is a fan-made mod project. It is not affiliated with or endorsed by RedOctane Games, Steam or the Stage Tour developers.
- Use mods offline only. Do not use mods in online sessions or on leaderboards.
- The mod pack never changes `StageTour_Data/StreamingAssets/songs.pac`. Custom tracks are stored in separate package files under `Mods/`.
