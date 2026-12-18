# Stage Tour Mod Launcher

`StageTourModLauncher.exe` sits in the game folder next to `StageTour.exe`.

## Play

- **Play with mods** - starts the game with BepInEx and your plugins.
- **Play without mods** - starts the game vanilla. It sets `DOORSTOP_DISABLE=TRUE`,
  so Doorstop skips BepInEx. The game files stay the same.
- **Install mod support** - downloads BepInEx 6 (IL2CPP, be.793), unpacks it in the
  game folder, copies `StageTourModKit.dll` into `BepInEx\plugins`, and makes the
  `Mods` folders. Use it on a fresh install or to repair a broken one.
- **Check for updates** - checks the website for a newer version, downloads the
  installer, checks its SHA-256 and installs it. The launcher closes and opens
  again when the update is done. Your mods, key bindings and custom tracks stay
  in place.
- **Open log** - opens `BepInEx\LogOutput.log`.
- **Refresh** - reads the status again.

The install button needs `StageTourModKit.dll` next to the launcher. Keep that file
in the game folder.

After a fresh install, the first game start can load no mods. Windows checks the new
files on first use. Start the game again and the mods load.

## Convert track

Use the **Convert track** tab to turn Clone Hero or YARG song folders and
Rock Band `.con` packages into STAGE TOUR custom tracks. One package holds up
to 29 tracks.

1. Close Stage Tour.
2. Pick the song folder or a Rock Band `.con` file with **Folder...** or
**CON file...** (you can also drag a folder or `.con` file onto the box). A
folder needs a chart (`notes.chart`, `notes.mid` or `song.mid`) and its audio.
A `.con` package (CON, LIVE or PIRS) is read directly: the converter takes its
`songs.dta` metadata, chart, album art (including Xbox/PS3 DXT textures) and
MOGG audio (encrypted MOGG types `0x0B` to `0x10` are decrypted), splits the
MOGG channels into stems, and converts every song in the package. Rock Band 4 MOGG audio (type `0x11`) is
not supported; use an unencrypted `.con` or a Clone Hero / YARG folder for
that song. YARG stem names work in a
folder: `song` (background), `guitar`, `rhythm`,
`bass`, `drums` or `drums_1..4`, `vocals` or `vocals_1..2`, `keys`, `crowd` and
`count-in`. Numbered stems replace the plain ones; `rhythm` fills a missing
bass, else a missing guitar, and mixes into the `song` stream when both
exist; `song`, `keys` and `crowd` mix into the backing `song` stream. One
full-mix audio file also works, and `preview.*` files are ignored. `song.ini` and album art
(`album.png`, `album.jpg` or `cover.png`) are optional; without album art the
converter makes a placeholder cover.
3. Keep the default package `Mods\songs_custom.pac` or pick another `.pac`
file. A new file copies the base package first (about 3 GB). The list in the
tab shows the custom tracks in that package and the free hidden tutorial
slots.
4. Click **Convert track**. Each conversion adds the track to the next free
slot. Converting the same Name and Artist again replaces that track. The tab
shows the converter log and the result.

**Remove selected** deletes the chosen track from the package (it asks first).
When the last track is removed, the package file is deleted and
`Mods\native_pac.txt` is cleared if it pointed there. **Import package** adds
the tracks from one or more other `.pac` files, such as older one-track
packages; tracks already in the package are skipped. Import copies a track's
audio as it is; convert the song folder again to replace that track with new
audio. **Refresh** reads the list again.

The tab runs the bundled converter `ModKit\tools\StageTourConverter.exe`. It is
a self-contained program and uses the bundled audio decoder in
`ModKit\tools\bin`, so no Python or ffmpeg install is needed. The Python
source scripts are in `ModKit\tools` for development. The converter writes the
package and sets `Mods\native_pac.txt`, so **Play with mods** loads the new
tracks in Quickplay.

## Convert instruments

Use the **Convert instruments** tab to turn Guitar Hero World Tour Definitive
Edition (GHWTDE) instrument mods into Stage Tour instrument packs. Only GHWTDE
mods work: a mod folder with `instrument.ini`, a `.skin.xen` model and a
`.tex.xen` texture file.

1. Close Stage Tour.
2. The tab looks for `Documents\Guitar Hero World Tour\DATA\MODS` and scans it
when you open the tab. Use **Browse...**, **Scan**, drag a folder onto the box
or press Enter to choose another folder.
3. The list shows each mod as **Ready**, **Installed**, **Duplicate** or
**Unsupported**, with the matched pack name. New mods go to
`Mods\Instruments` with a `GHWTDE_...` pack folder.
4. Click **Convert instruments**. Installed packs are skipped. Tick **Rebuild
installed packs** to overwrite `model.bin` and `textures` in matched packs;
their `manifest.json` and `src` folder stay.

The tab runs the bundled converter `ModKit\tools\StageTourConverter.exe`.

## Character packs

Character packs in `Mods\Characters` are loaded by the Mod Kit plugin and shown
in Collection > CHARACTERS. The launcher does not convert characters yet; use
`ModKit\tools\convert_character.py` to build packs from Guitar Hero World Tour
Definitive Edition character mods, or `ModKit\tools\import_character.py` to
import and auto-rig a skinned or static model (glTF/GLB/OBJ) (see
`ModKit\tools\README.md`).

## Mod folders

| Folder | Holds |
|---|---|
| `Mods\Songs` | song packs |
| `Mods\Characters` | character packs |
| `Mods\Instruments` | instrument packs |
| `Mods\Venues` | stage packs |
| `Mods\controls` | `bindings.json` and the game's input dump |
| `BepInEx\plugins` | plugin DLLs |

## Controls

Pick an instrument, pick an action, click **Change key**, then press a key.
**Save** writes `Mods\controls\bindings.json`. The Mod Kit plugin reads that file
and keeps the keys applied to every live player action set while the game runs,
including after the game reloads its own bindings.

Tab, Enter, Caps Lock, F1-F12, arrows, numpad and the letter and number keys work.

## Command line

```
StageTourModLauncher.exe --check     print the status and exit
StageTourModLauncher.exe --version   print the launcher version and exit
StageTourModLauncher.exe --check-update    check the website for a newer version
StageTourModLauncher.exe --download-update download the newer installer and check its SHA-256
StageTourModLauncher.exe --install   install or repair mod support
StageTourModLauncher.exe --play      start with mods
StageTourModLauncher.exe --vanilla   start without mods
StageTourModLauncher.exe --keys [Map]        list actions and keys
StageTourModLauncher.exe --setkey Map/Action <Keyboard>/key
StageTourModLauncher.exe --convert <song folder | .con file> [output.pac]
```

Set `STAGE_TOUR_UPDATE_URL` to another site base URL to test the updater against
a local or preview site.

## Build

```bash
cd Launcher
dotnet build -c Release
cp bin/Release/net8.0-windows/StageTourModLauncher.* ..
```

`dotnet build` makes a framework-dependent launcher that needs the .NET 8 Desktop
Runtime on this PC. `python Installer/build.py` publishes the self-contained
single-file launcher, packs the installer payload and builds
`Installer\dist\StageTourDefinitiveEdition-Setup.exe`, then writes
`Website\public\version.json` for the website. That launcher needs no .NET
install on the player's PC.

## Website

The Stage Tour Definitive Edition site is in `Website\`. Run
`node Website/dev-server.mjs` and open `http://127.0.0.1:8787` for a local preview
with a working `/download` link.
