STAGE TOUR DEFINITIVE EDITION 2.1
=================================

The all-in-one mod pack for STAGE TOUR on Windows.

START HERE
1. Double-click StageTourModLauncher.exe in the game folder
   (or the "Stage Tour Definitive Edition" desktop shortcut).
2. Click PLAY WITH MODS.
3. Open Quickplay to play your songs.

The first start after install can load no mods. Windows checks new files on
first use. Close the game and start it again if that happens.

WHAT IS INSIDE
- BepInEx 6 mod loader and the Stage Tour Mod Kit plugin.
- Stage Tour Mod Launcher: Play with mods, Play without mods, Convert track,
  Convert instruments, Mod folders, Controls and Check for updates.
- Bundled track converter and audio decoder in ModKit\tools; no Python install needed. Source scripts are included too.
- Mod folders in Mods\ for songs, characters, instruments and venues.
- 551 ported instrument packs (416 guitars, 73 basses, 62 drum sets) in Mods\Instruments.

UPDATE
Click "Check for updates" in the launcher. It checks the website for a newer
version, downloads the installer, checks its SHA-256 and installs it. The
launcher closes and opens again when the update is done. Your mods, key
bindings and custom tracks stay in place.

PLAY WITHOUT MODS
Click "Play without mods" in the launcher. It starts the game vanilla and
skips BepInEx. The game files stay the same.

CHANGE KEYS
Open the Controls tab, pick an instrument and action, click Change key, press
a key, then Save. The Mod Kit plugin reads Mods\controls\bindings.json and
keeps the keys applied while the game runs, including after the game reloads
its bindings.

CUSTOM TRACKS
Open the Convert track tab and pick a Clone Hero or YARG song folder or a Rock
Band .con package (use the Folder... or CON file... button). A folder needs a
chart (notes.chart, notes.mid or song.mid) and its audio: YARG stems (song,
guitar, rhythm, bass, drums or drums_1-4, vocals or vocals_1-2, keys, crowd,
count-in) or one full-mix file. A .con package (CON, LIVE or PIRS) uses its
songs.dta metadata, chart, album art (including Xbox/PS3 DXT textures) and
MOGG audio; encrypted MOGG types 0x0B to 0x10 are decrypted, and every song
in the package is converted.
Rock Band 4 MOGG audio (type 0x11) is not supported. The converter writes
Mods\songs_custom.pac and sets Mods\native_pac.txt. Each conversion adds a track, up to 29 tracks in one
package; the same Name and Artist replaces that track. Remove selected deletes
a track, and Import package adds tracks from older package files. Import copies
a track's audio as it is; convert the song folder again to replace it.

The converter is a self-contained program (ModKit\tools\StageTourConverter.exe)
with its audio decoder in ModKit\tools\bin. It needs no Python, ffmpeg or other
separate install.

The vanilla StageTour_Data\StreamingAssets\songs.pac is never changed.

INSTRUMENT MODS
Open the Convert instruments tab to turn Guitar Hero World Tour Definitive
Edition instrument mods into Stage Tour packs in Mods\Instruments. Pick the
GHWTDE DATA\MODS folder. Only GHWTDE mod folders with instrument.ini, a
.skin.xen model and a .tex.xen texture file work.

CHARACTER MODS
Character packs for Mods\Characters can be built from Guitar Hero World Tour
Definitive Edition character mods with ModKit\tools\convert_character.py,
or from a skinned or static model (glTF/GLB/OBJ) with the auto-rig importer
ModKit\tools\import_character.py (needs Python 3 with Pillow). The Mod Kit
plugin adds each pack to Collection > Characters.

INSTRUMENTS
This update includes 551 ported instrument packs in Mods\Instruments.
Open Quickplay, pick a song and stage, then open Appearance and choose
Guitar, Bass or Drum Set. You can also pick them in Collection. The lists are
sorted A to Z and each pack has its own name. Drum sets sit under the drummer
with the snare at the sticks.

TROUBLESHOOTING
- Log: BepInEx\LogOutput.log (Open log button in the launcher).
- Close Stage Tour before installing, converting or changing files.
- Use mods offline only. Online sessions and leaderboards use RedOctane
  accounts.

UNINSTALL
Delete StageTourModLauncher.exe, ModKit, Mods, BepInEx, dotnet, winhttp.dll,
doorstop_config.ini and .doorstop_version from the game folder. The game's
own files are not changed.

Fan-made mod. Not affiliated with RedOctane Games.
