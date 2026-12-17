# Stage Tour Mod Kit

Stage Tour runs on Unity 6000.3 IL2CPP, so mods are .NET plugins loaded by BepInEx 6.

## What is installed

- `winhttp.dll`, `doorstop_config.ini`, `.doorstop_version`, `dotnet\`, `BepInEx\` in the game folder.
- `BepInEx\plugins\StageTourModKit.dll` - the sample plugin (source: `ModKit\Plugin.cs`).
- `Mods\Songs`, `Mods\Characters`, `Mods\Instruments`, `Mods\Venues`, `Mods\controls`.

Start the game as usual (Steam or `StageTour.exe`). BepInEx writes `BepInEx\LogOutput.log`.

`StageTourModLauncher.exe` has a **Convert track** tab for Clone Hero / YARG
song folders and a **Convert instruments** tab for Guitar Hero World Tour
Definitive Edition (GHWTDE) instrument mods. Both run the bundled
`ModKit\tools\StageTourConverter.exe`, so no Python install is needed. The
converter sources are the scripts in `ModKit\tools`; see
`ModKit\tools\README.md` and `Launcher\README.md`.

## Build a mod

```bash
cd ModKit
dotnet build -c Release
cp bin/Release/net6.0/StageTourModKit.dll ../BepInEx/plugins/
```

The project uses `BepInEx.Unity.IL2CPP` 6.0.0-be.793 from the BepInEx NuGet feed.
Game and Unity classes are in `BepInEx\interop\*.dll`; add them as references.
On a game update, BepInEx rebuilds `BepInEx\interop` on the next start.

## Remove all mods

Delete `winhttp.dll`, `doorstop_config.ini`, `.doorstop_version`, `dotnet\`,
`BepInEx\`, `Mods\` and `ModKit\`. The game's own files are unchanged.

## Limits

Mods run offline only. Online sessions and leaderboards use RedOctane accounts; do not
use mods there.
