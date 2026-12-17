using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using UnityEngine;
using UnityEngine.InputSystem;

namespace StageTourModKit
{
    /// <summary>
    /// Stage Tour content-mod loader plus a controls config layer.
    /// </summary>
    [BepInPlugin(Guid, "Stage Tour Mod Kit", "0.3.1")]
    public class ModKitPlugin : BasePlugin
    {
        public const string Guid = "stagetour.modkit";

        private static readonly string[] ContentKinds = { "Songs", "Characters", "Instruments", "Venues" };

        private static void OnUnhandledException(object sender, UnhandledExceptionEventArgs e)
        {
            try { BepInEx.Logging.Logger.CreateLogSource("ModKit").LogError("UNHANDLED: " + e.ExceptionObject); } catch { }
        }

        private static void OnProcessExit(object sender, EventArgs e)
        {
            try { BepInEx.Logging.Logger.CreateLogSource("ModKit").LogWarning("PROCESS EXIT"); } catch { }
        }

        private delegate int VectoredHandler(IntPtr exceptionInfo);
        private static VectoredHandler _vehHandler;
        private static IntPtr _vehHandle;
        private static bool _vehLogged;

        [DllImport("kernel32.dll")]
        private static extern IntPtr AddVectoredExceptionHandler(uint first, VectoredHandler handler);

        [DllImport("kernel32.dll")]
        private static extern uint RemoveVectoredExceptionHandler(IntPtr handle);

        [DllImport("kernel32.dll")]
        private static extern ushort RtlCaptureStackBackTrace(uint skip, uint capture, IntPtr[] frames, out uint hash);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool ReadProcessMemory(IntPtr process, IntPtr baseAddress,
            byte[] buffer, IntPtr size, out IntPtr bytesRead);

        private static bool TryReadBytes(long address, byte[] buffer, int size)
        {
            try
            {
                return ReadProcessMemory(System.Diagnostics.Process.GetCurrentProcess().Handle,
                    new IntPtr(address), buffer, new IntPtr(size), out var read) && read.ToInt64() == size;
            }
            catch { return false; }
        }

        private static long ReadQword(long address)
        {
            var bytes = new byte[8];
            return TryReadBytes(address, bytes, 8) ? BitConverter.ToInt64(bytes, 0) : 0;
        }

        private static string ReadAnsi(long address, int max)
        {
            if (address == 0) return "";
            var bytes = new byte[max];
            var ok = ReadProcessMemory(System.Diagnostics.Process.GetCurrentProcess().Handle,
                new IntPtr(address), bytes, new IntPtr(max), out var read);
            if (!ok || read.ToInt64() <= 0) return "";
            var length = 0;
            while (length < read.ToInt64() && bytes[length] != 0) length++;
            return System.Text.Encoding.ASCII.GetString(bytes, 0, length);
        }

        private static string DescribeAddress(long address)
        {
            try
            {
                foreach (System.Diagnostics.ProcessModule module in System.Diagnostics.Process.GetCurrentProcess().Modules)
                {
                    var start = module.BaseAddress.ToInt64();
                    if (address >= start && address < start + module.ModuleMemorySize)
                        return module.ModuleName + "+0x" + (address - start).ToString("X");
                }
            }
            catch { }
            return "0x" + address.ToString("X");
        }

        private static int OnVectoredException(IntPtr info)
        {
            try
            {
                if (!_vehLogged && info != IntPtr.Zero)
                {
                    var record = Marshal.ReadIntPtr(info, 0);
                    var context = Marshal.ReadIntPtr(info, 8);
                    if (record != IntPtr.Zero && context != IntPtr.Zero)
                    {
                        var code = (uint)Marshal.ReadInt32(record, 0);
                        var address = Marshal.ReadIntPtr(record, 16);
                        var rip = Marshal.ReadInt64(context, 248);
                        var rsp = Marshal.ReadInt64(context, 152);
                        var rbp = Marshal.ReadInt64(context, 160);
                        var rax = Marshal.ReadInt64(context, 120);
                        var rcx = Marshal.ReadInt64(context, 128);
                        var rdx = Marshal.ReadInt64(context, 136);
                        var rbx = Marshal.ReadInt64(context, 144);
                        var rsi = Marshal.ReadInt64(context, 168);
                        var rdi = Marshal.ReadInt64(context, 176);
                        var r8 = Marshal.ReadInt64(context, 184);
                        // Log only the first fault. CLR fail-fast follows for
                        // corrupted-state exceptions, so this is the only look
                        // at the real fault address.
                        if (code == 0xC0000005 || code == 0xC0000409 || code == 0x80000003)
                        {
                            _vehLogged = true;
                            var lines = new List<string>
                            {
                                "code=0x" + code.ToString("X8"),
                                "address=0x" + address.ToInt64().ToString("X"),
                                "rip=0x" + rip.ToString("X"),
                                "rsp=0x" + rsp.ToString("X"),
                                "rbp=0x" + rbp.ToString("X"),
                                "rax=0x" + rax.ToString("X"),
                                "rcx=0x" + rcx.ToString("X"),
                                "rdx=0x" + rdx.ToString("X"),
                                "rbx=0x" + rbx.ToString("X"),
                                "rsi=0x" + rsi.ToString("X"),
                                "rdi=0x" + rdi.ToString("X"),
                                "r8=0x" + r8.ToString("X"),
                            };
                            lines.Add("fault=" + DescribeAddress(address.ToInt64()));
                            lines.Add("rip=" + DescribeAddress(rip));
                            var path = Path.Combine(Paths.GameRootPath, "Mods", "veh.txt");
                            // Write the registers first, so a later read cannot
                            // lose them.
                            File.WriteAllLines(path, lines);
                            try
                            {
                                // In il2cpp_value_box rbx is the Il2CppClass and
                                // rsi is the data pointer. Use ReadProcessMemory
                                // so a bad pointer cannot fault inside the handler.
                                var namePtr = ReadQword(rbx + 8);
                                var className = ReadAnsi(namePtr, 128);
                                var nsPtr = ReadQword(rbx + 16);
                                lines.Add("class=" + className);
                                lines.Add("namespace=" + ReadAnsi(nsPtr, 128));
                                lines.Add("classSize=0x" + ReadQword(rbx + 0x28).ToString("X"));
                                var caller = ReadQword(rsp + 0x30);
                                lines.Add("caller=" + DescribeAddress(caller));
                                for (var i = 0; i < 64; i++)
                                {
                                    var value = ReadQword(rsp + i * 8);
                                    var text = DescribeAddress(value);
                                    if (text.StartsWith("0x")) continue;
                                    lines.Add("stack+" + (i * 8).ToString("X2") + "=" + text);
                                }
                            }
                            catch (Exception ex) { lines.Add("extra read failed: " + ex.Message); }
                            File.WriteAllLines(path, lines);
                        }
                    }
                }
            }
            catch { }
            return 0; // EXCEPTION_CONTINUE_SEARCH
        }

        public override void Load()
        {
            try
            {
                _vehHandler = OnVectoredException;
                _vehHandle = AddVectoredExceptionHandler(1, _vehHandler);
            }
            catch { }
            try
            {
                AppDomain.CurrentDomain.UnhandledException += OnUnhandledException;
                AppDomain.CurrentDomain.ProcessExit += OnProcessExit;
            }
            catch { }
            var modsRoot = Path.Combine(Paths.GameRootPath, "Mods");

            if (File.Exists(Path.Combine(modsRoot, "instrument_probe.txt")))
            {
                try
                {
                    File.WriteAllText(Path.Combine(modsRoot, "instrument_probe.log"), "probe start\n");
                    ClassInjector.RegisterTypeInIl2Cpp<InstrumentProbe>();
                    var probeGo = new GameObject("StageTourInstrumentProbe");
                    UnityEngine.Object.DontDestroyOnLoad(probeGo);
                    probeGo.hideFlags = HideFlags.HideAndDontSave;
                    probeGo.AddComponent<InstrumentProbe>();
                    Log.LogInfo("instrument probe started");
                }
                catch (Exception ex) { Log.LogWarning("instrument probe failed: " + ex); }
            }

            foreach (var kind in ContentKinds)
            {
                var dir = Path.Combine(modsRoot, kind);
                Directory.CreateDirectory(dir);
                var found = ScanFolder(dir);
                Log.LogInfo($"{kind}: {found.Count} mod(s) found in {dir}");
                foreach (var mod in found)
                {
                    Log.LogInfo($"  - {mod.Name} {mod.Version}" + (mod.Description.Length > 0 ? $" :: {mod.Description}" : ""));
                }
            }

            Log.LogInfo("Mod Kit ready. Content folders were created under " + modsRoot);

            // Temporary isolation test: do not touch the game at all.
            if (File.Exists(Path.Combine(modsRoot, "only_scan.txt"))) return;

            // Install this first so a controls failure cannot skip it.
            try { LipSyncFix.Install(new HarmonyLib.Harmony("stagetour.lipsync")); }
            catch (Exception ex) { Log.LogWarning("lip sync patch failed: " + ex.Message); }

            try { InstrumentPort.Install(); }
            catch (Exception ex) { Log.LogWarning("instrument port failed: " + ex.Message); }

            try
            {
                if (!File.Exists(Path.Combine(modsRoot, "controls_off.txt")))
                {
                    ClassInjector.RegisterTypeInIl2Cpp<ControlsWatcher>();
                    var host = new GameObject("StageTourModKit");
                    UnityEngine.Object.DontDestroyOnLoad(host);
                    host.hideFlags = HideFlags.HideAndDontSave;
                    host.AddComponent<ControlsWatcher>();
                }

                // Song dump component is disabled for the stable test build.

                // The address probe is not needed for normal play.

                var nativePac = NativePac.IsRequested();
                if (nativePac)
                {
                    // A full custom package loads through the game's own loader.
                    // No decrypt hook, node patch or metadata rewrite is needed.
                    NativePac.Install(new HarmonyLib.Harmony("stagetour.nativepac"));
                    AudioFlow.Install();
                }
                else
                {
                    PlainPac.Prepare();

                    var songHarmony = new HarmonyLib.Harmony("stagetour.customsong");
                    CustomSongPatches.Install(songHarmony);
                    CoverFix.Install(songHarmony);
                    FlowFix.Install(songHarmony);
                    AudioFlow.Install();
                    CoverAudit.Install(songHarmony);
                }

                if (File.Exists(Path.Combine(modsRoot, "type_probe.txt")))
                {
                    ClassInjector.RegisterTypeInIl2Cpp<SongTypesProbe>();
                    var types = new GameObject("StageTourTypeProbe");
                    UnityEngine.Object.DontDestroyOnLoad(types);
                    types.hideFlags = HideFlags.HideAndDontSave;
                    types.AddComponent<SongTypesProbe>();
                    Log.LogInfo("song type probe started");
                }

                // The auto check is opt-in. It must not take over the menu on a
                // normal launch. Create autocheck_on.txt or menu_test.txt to run it.
                var autoOn = File.Exists(Path.Combine(modsRoot, "autocheck_on.txt")) ||
                             File.Exists(Path.Combine(modsRoot, "menu_test.txt"));
                if (autoOn && !File.Exists(Path.Combine(modsRoot, "auto_off.txt")))
                {
                    ClassInjector.RegisterTypeInIl2Cpp<AutoCheck>();
                    var probe = new GameObject("StageTourAutoCheck");
                    UnityEngine.Object.DontDestroyOnLoad(probe);
                    probe.hideFlags = HideFlags.HideAndDontSave;
                    probe.AddComponent<AutoCheck>();
                    Log.LogInfo("auto check started");
                }
            }
            catch (Exception ex)
            {
                Log.LogWarning("Controls watcher did not start: " + ex);
            }
        }

        private static List<ModManifest> ScanFolder(string dir)
        {
            var result = new List<ModManifest>();
            foreach (var manifestPath in Directory.EnumerateFiles(dir, "manifest.json", SearchOption.AllDirectories))
            {
                try
                {
                    var json = File.ReadAllText(manifestPath);
                    var mod = JsonSerializer.Deserialize<ModManifest>(json, new JsonSerializerOptions
                    {
                        PropertyNameCaseInsensitive = true
                    });
                    if (mod != null)
                    {
                        mod.Name ??= Path.GetFileName(Path.GetDirectoryName(manifestPath));
                        mod.Version ??= "?";
                        mod.Description ??= "";
                        result.Add(mod);
                    }
                }
                catch (Exception ex)
                {
                    BepInEx.Logging.Logger.CreateLogSource("ModKit").LogWarning($"Bad manifest {manifestPath}: {ex.Message}");
                }
            }
            return result;
        }
    }

    public class ModManifest
    {
        public string Name { get; set; }
        public string Version { get; set; }
        public string Description { get; set; }
    }

    /// <summary>
    /// Keeps Mods\controls\PlayerActions.json in sync with the live input asset,
    /// and applies Mods\controls\bindings.json as Input System binding overrides.
    /// </summary>
    public class ControlsWatcher : MonoBehaviour
    {
        private const float Interval = 0.4f;

        private float _next;
        private string _lastBadBindings;
        private readonly Dictionary<int, AssetState> _states = new Dictionary<int, AssetState>();
        private readonly Dictionary<string, HashSet<string>> _dumped = new Dictionary<string, HashSet<string>>();

        public ControlsWatcher(IntPtr ptr) : base(ptr) { }

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + Interval;

            try
            {
                var controlsDir = Path.Combine(Paths.GameRootPath, "Mods", "controls");
                Directory.CreateDirectory(controlsDir);
                var bindingsPath = Path.Combine(controlsDir, "bindings.json");
                string bindingsJson = File.Exists(bindingsPath) ? File.ReadAllText(bindingsPath) : null;

                // The game has several copies of PlayerActions: the default set,
                // one per local player, and temporary copies. They share the same
                // name, so keep state per asset instance and include the live ones
                // from InputManager directly.
                var assets = new List<InputActionAsset>();
                var seen = new HashSet<int>();
                CollectActiveAssets(assets, seen);
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<InputActionAsset>());
                if (all != null)
                {
                    foreach (var obj in all)
                    {
                        var asset = obj == null ? null : obj.TryCast<InputActionAsset>();
                        AddAsset(assets, seen, asset);
                    }
                }

                foreach (var asset in assets)
                {
                    var id = asset.GetInstanceID();
                    if (!_states.TryGetValue(id, out var state))
                    {
                        state = new AssetState();
                        _states[id] = state;

                        // Write the binding layout once per unique layout, so the
                        // launcher can list every action without us rewriting a
                        // 300 KB file every tick.
                        try
                        {
                            var json = asset.ToJson();
                            var count = CountBindings(json);
                            state.DumpCount = count;
                            if (count > 0)
                            {
                                var safeName = SafeName(asset.name);
                                if (!_dumped.TryGetValue(safeName, out var known))
                                {
                                    known = new HashSet<string>(StringComparer.Ordinal);
                                    _dumped[safeName] = known;
                                }
                                if (known.Add(json))
                                {
                                    File.WriteAllText(Path.Combine(controlsDir, safeName + ".json"), json);
                                    Log.LogInfo($"{safeName}: {count} bindings written");
                                }
                            }
                        }
                        catch (Exception ex)
                        {
                            Log.LogWarning("Binding dump failed: " + ex.Message);
                        }
                    }

                    if (state.DumpCount == 0) continue;
                    if (string.IsNullOrEmpty(bindingsJson)) continue;

                    List<OverrideEntry> wanted;
                    try
                    {
                        wanted = BuildOverrides(asset, bindingsJson);
                    }
                    catch (Exception ex)
                    {
                        if (_lastBadBindings != bindingsJson)
                        {
                            _lastBadBindings = bindingsJson;
                            Log.LogWarning("bindings.json is not valid: " + ex.Message);
                        }
                        continue;
                    }
                    _lastBadBindings = null;

                    var desired = new Dictionary<string, OverrideEntry>(StringComparer.Ordinal);
                    foreach (var entry in wanted)
                        desired[entry.Key] = entry;

                    var fileChanged = state.LastBindingsJson != bindingsJson;
                    var needsWork = fileChanged || state.Managed.Count != desired.Count || NeedsFix(asset, state, desired);
                    if (!needsWork) continue;

                    ApplyOverrides(asset, state, desired, log: fileChanged || !state.HasApplied);
                    state.LastBindingsJson = bindingsJson;
                    state.Managed = desired;
                    state.HasApplied = true;
                }
            }
            catch (Exception ex)
            {
                Log.LogWarning("Controls watcher failed: " + ex.Message);
            }
        }

        private static void CollectActiveAssets(List<InputActionAsset> list, HashSet<int> seen)
        {
            try
            {
                var input = RebirthClient.Common.GlobalVariables.Input;
                if (input == null) return;

                var defaults = input._defaultActions;
                if (defaults != null) AddAsset(list, seen, defaults._asset);

                var players = input._playerInputs;
                if (players == null) return;
                for (var i = 0; i < players.Length; i++)
                {
                    var pair = players[i];
                    for (var slot = 0; slot < 2; slot++)
                    {
                        var player = slot == 0 ? pair.Item1 : pair.Item2;
                        if (player == null) continue;
                        var actions = player._actions;
                        if (actions != null) AddAsset(list, seen, actions._asset);
                    }
                }
            }
            catch
            {
                // InputManager is not ready during the first frames.
            }
        }

        private static void AddAsset(List<InputActionAsset> list, HashSet<int> seen, InputActionAsset asset)
        {
            if (asset == null) return;
            var id = asset.GetInstanceID();
            if (seen.Add(id)) list.Add(asset);
        }

        private static bool NeedsFix(InputActionAsset asset, AssetState state, Dictionary<string, OverrideEntry> desired)
        {
            foreach (var entry in desired.Values)
            {
                var action = asset.FindAction(entry.Map + "/" + entry.Action);
                if (action == null) return true;
                var index = FindBindingIndex(action, entry);
                if (index < 0) return true;
                if (action.bindings[index].effectivePath != entry.OverridePath) return true;
            }

            foreach (var old in state.Managed.Values)
            {
                if (desired.TryGetValue(old.Key, out var now) && now.Index == old.Index) continue;
                var action = asset.FindAction(old.Map + "/" + old.Action);
                if (action == null) continue;
                var index = FindBindingIndex(action, old);
                if (index >= 0 && action.bindings[index].hasOverrides) return true;
            }
            return false;
        }

        private static int FindBindingIndex(InputAction action, OverrideEntry entry)
        {
            var bindings = action.bindings;
            if (!string.IsNullOrEmpty(entry.Id))
            {
                if (entry.Index >= 0 && entry.Index < bindings.Count && bindings[entry.Index].id.ToString() == entry.Id)
                    return entry.Index;
                for (var i = 0; i < bindings.Count; i++)
                {
                    if (bindings[i].id.ToString() == entry.Id) return i;
                }
            }
            return entry.Index >= 0 && entry.Index < bindings.Count ? entry.Index : -1;
        }

        /// <summary>
        /// Turns { "MapName": { "ActionName": "&lt;Keyboard&gt;/key" } } into the
        /// Input System overrides and applies them to the live asset.
        /// </summary>
        private static void ApplyOverrides(InputActionAsset asset, AssetState state, Dictionary<string, OverrideEntry> desired, bool log)
        {
            var applied = 0;
            var removed = 0;
            var failed = 0;

            foreach (var old in state.Managed.Values)
            {
                if (desired.TryGetValue(old.Key, out var now) && now.Index == old.Index) continue;

                var action = asset.FindAction(old.Map + "/" + old.Action);
                if (action == null) continue;
                var index = FindBindingIndex(action, old);
                if (index >= 0 && action.bindings[index].hasOverrides)
                {
                    action.RemoveBindingOverride(index);
                    removed++;
                    if (log) Log.LogInfo($"  {old.Map}/{old.Action}: override cleared");
                }
            }

            foreach (var entry in desired.Values)
            {
                var action = asset.FindAction(entry.Map + "/" + entry.Action);
                if (action == null)
                {
                    failed++;
                    continue;
                }

                var index = FindBindingIndex(action, entry);
                if (index < 0)
                {
                    failed++;
                    continue;
                }

                if (action.bindings[index].effectivePath != entry.OverridePath)
                {
                    action.ApplyBindingOverride(index, entry.OverridePath);
                    applied++;
                }
                if (log) Log.LogInfo($"  {entry.Map}/{entry.Action} binding {index}: {entry.Path} -> {entry.OverridePath}");
            }

            if (applied > 0 || removed > 0 || failed > 0)
            {
                Log.LogInfo($"bindings.json applied to {asset.name}#{asset.GetInstanceID()}: {applied} key(s) set" +
                            (removed > 0 ? $", {removed} reset" : "") +
                            (failed > 0 ? $", {failed} failed" : ""));
            }
        }

        private static List<OverrideEntry> BuildOverrides(InputActionAsset asset, string bindingsJson)
        {
            var result = new List<OverrideEntry>();
            using var wantedDoc = JsonDocument.Parse(bindingsJson);
            if (wantedDoc.RootElement.ValueKind != JsonValueKind.Object) return result;

            foreach (var mapProperty in wantedDoc.RootElement.EnumerateObject())
            {
                if (mapProperty.Value.ValueKind != JsonValueKind.Object) continue;
                foreach (var actionProperty in mapProperty.Value.EnumerateObject())
                {
                    if (actionProperty.Value.ValueKind != JsonValueKind.String) continue;
                    var newPath = actionProperty.Value.GetString();
                    if (string.IsNullOrEmpty(newPath)) continue;

                    var action = asset.FindAction(mapProperty.Name + "/" + actionProperty.Name);
                    if (action == null) continue;

                    // Override every keyboard binding for this action, including
                    // the alternate keys in the default scheme and the KeyJam
                    // scheme. Otherwise an old key stays live and can fire a
                    // second action (for example Enter on Menu/Green).
                    var bindings = action.bindings;
                    for (var i = 0; i < bindings.Count; i++)
                    {
                        var binding = bindings[i];
                        var oldPath = binding.path;
                        if (string.IsNullOrEmpty(oldPath) || !oldPath.StartsWith("<Keyboard>", StringComparison.Ordinal)) continue;
                        if (newPath == oldPath) continue; // base key: no override wanted

                        result.Add(new OverrideEntry
                        {
                            Map = mapProperty.Name,
                            Action = actionProperty.Name,
                            Index = i,
                            Id = binding.id.ToString(),
                            Path = oldPath,
                            OverridePath = newPath
                        });
                    }
                }
            }

            return result;
        }

        private sealed class AssetState
        {
            public string LastBindingsJson;
            public Dictionary<string, OverrideEntry> Managed = new Dictionary<string, OverrideEntry>(StringComparer.Ordinal);
            public int DumpCount;
            public bool HasApplied;
        }

        private class OverrideEntry
        {
            public string Map { get; set; }
            public string Action { get; set; }
            public int Index { get; set; }
            public string Id { get; set; }
            public string Path { get; set; }
            public string OverridePath { get; set; }
            public string Key => Map + "/" + Action + "#" + Id;
        }

        private static int CountBindings(string json)
        {
            const string marker = "\"path\":";
            var count = 0;
            var at = 0;
            while ((at = json.IndexOf(marker, at, StringComparison.Ordinal)) >= 0)
            {
                count++;
                at += marker.Length;
            }
            return count;
        }

        private static string SafeName(string name)
        {
            if (string.IsNullOrEmpty(name)) return "input_assets";
            return string.Join("_", name.Split(Path.GetInvalidFileNameChars()));
        }

        private static BepInEx.Logging.ManualLogSource _log;
        private static BepInEx.Logging.ManualLogSource Log =>
            _log ??= BepInEx.Logging.Logger.CreateLogSource("controls");
    }
}
