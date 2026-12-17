using System;
using System.Collections.Generic;
using System.Reflection;
using System.Text;
using BepInEx.Logging;
using HarmonyLib;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using Il2CppInterop.Runtime.InteropTypes;
using RebirthClient;
using RebirthClient.Common.Loading;
using RebirthClient.Common.Menu.Pages;
using RebirthClient.Common.Menu.PlayerPanels;
using RebirthClient.Common.Players;
using RebirthClient.Menu.StageSelectionScreen;
using UnityEngine;

namespace StageTourModKit
{
    /// <summary>
    /// Watches the custom-song start flow and gives AutoCheck one safe call to
    /// submit the current stage row. It never advances the menu by itself.
    /// </summary>
    public static class FlowFix
    {
        internal static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("flowfix");

        private static bool _installed;

        public static void Install(Harmony harmony)
        {
            if (_installed) return;
            _installed = true;
            try
            {
                Patch(harmony, typeof(StageSelection), "OnStageSelection", nameof(StageSelectedPostfix));
                Patch(harmony, typeof(BaseDifficultySelectPanelMenu), "SelectModifiers", nameof(SelectModifiersPostfix));
                Patch(harmony, typeof(ModifierPanelMenu), "InitializeWithSongSpeed", nameof(ModifierInitPostfix));
                Patch(harmony, typeof(ModifierPanelMenu), "InitializeWithoutSongSpeed", nameof(ModifierInitPostfix));
            }
            catch (Exception ex) { Log.LogWarning("flow patch failed: " + ex.Message); }

            try
            {
                ClassInjector.RegisterTypeInIl2Cpp<FlowFixBehaviour>();
                var host = new GameObject("StageTourFlowFix");
                UnityEngine.Object.DontDestroyOnLoad(host);
                host.hideFlags = HideFlags.HideAndDontSave;
                host.AddComponent<FlowFixBehaviour>();
            }
            catch (Exception ex) { Log.LogWarning("flow watcher start failed: " + ex.Message); }

            Log.LogInfo("flow fix installed");
        }

        private static void Patch(Harmony harmony, Type type, string methodName, string postfixName)
        {
            try
            {
                var method = type.GetMethod(methodName,
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (method == null)
                {
                    Log.LogWarning("flow: " + type.Name + "." + methodName + " not found");
                    return;
                }
                var postfix = typeof(FlowFix).GetMethod(postfixName,
                    BindingFlags.Static | BindingFlags.NonPublic);
                harmony.Patch(method, postfix: new HarmonyMethod(postfix));
                Log.LogInfo("flow: patched " + type.Name + "." + methodName);
            }
            catch (Exception ex)
            {
                Log.LogWarning("flow: patch " + type.Name + "." + methodName + " failed: " + ex.Message);
            }
        }

        private static void StageSelectedPostfix(StageSelection __instance, VenueIndex venue)
        {
            try { Log.LogInfo("flow: stage selected venue=" + venue); }
            catch (Exception ex) { Log.LogWarning("flow: stage log failed: " + ex.Message); }
        }

        private static void SelectModifiersPostfix(BaseDifficultySelectPanelMenu __instance)
        {
            try
            {
                Log.LogInfo("flow: SelectModifiers on " +
                            (__instance == null ? "null" : __instance.GetType().Name));
            }
            catch (Exception ex) { Log.LogWarning("flow: modifier open log failed: " + ex.Message); }
        }

        private static void ModifierInitPostfix(ModifierPanelMenu __instance)
        {
            try
            {
                Log.LogInfo("flow: MODIFIER PANEL OPEN " +
                            (__instance == null ? "null" : __instance.gameObject.name));
            }
            catch (Exception ex) { Log.LogWarning("flow: modifier panel log failed: " + ex.Message); }
        }

        /// <summary>
        /// Submits the current stage row once. The caller decides when to use it.
        /// </summary>
        public static bool AdvanceOnce(Player player)
        {
            try
            {
                var stage = FindActive<StageSelection>();
                if (stage == null)
                {
                    Log.LogInfo("flow advance: no active StageSelection");
                    return false;
                }
                var row = FindStageRow(stage);
                if (row == null)
                {
                    Log.LogInfo("flow advance: no active stage row");
                    return false;
                }

                Log.LogInfo("flow advance: submitting stage row venue=" + row._venue);
                try
                {
                    if (row.OnSubmit(player))
                    {
                        Log.LogInfo("flow advance: stage row OnSubmit accepted");
                        return true;
                    }
                }
                catch (Exception ex) { Log.LogWarning("flow advance: row submit failed: " + ex.Message); }

                try
                {
                    stage.OnStageSelection(row._venue);
                    Log.LogInfo("flow advance: called OnStageSelection");
                    return true;
                }
                catch (Exception ex) { Log.LogWarning("flow advance: OnStageSelection failed: " + ex.Message); }
            }
            catch (Exception ex) { Log.LogWarning("flow advance failed: " + ex.Message); }
            return false;
        }

        private static StageListRow FindStageRow(StageSelection stage)
        {
            try
            {
                var rows = Resources.FindObjectsOfTypeAll(Il2CppType.Of<StageListRow>());
                if (rows == null) return null;
                StageListRow first = null;
                foreach (var obj in rows)
                {
                    var row = obj?.TryCast<StageListRow>();
                    if (row == null || row.gameObject == null) continue;
                    if (!row.gameObject.activeInHierarchy || !row.isActiveAndEnabled) continue;
                    var owner = row._stageSelectionRef;
                    if (owner != null && stage != null &&
                        owner.GetInstanceID() != stage.GetInstanceID()) continue;
                    if (first == null) first = row;
                }
                return first;
            }
            catch { return null; }
        }

        private static T FindActive<T>() where T : Il2CppObjectBase
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<T>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var item = obj?.TryCast<T>();
                    if (item == null) continue;
                    var behaviour = item as Behaviour;
                    if (behaviour == null) continue;
                    if (behaviour.gameObject == null || !behaviour.gameObject.activeInHierarchy) continue;
                    if (!behaviour.isActiveAndEnabled) continue;
                    return item;
                }
            }
            catch { }
            return null;
        }

        internal static string Describe()
        {
            var text = new StringBuilder();
            try
            {
                var page = FindActivePage();
                Page current = null;
                PageConfig config = null;
                if (page != null)
                {
                    try { current = page.CurrentPage; } catch { }
                    try { config = page.CurrentPageConfig; } catch { }
                }
                text.Append("page=");
                text.Append(current == null ? "null" : current.GetType().Name);
                text.Append(" config=");
                text.Append(config == null ? "null" : config.GetType().Name);
            }
            catch { text.Append("page=?"); }

            try
            {
                var stages = Resources.FindObjectsOfTypeAll(Il2CppType.Of<StageSelection>());
                var stageCount = 0;
                if (stages != null)
                    foreach (var obj in stages)
                    {
                        var stage = obj?.TryCast<StageSelection>();
                        if (stage != null && stage.gameObject != null && stage.gameObject.activeInHierarchy) stageCount++;
                    }
                text.Append(" stages=" + stageCount);
            }
            catch { text.Append(" stages=?"); }

            try
            {
                var rows = Resources.FindObjectsOfTypeAll(Il2CppType.Of<StageListRow>());
                var rowCount = 0;
                if (rows != null)
                    foreach (var obj in rows)
                    {
                        var row = obj?.TryCast<StageListRow>();
                        if (row != null && row.gameObject != null && row.gameObject.activeInHierarchy) rowCount++;
                    }
                text.Append(" rows=" + rowCount);
            }
            catch { text.Append(" rows=?"); }

            try
            {
                var panels = Resources.FindObjectsOfTypeAll(Il2CppType.Of<PanelMenu>());
                var names = new List<string>();
                if (panels != null)
                    foreach (var obj in panels)
                    {
                        var panel = obj?.TryCast<PanelMenu>();
                        if (panel == null || panel.gameObject == null) continue;
                        if (!panel.gameObject.activeInHierarchy || !panel.isActiveAndEnabled) continue;
                        var name = panel.GetType().Name;
                        if (!names.Contains(name)) names.Add(name);
                    }
                names.Sort(StringComparer.Ordinal);
                text.Append(" panels=" + (names.Count == 0 ? "(none)" : string.Join(",", names)));
            }
            catch { text.Append(" panels=?"); }

            try
            {
                var difficulties = Resources.FindObjectsOfTypeAll(Il2CppType.Of<BaseDifficultySelectPanelMenu>());
                var names = new List<string>();
                if (difficulties != null)
                    foreach (var obj in difficulties)
                    {
                        var page = obj?.TryCast<BaseDifficultySelectPanelMenu>();
                        if (page == null || page.gameObject == null) continue;
                        if (!page.gameObject.activeInHierarchy || !page.isActiveAndEnabled) continue;
                        var name = page.GetType().Name;
                        if (!names.Contains(name)) names.Add(name);
                    }
                names.Sort(StringComparer.Ordinal);
                text.Append(" difficulty=" + (names.Count == 0 ? "(none)" : string.Join(",", names)));
            }
            catch { text.Append(" difficulty=?"); }

            try
            {
                var modifier = FindActive<ModifierPanelMenu>();
                text.Append(" modifier=" + (modifier == null ? "no" : modifier.gameObject.name));
            }
            catch { text.Append(" modifier=?"); }

            return text.ToString();
        }

        private static PageManager FindActivePage()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<PageManager>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var page = obj?.TryCast<PageManager>();
                    if (page == null) continue;
                    if (page.gameObject == null || !page.gameObject.activeInHierarchy) continue;
                    return page;
                }
            }
            catch { }
            return null;
        }
    }

    /// <summary>Logs a compact flow snapshot when the visible screen type changes.</summary>
    public class FlowFixBehaviour : MonoBehaviour
    {
        public FlowFixBehaviour(IntPtr ptr) : base(ptr) { }

        private float _next;
        private string _last = "";

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 0.5f;
            try
            {
                var text = FlowFix.Describe();
                if (text == _last) return;
                _last = text;
                FlowFix.Log.LogInfo("flow: " + text);
            }
            catch (Exception ex)
            {
                FlowFix.Log.LogWarning("flow watcher failed: " + ex.Message);
            }
        }
    }
}
