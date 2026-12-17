using System;
using System.IO;
using System.Reflection;
using BepInEx;
using BepInEx.Logging;
using HarmonyLib;
using RebirthClient.Common.Song;

namespace StageTourModKit
{
    /// <summary>
    /// Loads a full custom songs package (Mods/songs_custom.pac) through the
    /// game's own package loader. The package holds a valid encrypted manifest,
    /// table and song data, so no decrypt hook or node patch is used.
    /// Create Mods/native_pac.txt to turn it on. The file may hold the package
    /// name; the default is songs_custom.pac.
    /// </summary>
    public static class NativePac
    {
        public const string FlagFile = "native_pac.txt";
        public const string DefaultName = "songs_custom.pac";
        public static bool Active;
        public static string PackagePath = "";

        private static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("nativepac");

        public static bool IsRequested()
        {
            return File.Exists(Path.Combine(Paths.GameRootPath, "Mods", FlagFile));
        }

        public static void Install(Harmony harmony)
        {
            try
            {
                var mods = Path.Combine(Paths.GameRootPath, "Mods");
                var name = DefaultName;
                try
                {
                    var text = File.ReadAllText(Path.Combine(mods, FlagFile)).Trim();
                    if (text.Length > 0) name = text;
                }
                catch { }

                var candidate = Path.IsPathRooted(name)
                    ? name
                    : Path.Combine(mods, name);
                if (!File.Exists(candidate))
                {
                    var streamed = Path.Combine(Paths.GameRootPath, "StageTour_Data", "StreamingAssets", name);
                    if (File.Exists(streamed)) candidate = streamed;
                }
                if (!File.Exists(candidate))
                {
                    Log.LogWarning("package not found: " + candidate + "; native package mode is off");
                    return;
                }

                PackagePath = candidate;
                Active = true;

                var begin = typeof(SongManager.LoadRoutine).GetMethod("Begin",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (begin == null)
                {
                    Log.LogWarning("SongManager.LoadRoutine.Begin not found");
                    Active = false;
                    return;
                }
                harmony.Patch(begin, prefix: new HarmonyMethod(
                    typeof(NativePac).GetMethod(nameof(BeginPrefix),
                        BindingFlags.Static | BindingFlags.NonPublic)));

                Log.LogInfo("native package mode on: " + PackagePath);
            }
            catch (Exception ex)
            {
                Active = false;
                Log.LogWarning("native package install failed: " + ex);
            }
        }

        private static void BeginPrefix(SongManager.LoadRoutine __instance)
        {
            if (!Active || __instance == null) return;
            try
            {
                var original = __instance._builtInPath;
                __instance._builtInPath = PackagePath;
                Log.LogInfo("package path: " + original + " -> " + PackagePath);
            }
            catch (Exception ex) { Log.LogWarning("package path set failed: " + ex.Message); }
        }
    }
}
