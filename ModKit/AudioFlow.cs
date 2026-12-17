using System;
using BepInEx.Logging;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using RebirthClient.Common.Audio;
using RebirthClient.Common.Helpers;
using UnityEngine;

namespace StageTourModKit
{
    /// <summary>
    /// Logs the gameplay audio state for the custom song, so a broken bank is
    /// easy to find. Do not Harmony-patch BankSongAudio.Load: its
    /// CancellationToken value type makes Harmony box a null value and crash in
    /// il2cpp_value_box, even with an empty prefix.
    /// </summary>
    public static class AudioFlow
    {
        internal static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("audioflow");

        private static bool _installed;

        public static void Install()
        {
            if (_installed) return;
            _installed = true;
            try
            {
                ClassInjector.RegisterTypeInIl2Cpp<AudioFlowBehaviour>();
                var host = new GameObject("StageTourAudioFlow");
                UnityEngine.Object.DontDestroyOnLoad(host);
                host.hideFlags = HideFlags.HideAndDontSave;
                host.AddComponent<AudioFlowBehaviour>();
                Log.LogInfo("audio flow installed");
            }
            catch (Exception ex) { Log.LogWarning("audio flow install failed: " + ex); }
        }

        internal static bool Seen;
        internal static bool Started;
        internal static bool HasChart;
        internal static bool AudioReady;
        internal static bool AudioPlaying;
        internal static long BankHandles;

        /// <summary>Short playback state for the auto check report.</summary>
        internal static string PlaybackState()
        {
            if (!Seen) return "idle";
            if (!Started) return "loaded";
            if (HasChart && BankHandles > 0 && AudioReady && AudioPlaying) return "playing";
            return "started";
        }

        /// <summary>Number of stem handles FMOD opened for the last load.</summary>
        internal static long Handles()
        {
            try
            {
                var all = BankSongAudio._soundHandles;
                if (all == null) return -1;
                long count = 0;
                foreach (var pair in all)
                {
                    if (pair.Value == null) continue;
                    count += pair.Value.Count;
                }
                return count;
            }
            catch { return -2; }
        }

    }

    /// <summary>Writes one line when the gameplay audio state changes.</summary>
    public class AudioFlowBehaviour : MonoBehaviour
    {
        public AudioFlowBehaviour(IntPtr ptr) : base(ptr) { }

        private float _next;
        private string _gameState = "";

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 2f;
            try
            {
                var gmAll = Resources.FindObjectsOfTypeAll(Il2CppType.Of<RebirthClient.Gameplay.GameplayManager>());
                if (gmAll == null) return;
                foreach (var obj in gmAll)
                {
                    var gm = obj?.TryCast<RebirthClient.Gameplay.GameplayManager>();
                    if (gm == null || gm.gameObject == null || !gm.gameObject.activeInHierarchy) continue;
                    var sp = gm._songPlayer;
                    var audio = sp == null ? null : sp._audio;
                    var chart = gm._chart;
                    AudioFlow.Seen = true;
                    AudioFlow.Started = gm._songStarted;
                    AudioFlow.HasChart = chart != null;
                    AudioFlow.BankHandles = AudioFlow.Handles();
                    AudioFlow.AudioReady = false;
                    AudioFlow.AudioPlaying = false;
                    var audioText = "null";
                    if (audio != null)
                    {
                        audioText = audio.Name + "/" + audio.LengthMS + "ms";
                        try
                        {
                            AudioFlow.AudioReady = audio.IsReady();
                            AudioFlow.AudioPlaying = audio.IsPlaying();
                            audioText += " ready=" + AudioFlow.AudioReady + " playing=" + AudioFlow.AudioPlaying +
                                         " pos=" + audio.GetPositionMS();
                        }
                        catch (Exception ex) { audioText += " stateErr=" + ex.GetType().Name; }
                    }
                    var state = "started=" + gm._songStarted + " time=" + gm.SongTime + " player=" + (sp != null) +
                                " audio=" + audioText + " handles=" + AudioFlow.BankHandles +
                                " chart=" + (chart != null);
                    if (state != _gameState)
                    {
                        _gameState = state;
                        AudioFlow.Log.LogInfo("gameplay watch: " + state);
                    }
                    break;
                }
            }
            catch (Exception ex) { AudioFlow.Log.LogWarning("gameplay watch failed: " + ex.Message); }
        }
    }
}
