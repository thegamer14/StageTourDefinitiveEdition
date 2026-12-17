using System;
using System.Reflection;
using BepInEx.Logging;
using HarmonyLib;
using RebirthClient.Venues.Common;

namespace StageTourModKit
{
    /// <summary>
    /// Converted charts have no 'STlp' lip sync block, so the game loads empty
    /// lip sync data. LipSyncController.ChartUpdate then indexes Visemes[0]
    /// every frame and VenueController logs an ArgumentOutOfRangeException for
    /// each vocalist. Skip the update when there are no visemes to read.
    /// </summary>
    public static class LipSyncFix
    {
        private static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("lipsync");

        private static bool _installed;
        private static int _notes;

        public static void Install(Harmony harmony)
        {
            if (_installed) return;
            _installed = true;
            try
            {
                var method = typeof(LipSyncController).GetMethod("ChartUpdate",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (method == null)
                {
                    Log.LogWarning("LipSyncController.ChartUpdate not found");
                    return;
                }
                var prefix = typeof(LipSyncFix).GetMethod(nameof(ChartUpdatePrefix),
                    BindingFlags.Static | BindingFlags.NonPublic);
                harmony.Patch(method, prefix: new HarmonyMethod(prefix));
                Log.LogInfo("patched LipSyncController.ChartUpdate");
            }
            catch (Exception ex)
            {
                Log.LogWarning("lip sync patch failed: " + ex.Message);
            }
        }

        private static bool ChartUpdatePrefix(LipSyncController __instance)
        {
            try
            {
                if (__instance == null) return false;
                var data = __instance._data;
                if (data == null) return Skip("lip sync data is null");
                var visemes = data.Visemes;
                if (visemes != null && visemes.Count > 0) return true;
                return Skip("lip sync data has no visemes");
            }
            catch (Exception ex)
            {
                return Skip("lip sync check failed: " + ex.Message);
            }
        }

        private static bool Skip(string reason)
        {
            if (_notes < 2)
            {
                _notes++;
                Log.LogInfo(reason + "; LipSyncController update skipped");
            }
            return false;
        }
    }
}
