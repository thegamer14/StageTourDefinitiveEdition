using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.Json;
using BepInEx;
using HarmonyLib;
using BepInEx.Logging;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using RebirthClient.Common;
using RebirthClient.Common.Cosmetics;
using RebirthClient.Common.Cosmetics.Templates;
using RebirthClient.Common.Localization;
using RebirthClient.Common.Menu;
using RebirthClient.Common.Players;
using RebirthClient.Venues.Common;
using UnityEngine;
using BandMemberProfile = RebirthClient.Common.Campaign.BandMemberProfile;
using CollectionMenu = RebirthClient.Menu.CollectionMenu.CollectionMenu;
using CosmeticPageType = RebirthClient.Menu.CollectionMenu.CosmeticPageType;
using CosmeticsMenu = RebirthClient.Menu.CollectionMenu.CosmeticsMenu;
using CosmeticPanel = RebirthClient.Menu.BandSetupScreen.CosmeticPanel;
using CosmeticGroupEntry = RebirthClient.Menu.BandSetupScreen.CosmeticGroupEntry;
using CosmeticType = RebirthClient.Menu.BandSetupScreen.CosmeticType;

namespace StageTourModKit
{
    public enum InstrumentKind
    {
        Guitar,
        Bass,
        DrumSet
    }

    /// <summary>
    /// Loads the instrument packs under Mods/Instruments and adds them to the
    /// Stage Tour cosmetic list. Each pack has a manifest.json, a model.bin and
    /// PNG textures. When one of our cosmetics is shown, its custom model
    /// replaces the vanilla prefab visual.
    /// </summary>
    public static class InstrumentPort
    {
        internal static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("instruments");

        internal sealed class Pack
        {
            public InstrumentKind Kind;
            public string Folder;
            public string AssetName;
            public string Id;
            public string Name;
            public string GroupId;
            public string GroupAssetName;
            public string GroupDisplay;
            public string DisplayName;
            public string Description;
            public string Marker;
            public string MeshPrefix;
            public string CarrierId;
            public string CarrierName;
            public string LookPrefix;
            public string LogName;

            public bool Loaded;
            public bool Registered;
            public bool Disabled;
            public Cosmetic Cosmetic;
            public readonly List<Part> Parts = new List<Part>();

            public string PackPath => Path.Combine(RootPath, "Mods", "Instruments", Folder);
        }

        internal static readonly List<Pack> Packs = new List<Pack>();
        private static readonly Dictionary<string, Pack> PacksById =
            new Dictionary<string, Pack>(StringComparer.OrdinalIgnoreCase);
        private static readonly Dictionary<string, CosmeticVariantGroup> GroupsById =
            new Dictionary<string, CosmeticVariantGroup>(StringComparer.OrdinalIgnoreCase);

        private static readonly Dictionary<InstrumentKind, string[]> DefaultCarrier = new Dictionary<InstrumentKind, string[]>
        {
            { InstrumentKind.Guitar, new[] { "Guitar.GibsonLesPaul.CustomMossmist", "LPCustomMossmist" } },
            { InstrumentKind.Bass, new[] { "Bass.GibsonTobiasBass.BKIVBlackPearl", "TBKIVBlackPearl" } },
            { InstrumentKind.DrumSet, new[] { "DrumSet.Default", "Default" } },
        };

        // Snare drum center (x, top y, z) in model.bin space for each drum pack.
        // The drummer's resting stick targets sit on the snare, so the kit is
        // placed to put its snare under those targets instead of centering the
        // whole bounding box (which includes cymbal stands behind the kit).
        private static readonly Dictionary<string, Vector3> DrumSnareAnchors =
            new Dictionary<string, Vector3>(StringComparer.OrdinalIgnoreCase)
            {
                { "DrumSet.Mod.AmericanIdiotLudwig", new Vector3(-0.3011f, 0.0177f, -0.0645f) },
                { "DrumSet.Mod.GreenDayLeedy", new Vector3(-0.1474f, 0.0497f, 0.1979f) },
                { "DrumSet.RingoLudwig", new Vector3(-0.1361f, 0.0833f, -0.0299f) },
                { "DrumSet.TBRB.TheBeatles1968Drums", new Vector3(-0.1361f, 0.0833f, -0.0299f) },
                { "DrumSet.TBRB.TheBeatles1969Drums", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.TBRB.TheBeatlesBudokanDrums", new Vector3(-0.1361f, 0.0833f, -0.0299f) },
                { "DrumSet.TBRB.TheBeatlesLoveDrums", new Vector3(-0.1361f, 0.0833f, -0.0299f) },
                { "DrumSet.TBRB.TheBeatlesRooftopDrums", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.TBRB.TheBeatlesSheaDrums", new Vector3(-0.1361f, 0.0833f, -0.0299f) },
                { "DrumSet.WTDE_BH.Adam", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.WTDE_BH.Swift", new Vector3(-0.3160f, 0.0528f, -0.0032f) },
                { "DrumSet.WTDE_EXTRAS.NoDoubtDrums", new Vector3(-0.3404f, -0.1502f, -0.0500f) },
                { "DrumSet.WTDE_EXTRAS.NoDoubtDrumsNoMocap", new Vector3(-0.2721f, -0.1267f, -0.0440f) },
                { "DrumSet.WTDE_EXTRAS.THUGKissDrums", new Vector3(-0.2971f, 0.0470f, -0.0146f) },
                { "DrumSet.WTDE_GH3.ArtdecoDoubleKick", new Vector3(-0.1209f, 0.0050f, 0.2757f) },
                { "DrumSet.WTDE_GH3.BetaWikkerDoubleKick", new Vector3(-0.1202f, 0.0077f, 0.2610f) },
                { "DrumSet.WTDE_GH3.BudokanQuadKick", new Vector3(-0.1171f, 0.0015f, 0.0361f) },
                { "DrumSet.WTDE_GH3.DiveSingleKick", new Vector3(-0.1798f, 0.0484f, 0.0346f) },
                { "DrumSet.WTDE_GH3.HellQuadKick", new Vector3(-0.0478f, 0.0237f, 0.0281f) },
                { "DrumSet.WTDE_GH3.PartySingleKick", new Vector3(-0.2554f, 0.0668f, -0.0535f) },
                { "DrumSet.WTDE_GH3.PrisonDoubleKick", new Vector3(-0.1209f, 0.0050f, 0.2757f) },
                { "DrumSet.WTDE_GH3.VideoSingleKick", new Vector3(-0.2730f, 0.0752f, -0.0202f) },
                { "DrumSet.WTDE_GH3.WikkerDoubleKick", new Vector3(-0.1202f, 0.0077f, 0.1117f) },
                { "DrumSet.WTDE_GH5.Cash", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.WTDE_GH5.Nirvana", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.WTDE_GH5.Santana", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.WTDE_GH5.Shirley", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.WTDE_GH5.SingleKick", new Vector3(-0.3160f, 0.0528f, -0.0032f) },
                { "DrumSet.WTDE_GHA.HofSingleKick", new Vector3(-0.2179f, 0.0479f, -0.0602f) },
                { "DrumSet.WTDE_GHA.JpplaySingleKick", new Vector3(-0.2179f, 0.0479f, -0.1966f) },
                { "DrumSet.WTDE_GHA.MaxkcSingleKick", new Vector3(-0.2179f, 0.0476f, -0.0602f) },
                { "DrumSet.WTDE_GHA.NinelivesSingleKick", new Vector3(-0.1817f, 0.0480f, -0.1393f) },
                { "DrumSet.WTDE_GHA.NipmucSingleKick", new Vector3(-0.2265f, 0.0509f, -0.0955f) },
                { "DrumSet.WTDE_GHA.OrpheumSingleKick", new Vector3(-0.2179f, 0.0475f, -0.0602f) },
                { "DrumSet.WTDE_GHM.DoubleKick", new Vector3(-0.2164f, 0.0392f, -0.0190f) },
                { "DrumSet.WTDE_GHM.Lars", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsArgh", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsDonnington", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsKingnothing", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsSanitarium", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsScaryguy", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsSummer", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsYma", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.LarsZombielars", new Vector3(-0.0211f, -0.0123f, 0.1030f) },
                { "DrumSet.WTDE_GHM.QuadKick", new Vector3(-0.1390f, 0.0439f, -0.0120f) },
                { "DrumSet.WTDE_GHM.SingleKick", new Vector3(-0.2323f, 0.0427f, -0.0182f) },
                { "DrumSet.WTDE_GHVH.Alex1", new Vector3(-0.0125f, 0.0649f, 0.0786f) },
                { "DrumSet.WTDE_GHVH.Alex2", new Vector3(-0.0045f, 0.0656f, 0.0730f) },
                { "DrumSet.WTDE_GHVH.Alex3", new Vector3(-0.0123f, 0.0598f, 0.0626f) },
                { "DrumSet.WTDE_GHVH.Alex4", new Vector3(-0.0111f, 0.0613f, 0.0684f) },
                { "DrumSet.WTDE_GHVH.Alex5", new Vector3(-0.0033f, 0.0636f, 0.1389f) },
                { "DrumSet.WTDE_GHVH.DoubleKick", new Vector3(-0.2890f, 0.0263f, -0.0065f) },
                { "DrumSet.WTDE_GHVH.QuadKick", new Vector3(-0.0819f, 0.0279f, -0.0072f) },
                { "DrumSet.WTDE_GHVH.SingleKick", new Vector3(-0.2369f, 0.0285f, -0.0207f) },
                { "DrumSet.WTDE_GHWOR.DoubleKick", new Vector3(-0.1168f, 0.0318f, 0.0130f) },
                { "DrumSet.WTDE_GHWOR.NewDoubleKick", new Vector3(-0.1544f, 0.0426f, 0.0010f) },
                { "DrumSet.WTDE_GHWOR.NewTriple", new Vector3(-0.2342f, 0.0427f, 0.1115f) },
                { "DrumSet.WTDE_GHWOR.SingleKick", new Vector3(-0.3163f, 0.0544f, -0.0031f) },
                { "DrumSet.WTDE_GHWT.DoubleKick", new Vector3(-0.1169f, 0.0457f, 0.0131f) },
                { "DrumSet.WTDE_GHWT.DrumKit", new Vector3(-0.2460f, 0.1772f, -0.0428f) },
                { "DrumSet.WTDE_GHWT.QuadKick", new Vector3(-0.0820f, 0.0370f, -0.0067f) },
                { "DrumSet.WTDE_GHWT.SingleKick", new Vector3(-0.2057f, 0.0569f, 0.0234f) },
            };

        // Vanilla snare drum center and top height in kit group local space.
        private static readonly Vector3 DrumSnareTarget = new Vector3(-0.225f, 0.72f, 0.37f);
        private const float DrumSnareFallbackX = -0.15f;
        private const float DrumSnareFallbackTop = 0.52f;

        private static bool _installed;
        private static bool _savedProfileRead;
        private static Pack _savedGuitarPack;
        private static Pack _savedBassPack;
        private static Pack _savedDrumPack;
        internal static string RootPath = "";

        internal sealed class Part
        {
            public string Name;
            public Mesh Mesh;
            public Material Material;
        }

        private sealed class RawPart
        {
            public string Name;
            public int TexIndex;
            public Color Rgba;
            public bool Blend;
            public Vector3[] Verts;
            public Vector3[] Normals;
            public Vector2[] Uvs;
            public int[] Tris;
            public Vector3 Min;
            public Vector3 Max;
        }

        public static void Install()
        {
            if (_installed) return;
            _installed = true;
            try
            {
                RootPath = Paths.GameRootPath;
                // Do not Harmony-patch InstantiatePrefabCosmetic: its
                // CancellationToken parameter makes Harmony box a null value
                // and crash in il2cpp_value_box during gameplay load.
                ClassInjector.RegisterTypeInIl2Cpp<SynysterInstrumentHost>();
                var host = new GameObject("StageTourInstrumentPort");
                UnityEngine.Object.DontDestroyOnLoad(host);
                host.hideFlags = HideFlags.HideAndDontSave;
                host.AddComponent<SynysterInstrumentHost>();
                LoadPacks();
                PatchInstrumentMenus();
                Log.LogInfo("instrument port installed");
            }
            catch (Exception ex)
            {
                Log.LogWarning("instrument port install failed: " + ex);
            }
        }

        private static string Sanitize(string text)
        {
            if (string.IsNullOrEmpty(text)) return "X";
            var sb = new StringBuilder(text.Length);
            foreach (char ch in text)
                if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9')) sb.Append(ch);
            return sb.Length == 0 ? "X" : sb.ToString();
        }

        /// <summary>Reads every Mods/Instruments/&lt;folder&gt;/manifest.json.</summary>
        private static void LoadPacks()
        {
            Packs.Clear();
            PacksById.Clear();
            GroupsById.Clear();
            try
            {
                var root = Path.Combine(RootPath, "Mods", "Instruments");
                if (!Directory.Exists(root)) { Log.LogWarning("instruments folder not found: " + root); return; }
                var dirs = Directory.GetDirectories(root);
                Array.Sort(dirs, StringComparer.OrdinalIgnoreCase);
                var usedMarkers = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var dir in dirs)
                {
                    try
                    {
                        var manifestPath = Path.Combine(dir, "manifest.json");
                        if (!File.Exists(manifestPath)) continue;
                        using var doc = JsonDocument.Parse(File.ReadAllText(manifestPath));
                        var r = doc.RootElement;
                        if (r.ValueKind != JsonValueKind.Object) continue;
                        string Str(string key)
                        {
                            return r.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
                        }
                        string kindStr = Str("Kind");
                        if (!string.IsNullOrEmpty(kindStr) && !kindStr.Equals("Instrument", StringComparison.OrdinalIgnoreCase)) continue;
                        string id;
                        InstrumentKind kind;
                        string name;
                        if (!string.IsNullOrEmpty(Str("GuitarId"))) { kind = InstrumentKind.Guitar; id = Str("GuitarId"); name = Str("GuitarName"); }
                        else if (!string.IsNullOrEmpty(Str("BassId"))) { kind = InstrumentKind.Bass; id = Str("BassId"); name = Str("BassName"); }
                        else if (!string.IsNullOrEmpty(Str("DrumSetId"))) { kind = InstrumentKind.DrumSet; id = Str("DrumSetId"); name = Str("DrumSetName"); }
                        else continue;
                        if (string.IsNullOrEmpty(name))
                        {
                            int dot = id.IndexOf('.');
                            name = dot >= 0 && dot + 1 < id.Length ? id.Substring(dot + 1) : id;
                        }
                        var pack = new Pack
                        {
                            Kind = kind,
                            Folder = Path.GetFileName(dir),
                            Id = id,
                            Name = name,
                            AssetName = Str("AssetName") ?? Sanitize(name),
                            DisplayName = Str("DisplayName") ?? name,
                            Description = Str("Description") ?? "",
                        };
                        // One variant group per mod pack: the Quickplay Appearance
                        // menu lists variant groups, so shared groups (for example
                        // "Band Hero") hide instrument names. A private group makes
                        // each mod instrument its own sorted row with its own name.
                        pack.GroupId = pack.Id;
                        pack.GroupDisplay = pack.DisplayName;
                        pack.GroupAssetName = "Group" + Sanitize(pack.GroupId);
                        pack.CarrierId = Str("CarrierId");
                        pack.CarrierName = Str("CarrierName");
                        if (string.IsNullOrEmpty(pack.CarrierId) || string.IsNullOrEmpty(pack.CarrierName))
                        {
                            pack.CarrierId = DefaultCarrier[kind][0];
                            pack.CarrierName = DefaultCarrier[kind][1];
                        }
                        string marker = "Ours" + Sanitize(id) + "Model";
                        if (!usedMarkers.Add(marker))
                        {
                            int n = 2;
                            while (!usedMarkers.Add(marker + n)) n++;
                            marker += n;
                        }
                        pack.Marker = marker;
                        pack.MeshPrefix = Sanitize(id) + "_";
                        pack.LookPrefix = kind == InstrumentKind.Guitar ? "Guitar." : kind == InstrumentKind.Bass ? "Bass." : "DrumSet.";
                        pack.LogName = kind == InstrumentKind.Guitar ? "guitar" : kind == InstrumentKind.Bass ? "bass" : "drum set";
                        if (PacksById.ContainsKey(id))
                        {
                            Log.LogWarning("duplicate instrument id skipped: " + id + " (" + pack.Folder + ")");
                            continue;
                        }
                        PacksById[id] = pack;
                        Packs.Add(pack);
                    }
                    catch (Exception ex) { Log.LogWarning("pack manifest failed (" + Path.GetFileName(dir) + "): " + ex.Message); }
                }
            }
            catch (Exception ex) { Log.LogWarning("load packs failed: " + ex); }
            Packs.Sort((a, b) =>
            {
                int c = a.Kind.CompareTo(b.Kind);
                if (c != 0) return c;
                c = string.Compare(a.DisplayName, b.DisplayName, StringComparison.OrdinalIgnoreCase);
                if (c != 0) return c;
                return string.Compare(a.Id, b.Id, StringComparison.OrdinalIgnoreCase);
            });
            Log.LogInfo("instrument packs found: " + Packs.Count);
        }

        internal static Pack FindPack(string id)
        {
            if (string.IsNullOrEmpty(id)) return null;
            PacksById.TryGetValue(id, out var pack);
            return pack;
        }

        internal static Pack FindPack(string id, InstrumentKind kind)
        {
            var pack = FindPack(id);
            return pack != null && pack.Kind == kind ? pack : null;
        }

        /// <summary>True when the spawned prefab name is the pack's carrier prefab.</summary>
        internal static bool IsCarrierPrefab(string spawnedName, string carrierName)
        {
            if (string.IsNullOrEmpty(spawnedName) || string.IsNullOrEmpty(carrierName)) return false;
            return spawnedName.StartsWith(carrierName, StringComparison.OrdinalIgnoreCase);
        }

        /// <summary>The instrument kind of the vanilla carrier prefab that was spawned.</summary>
        internal static InstrumentKind? CarrierKindOf(string spawnedName)
        {
            if (string.IsNullOrEmpty(spawnedName)) return null;
            foreach (var pack in Packs)
            {
                if (pack.Kind == InstrumentKind.DrumSet) continue;
                if (IsCarrierPrefab(spawnedName, pack.CarrierName)) return pack.Kind;
            }
            foreach (var pack in Packs)
            {
                if (pack.Kind == InstrumentKind.DrumSet) continue;
                if (spawnedName.StartsWith(pack.AssetName, StringComparison.OrdinalIgnoreCase)) return pack.Kind;
            }
            return null;
        }

        /// <summary>The pack the main profile has selected for this kind, or null.</summary>
        internal static Pack MainPackFor(InstrumentKind kind)
        {
            try
            {
                var persona = GlobalVariables.Players?.MainProfile?.Persona;
                if (persona == null) return null;
                string id;
                switch (kind)
                {
                    case InstrumentKind.Guitar: id = persona.GuitarId; break;
                    case InstrumentKind.Bass: id = persona.BassId; break;
                    case InstrumentKind.DrumSet: id = persona.DrumSetId; break;
                    default: return null;
                }
                return FindPack(id, kind);
            }
            catch { return null; }
        }

        /// <summary>True when the main profile has this pack's cosmetic selected.</summary>
        internal static bool MainProfileUses(Pack pack)
        {
            if (pack == null) return false;
            var main = MainPackFor(pack.Kind);
            return main != null && ReferenceEquals(main, pack);
        }

        /// <summary>
        /// The look id that the owning spawner shows for this persona template,
        /// including temporary previews (Appearance panel hover) and Band Setup
        /// member looks. Returns null when no spawner look applies (stage).
        /// </summary>
        internal static string LookIdOf(Transform templateRoot)
        {
            try
            {
                if (templateRoot == null) return null;
                // Collection menu preview: the spawner has no cosmetic field, so
                // read the item id the collection menu is showing.
                var ccs = templateRoot.GetComponentInParent<CollectionsCosmeticSpawner>();
                if (ccs != null)
                {
                    var cmArr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CollectionMenu>());
                    if (cmArr != null) foreach (var rawCm in cmArr)
                    {
                        var cm = rawCm?.TryCast<CollectionMenu>();
                        if (cm == null || cm._cosmeticSpawner == null) continue;
                        try { if (cm._cosmeticSpawner.Pointer != ccs.Pointer) continue; } catch { continue; }
                        string cid = cm._lastVisibleCosmeticsItem;
                        if (string.IsNullOrEmpty(cid)) cid = cm._pendingVisualItem;
                        if (string.IsNullOrEmpty(cid))
                        {
                            var last = cm._lastCosmeticsItem;
                            if (last != null) cid = last.Id;
                        }
                        if (!string.IsNullOrEmpty(cid)) return cid;
                    }
                    return null;
                }
                var dsp = templateRoot.GetComponentInParent<DifficultySelectPersonaSpawner>();
                if (dsp != null)
                {
                    var spawned = dsp._spawnedPersonas;
                    var looks = dsp._personaLooks;
                    if (spawned != null && looks != null)
                    {
                        foreach (var sp in spawned)
                        {
                            var root = sp.Value;
                            if (root == null) continue;
                            if (root.Pointer != templateRoot.gameObject.Pointer && !templateRoot.IsChildOf(root.transform)) continue;
                            foreach (var look in looks)
                            {
                                if (look.Key == null || sp.Key == null || look.Key.Pointer != sp.Key.Pointer) continue;
                                var id = look.Value.Item2;
                                return string.IsNullOrEmpty(id) ? null : id;
                            }
                        }
                    }
                }
                var bsp = templateRoot.GetComponentInParent<BandMembersSpawner>();
                if (bsp != null)
                {
                    var spawned = bsp._spawnedPersonas;
                    var looks = bsp._memberLooks;
                    if (spawned != null && looks != null)
                    {
                        foreach (var sp in spawned)
                        {
                            var root = sp.Value;
                            if (root == null) continue;
                            if (root.Pointer != templateRoot.gameObject.Pointer && !templateRoot.IsChildOf(root.transform)) continue;
                            foreach (var look in looks)
                            {
                                if (look.Key != sp.Key) continue;
                                var id = look.Value.Item2;
                                return string.IsNullOrEmpty(id) ? null : id;
                            }
                        }
                    }
                }
            }
            catch { }
            return null;
        }

        internal static Transform FindDeep(Transform root, string name)
        {
            if (root == null) return null;
            if (root.name == name) return root;
            for (int i = 0; i < root.childCount; i++)
            {
                var found = FindDeep(root.GetChild(i), name);
                if (found != null) return found;
            }
            return null;
        }

        private static Transform FindDeepPrefix(Transform root, string prefix)
        {
            if (root == null) return null;
            if (root.name.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) return root;
            for (int i = 0; i < root.childCount; i++)
            {
                var found = FindDeepPrefix(root.GetChild(i), prefix);
                if (found != null) return found;
            }
            return null;
        }

        /// <summary>True when the transform is one of our model holders or inside one.</summary>
        private static bool IsOurHolder(Transform tr)
        {
            for (var cur = tr; cur != null; cur = cur.parent)
            {
                var n = cur.name;
                if (n.StartsWith("Ours", StringComparison.Ordinal) && n.EndsWith("Model", StringComparison.Ordinal)) return true;
            }
            return false;
        }

        /// <summary>Removes our model holders that belong to another pack.</summary>
        internal static void RemoveOtherMarkers(Transform root, Pack keep)
        {
            if (root == null) return;
            try
            {
                foreach (var tr in root.GetComponentsInChildren<Transform>(true))
                {
                    if (tr == null || tr == root) continue;
                    var n = tr.name;
                    if (!n.StartsWith("Ours", StringComparison.Ordinal) || !n.EndsWith("Model", StringComparison.Ordinal)) continue;
                    if (keep != null && n == keep.Marker) continue;
                    // Destroy is delayed to the end of the frame. Hide the old
                    // holder now, so it cannot be picked as the anchor below and
                    // cannot overlap the new model for one frame.
                    try { tr.gameObject.SetActive(false); } catch { }
                    UnityEngine.Object.Destroy(tr.gameObject);
                }
            }
            catch { }
        }

        /// <summary>Name of the instrument the owning persona template spawned.</summary>
        internal static string InstrumentNameOf(Transform t)
        {
            try
            {
                var template = t == null ? null : t.GetComponentInParent<GuitaristPersonaTemplate>();
                if (template != null) return template.SpawnedInstrumentName ?? "";
            }
            catch { }
            return "";
        }

        internal static bool IsGuitarTemplate(Transform t)
        {
            try
            {
                var parentPath = PathOf(t == null ? null : t.parent);
                return parentPath.IndexOf("GuitaristPerformerTemplate", StringComparison.OrdinalIgnoreCase) >= 0 ||
                       parentPath.IndexOf("GuitaristPersonaTemplate", StringComparison.OrdinalIgnoreCase) >= 0;
            }
            catch { return false; }
        }

        /// <summary>Instrument kind of a guitar/bass persona template (stage fallback).</summary>
        internal static InstrumentKind? KindOfTemplate(Transform t)
        {
            try
            {
                var kind = CarrierKindOf(InstrumentNameOf(t));
                if (kind.HasValue) return kind;
                var perf = t == null ? null : t.GetComponentInParent<GuitaristPerformerTemplate>();
                if (perf != null) return perf._isBassist ? InstrumentKind.Bass : InstrumentKind.Guitar;
            }
            catch { }
            return null;
        }

        /// <summary>Swaps the vanilla guitar or bass visual for the custom model.</summary>
        internal static void EnsureInstrumentVisuals(GameObject target, Pack pack, string why)
        {
            if (target == null || pack == null) return;
            Transform root = target.transform;
            for (var cur = target.transform; cur != null; cur = cur.parent)
            {
                if (cur.gameObject.GetComponent<GuitarAndBassCosmeticInfo>() != null) { root = cur; break; }
            }
            if (FindDeep(root, pack.Marker) != null) return;
            RemoveOtherMarkers(root, pack);
            if (!LoadAssets(pack)) return;
            if (pack.Parts.Count == 0) { Log.LogWarning("no custom " + pack.LogName + " parts for swap"); return; }
            int disabled = 0;
            Transform anchor = null;
            int bestVerts = -1;
            Mesh anchorMeshData = null;
            try
            {
                foreach (var mr in root.GetComponentsInChildren<MeshRenderer>(true))
                {
                    if (mr == null) continue;
                    // Old holders are destroyed at the end of the frame and are
                    // still in this list. Never use one of our parts as anchor.
                    if (IsOurHolder(mr.transform)) continue;
                    try
                    {
                        var mf = mr.GetComponent<MeshFilter>();
                        var mesh = mf == null ? null : mf.sharedMesh;
                        if (mesh != null && mr.name.IndexOf("shadow", StringComparison.OrdinalIgnoreCase) < 0)
                        {
                            int vc = mesh.vertexCount;
                            if (vc > bestVerts) { bestVerts = vc; anchor = mr.transform; anchorMeshData = mesh; }
                        }
                    }
                    catch { }
                    if (!mr.enabled) continue;
                    mr.enabled = false;
                    disabled++;
                }
            }
            catch (Exception ex) { Log.LogWarning("disable mesh renderers failed: " + ex.Message); }
            try
            {
                foreach (var smr in root.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                {
                    if (smr == null || !smr.enabled) continue;
                    smr.enabled = false;
                    disabled++;
                }
            }
            catch (Exception ex) { Log.LogWarning("disable skinned renderers failed: " + ex.Message); }
            var holder = new GameObject(pack.Marker);
            if (anchor != null && anchorMeshData != null)
            {
                // Follow the vanilla mesh transform, so the game's IK and
                // animation move the custom model with the instrument.
                holder.transform.SetParent(anchor, true);
                float parentScale = 1f;
                try { parentScale = anchor.lossyScale.x; } catch { }
                if (Math.Abs(parentScale) < 0.0001f) parentScale = 1f;
                // The vanilla prefab pivot is not the instrument center: the
                // mesh bounds are offset along the neck and 100x scaled. Fit the
                // custom model to the vanilla mesh bounds, so the hands and the
                // grip pose sit on the same places: same center, same axes,
                // same length.
                var mb = anchorMeshData.bounds;
                Bounds own = ModelBounds(pack);
                float vanillaLength = mb.size.x * parentScale;
                float worldScale = own.size.x > 0.05f && vanillaLength > 0.05f ? vanillaLength / own.size.x : 1f;
                holder.transform.rotation = anchor.rotation;
                holder.transform.localScale = Vector3.one * (worldScale / parentScale);
                holder.transform.position = anchor.TransformPoint(mb.center) -
                                           holder.transform.rotation * (own.center * worldScale);
            }
            else
            {
                holder.transform.SetParent(root, false);
                holder.transform.localPosition = Vector3.zero;
                holder.transform.localRotation = Quaternion.identity;
                holder.transform.localScale = Vector3.one;
            }
            holder.layer = root.gameObject.layer;
            AttachParts(holder.transform, pack);
            Log.LogInfo("SWAP [" + why + "] " + pack.LogName + " id=" + pack.Id + " root=" + PathOf(root) +
                        " anchor=" + (anchor == null ? "root" : PathOf(anchor)) +
                        " disabled=" + disabled + " parts=" + pack.Parts.Count);
        }

        internal static Transform FindDrumKitGroup(Transform templateRoot)
        {
            var group = FindDeep(templateRoot, "Drums_NewModel_MatchingAnimatedCymbals 1");
            if (group != null) return group;
            group = FindDeepPrefix(templateRoot, "Drums_NewModel");
            if (group != null) return group;
            var drums = FindDeep(templateRoot, "Drums");
            if (drums == null) return null;
            Transform best = null;
            int bestCount = 0;
            for (int i = 0; i < drums.childCount; i++)
            {
                var child = drums.GetChild(i);
                var renderers = child.GetComponentsInChildren<MeshRenderer>(true);
                int count = renderers == null ? 0 : renderers.Length;
                if (count > bestCount) { bestCount = count; best = child; }
            }
            return bestCount > 0 ? best : null;
        }

        /// <summary>Swaps the vanilla drum kit meshes for the custom model.</summary>
        internal static void EnsureDrumVisuals(Transform templateRoot, Pack pack, string why)
        {
            if (templateRoot == null || pack == null) return;
            if (FindDeep(templateRoot, pack.Marker) != null) return;
            RemoveOtherMarkers(templateRoot, pack);
            Transform kitGroup = FindDrumKitGroup(templateRoot);
            if (kitGroup == null) { Log.LogWarning("drum kit group not found under " + PathOf(templateRoot)); return; }
            if (!LoadAssets(pack)) return;
            if (pack.Parts.Count == 0) { Log.LogWarning("no custom " + pack.LogName + " parts for swap"); return; }
            int disabled = 0;
            try
            {
                foreach (var mr in kitGroup.GetComponentsInChildren<MeshRenderer>(true))
                {
                    if (mr == null) continue;
                    // Keep the drum stool: the custom kit has no seat.
                    if (mr.name.IndexOf("stool", StringComparison.OrdinalIgnoreCase) >= 0) continue;
                    if (!mr.enabled) continue;
                    mr.enabled = false;
                    disabled++;
                }
                foreach (var smr in kitGroup.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                {
                    if (smr == null || !smr.enabled) continue;
                    smr.enabled = false;
                    disabled++;
                }
                // Hide the baked vanilla kit shadow mesh too.
                foreach (var mr in templateRoot.GetComponentsInChildren<MeshRenderer>(true))
                {
                    if (mr == null || !mr.enabled) continue;
                    if (mr.name.IndexOf("drumshadow", StringComparison.OrdinalIgnoreCase) < 0) continue;
                    mr.enabled = false;
                    disabled++;
                }
            }
            catch (Exception ex) { Log.LogWarning("disable drum renderers failed: " + ex.Message); }
            var holder = new GameObject(pack.Marker);
            holder.transform.SetParent(kitGroup, false);
            holder.transform.localRotation = Quaternion.identity;
            Bounds own = ModelBounds(pack);
            // Put the snare under the drummer's resting stick targets. The
            // model bounds include cymbal stands behind the kit, so centering
            // the bounds pushes the snare too far forward.
            Vector3 snare;
            if (!DrumSnareAnchors.TryGetValue(pack.Id, out snare))
                snare = new Vector3(own.center.x + own.size.x * DrumSnareFallbackX,
                                    own.min.y + own.size.y * DrumSnareFallbackTop,
                                    own.center.z);
            float floor = own.min.y;
            float snareHeight = Mathf.Max(0.05f, snare.y - floor);
            float s = DrumSnareTarget.y / snareHeight;
            holder.transform.localScale = Vector3.one * s;
            holder.transform.localPosition = new Vector3(
                DrumSnareTarget.x - snare.x * s,
                -floor * s,
                DrumSnareTarget.z - snare.z * s);
            holder.layer = kitGroup.gameObject.layer;
            AttachParts(holder.transform, pack);
            Log.LogInfo("SWAP [" + why + "] " + pack.LogName + " id=" + pack.Id + " kitGroup=" + PathOf(kitGroup) + " disabled=" + disabled +
                        " parts=" + pack.Parts.Count + " holderLocalPos=" + holder.transform.localPosition +
                        " holderLocalScale=" + holder.transform.localScale);
        }

        /// <summary>Bounds of the custom model parts in the model.bin space.</summary>
        private static Bounds ModelBounds(Pack pack)
        {
            var bounds = new Bounds();
            bool first = true;
            foreach (var part in pack.Parts)
            {
                if (part.Mesh == null) continue;
                if (first) { bounds = part.Mesh.bounds; first = false; }
                else bounds.Encapsulate(part.Mesh.bounds);
            }
            return bounds;
        }

        private static void AttachParts(Transform parent, Pack pack)
        {
            foreach (var part in pack.Parts)
            {
                var child = new GameObject(part.Name);
                child.transform.SetParent(parent, false);
                child.layer = parent.gameObject.layer;
                var mf = child.AddComponent<MeshFilter>();
                mf.sharedMesh = part.Mesh;
                var mr = child.AddComponent<MeshRenderer>();
                mr.sharedMaterial = part.Material;
                mr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.On;
                mr.receiveShadows = true;
            }
        }

        /// <summary>Checks all active drummer personas and swaps the kit when ours is shown.</summary>
        internal static void WatchDrumKits()
        {
            var templates = Resources.FindObjectsOfTypeAll(Il2CppType.Of<DrummerPersonaTemplate>());
            if (templates == null) return;
            foreach (var raw in templates)
            {
                var template = raw?.TryCast<DrummerPersonaTemplate>();
                if (template == null || template.gameObject == null || !template.gameObject.activeInHierarchy) continue;
                var t = template.transform;
                string lookId = LookIdOf(t);
                Pack pack;
                if (!string.IsNullOrEmpty(lookId))
                {
                    // Explicit look: only one of our drum set packs may swap.
                    pack = FindPack(lookId, InstrumentKind.DrumSet);
                    if (pack == null) continue;
                }
                else
                {
                    // Stage performer: follow the main profile drum set choice.
                    pack = MainPackFor(InstrumentKind.DrumSet);
                    if (pack == null) continue;
                }
                if (FindDeep(t, pack.Marker) != null) continue;
                // The kit group is not spawned yet in some menus; try again later.
                if (FindDrumKitGroup(t) == null) continue;
                EnsureDrumVisuals(t, pack, "watch");
            }
        }

        internal static bool Register()
        {
            try
            {
                var manager = GlobalVariables.Cosmetics;
                var config = manager?.Config;
                if (config == null) return false;
                bool pending = false;
                foreach (var pack in Packs)
                {
                    if (pack.Registered || pack.Disabled) continue;
                    if (!RegisterPack(config, pack) && !pack.Registered && !pack.Disabled) pending = true;
                }
                return !pending;
            }
            catch (Exception ex)
            {
                Log.LogWarning("register failed: " + ex);
                return false;
            }
        }

        private static bool RegisterPack(CosmeticsConfig config, Pack pack)
        {
            try
            {
                var modelPath = Path.Combine(pack.PackPath, "model.bin");
                if (!File.Exists(modelPath))
                {
                    Log.LogWarning("instrument pack has no model.bin: " + pack.Folder);
                    pack.Disabled = true;
                    return false;
                }
                var carrier = FindCarrier(config, pack);
                if (carrier == null)
                {
                    Log.LogWarning("carrier " + pack.LogName + " not found: " + pack.CarrierId);
                    pack.Disabled = true;
                    return false;
                }

                var clone = UnityEngine.Object.Instantiate(carrier);
                Cosmetic c = null;
                switch (pack.Kind)
                {
                    case InstrumentKind.Guitar: c = clone == null ? null : clone.TryCast<GuitarCosmetic>(); break;
                    case InstrumentKind.Bass: c = clone == null ? null : clone.TryCast<BassCosmetic>(); break;
                    case InstrumentKind.DrumSet: c = clone == null ? null : clone.TryCast<DrumSetCosmetic>(); break;
                }
                if (c == null)
                {
                    Log.LogWarning("carrier clone failed: " + pack.LogName);
                    pack.Disabled = true;
                    return false;
                }

                CosmeticVariantGroup group = null;
                if (pack.GroupId != null)
                {
                    if (!GroupsById.TryGetValue(pack.GroupId, out group) || group == null)
                    {
                        group = ScriptableObject.CreateInstance(Il2CppType.Of<CosmeticVariantGroup>())
                            ?.TryCast<CosmeticVariantGroup>();
                        if (group == null)
                        {
                            Log.LogWarning("variant group create failed: " + pack.LogName);
                            pack.Disabled = true;
                            return false;
                        }
                        group.name = pack.GroupAssetName;
                        group._FullId_k__BackingField = pack.GroupId;
                        group._HasCommonDescription_k__BackingField = false;
                        GroupsById[pack.GroupId] = group;
                    }
                }

                c.name = pack.AssetName;
                c._Name_k__BackingField = pack.Name;
                c._VariantGroup_k__BackingField = group;
                c._Source_k__BackingField = CosmeticUnlockType.UnlockedByDefault;
                c._Rarity_k__BackingField = 0;
                pack.Cosmetic = c;

                string id = "?";
                try { id = c.Id; } catch (Exception ex) { Log.LogWarning("Id read failed: " + ex.Message); }
                TryAddLocalization(pack);
                string locName = "";
                try { locName = c.ToLocalizedName(); } catch { }

                try { config._cosmeticsById[id] = c; } catch (Exception ex) { Log.LogWarning("_cosmeticsById add failed: " + ex.Message); }
                switch (pack.Kind)
                {
                    case InstrumentKind.Guitar:
                    {
                        var guitar = c.TryCast<GuitarCosmetic>();
                        try { config._guitars.Add(guitar); } catch (Exception ex) { Log.LogWarning("_guitars add failed: " + ex.Message); }
                        try { config._guitarsById[id] = guitar; } catch (Exception ex) { Log.LogWarning("_guitarsById add failed: " + ex.Message); }
                        break;
                    }
                    case InstrumentKind.Bass:
                    {
                        var bass = c.TryCast<BassCosmetic>();
                        try { config._basses.Add(bass); } catch (Exception ex) { Log.LogWarning("_basses add failed: " + ex.Message); }
                        try { config._bassesById[id] = bass; } catch (Exception ex) { Log.LogWarning("_bassesById add failed: " + ex.Message); }
                        break;
                    }
                    case InstrumentKind.DrumSet:
                    {
                        var drum = c.TryCast<DrumSetCosmetic>();
                        try { config._drumSets.Add(drum); } catch (Exception ex) { Log.LogWarning("_drumSets add failed: " + ex.Message); }
                        try { config._drumSetsById[id] = drum; } catch (Exception ex) { Log.LogWarning("_drumSetsById add failed: " + ex.Message); }
                        break;
                    }
                }
                try
                {
                    var old = config._cosmetics;
                    int n = old == null ? 0 : old.Length;
                    var arr = new Il2CppReferenceArray<Cosmetic>(n + 1);
                    for (int i = 0; i < n; i++) arr[i] = old[i];
                    arr[n] = c;
                    config._cosmetics = arr;
                    if (!string.Equals(id, pack.Id, StringComparison.Ordinal))
                        Log.LogWarning("id mismatch: manifest=" + pack.Id + " game=" + id + " folder=" + pack.Folder);
                    Log.LogInfo("registered " + pack.LogName + ": id=" + id + " loc=" + locName + " cosmetics=" + arr.Length);
                }
                catch (Exception ex) { Log.LogWarning("_cosmetics array update failed: " + ex.Message); }

                pack.Registered = true;
                return true;
            }
            catch (Exception ex)
            {
                Log.LogWarning("register " + pack.LogName + " failed: " + ex);
                pack.Disabled = true;
                return false;
            }
        }

        private static void TryAddLocalization(Pack pack)
        {
            try
            {
                var dict = LocalizationManager._map?._map;
                if (dict == null) return;
                if (pack.GroupId != null && pack.GroupDisplay != null)
                    dict["Cosmetic." + pack.GroupId] = pack.GroupDisplay;
                dict["Cosmetic." + pack.Id] = pack.DisplayName;
                dict["Cosmetic." + pack.Id + ".Description"] = pack.Description;
            }
            catch (Exception ex) { Log.LogWarning("localization add failed (pack ID " + pack.Id + "): " + ex.Message); }
        }

        private static Cosmetic FindCarrier(CosmeticsConfig config, Pack pack)
        {
            try
            {
                switch (pack.Kind)
                {
                    case InstrumentKind.Guitar:
                    {
                        var def = config.GetGuitar(pack.CarrierId);
                        if (def != null) return def;
                        var list = config._guitars;
                        if (list != null) for (int i = 0; i < list.Count; i++) if (list[i] != null) return list[i];
                        break;
                    }
                    case InstrumentKind.Bass:
                    {
                        var def = config.GetBass(pack.CarrierId);
                        if (def != null) return def;
                        var list = config._basses;
                        if (list != null) for (int i = 0; i < list.Count; i++) if (list[i] != null) return list[i];
                        break;
                    }
                    case InstrumentKind.DrumSet:
                    {
                        var def = config.GetDrumSet(pack.CarrierId);
                        if (def != null) return def;
                        var list = config._drumSets;
                        if (list != null) for (int i = 0; i < list.Count; i++) if (list[i] != null) return list[i];
                        break;
                    }
                }
            }
            catch { }
            return null;
        }

        /// <summary>
        /// If the save file names our cosmetics, select them on the main
        /// profile (the game resets ids it did not know at load time).
        /// Returns false while the main persona is not ready yet, so the host
        /// can retry on the next tick.
        /// </summary>
        internal static bool CheckSavedProfile()
        {
            try
            {
                if (!_savedProfileRead)
                {
                    _savedProfileRead = true;
                    var path = Path.Combine(Application.persistentDataPath, "release", "save", "profiles.json");
                    if (!File.Exists(path)) { Log.LogInfo("profiles.json not found at " + path); return true; }
                    string savedGuitar = "", savedBass = "", savedDrum = "";
                    using (var doc = JsonDocument.Parse(File.ReadAllText(path)))
                    {
                        if (doc.RootElement.ValueKind != JsonValueKind.Array) return true;
                        foreach (var profile in doc.RootElement.EnumerateArray())
                        {
                            bool isMain = profile.TryGetProperty("IsMain", out var m) && m.ValueKind == JsonValueKind.True;
                            if (!isMain) continue;
                            if (profile.TryGetProperty("Persona", out var persona))
                            {
                                if (persona.TryGetProperty("GuitarId", out var gid) && gid.ValueKind == JsonValueKind.String)
                                    savedGuitar = gid.GetString() ?? "";
                                if (persona.TryGetProperty("BassId", out var bid) && bid.ValueKind == JsonValueKind.String)
                                    savedBass = bid.GetString() ?? "";
                                if (persona.TryGetProperty("DrumSetId", out var did) && did.ValueKind == JsonValueKind.String)
                                    savedDrum = did.GetString() ?? "";
                            }
                            break;
                        }
                    }
                    Log.LogInfo("saved main guitar id=" + savedGuitar + " bass id=" + savedBass + " drum set id=" + savedDrum);
                    _savedGuitarPack = FindPack(savedGuitar, InstrumentKind.Guitar);
                    _savedBassPack = FindPack(savedBass, InstrumentKind.Bass);
                    _savedDrumPack = FindPack(savedDrum, InstrumentKind.DrumSet);
                    if (_savedGuitarPack == null && _savedBassPack == null && _savedDrumPack == null) return true;
                }
                if (_savedGuitarPack == null && _savedBassPack == null && _savedDrumPack == null) return true;
                var main = GlobalVariables.Players?.MainProfile;
                var p = main?.Persona;
                if (p == null) return false;
                if (_savedGuitarPack != null && _savedGuitarPack.Cosmetic != null &&
                    (p.Guitar == null || p.Guitar.Pointer != _savedGuitarPack.Cosmetic.Pointer))
                {
                    p.SetCosmetic(_savedGuitarPack.Cosmetic);
                    Log.LogInfo("saved custom guitar selected on main profile: " + p.GuitarId);
                }
                if (_savedBassPack != null && _savedBassPack.Cosmetic != null &&
                    (p.Bass == null || p.Bass.Pointer != _savedBassPack.Cosmetic.Pointer))
                {
                    p.SetCosmetic(_savedBassPack.Cosmetic);
                    Log.LogInfo("saved custom bass selected on main profile: " + p.BassId);
                }
                if (_savedDrumPack != null && _savedDrumPack.Cosmetic != null &&
                    (p.DrumSet == null || p.DrumSet.Pointer != _savedDrumPack.Cosmetic.Pointer))
                {
                    p.SetCosmetic(_savedDrumPack.Cosmetic);
                    Log.LogInfo("saved custom drum set selected on main profile: " + p.DrumSetId);
                }
                return true;
            }
            catch (Exception ex) { Log.LogWarning("saved profile check failed: " + ex.Message); return true; }
        }

        private static bool LoadAssets(Pack pack)
        {
            if (pack.Loaded) return true;
            if (pack.Disabled) return false;
            try
            {
                var packPath = pack.PackPath;
                var modelPath = Path.Combine(packPath, "model.bin");
                if (!File.Exists(modelPath)) { Log.LogWarning("instrument pack not found: " + packPath); pack.Disabled = true; return false; }
                using var fs = File.OpenRead(modelPath);
                using var br = new BinaryReader(fs, Encoding.UTF8);
                var magic = br.ReadBytes(4);
                if (magic.Length != 4 || magic[0] != 'S' || magic[1] != 'G' || magic[2] != 'T' || magic[3] != 'R')
                {
                    Log.LogWarning("model.bin has a bad magic value: " + pack.Folder);
                    pack.Disabled = true;
                    return false;
                }
                uint version = br.ReadUInt32();
                int texCount = (int)br.ReadUInt32();
                var texNames = new string[texCount];
                for (int i = 0; i < texCount; i++)
                {
                    int len = (int)br.ReadUInt32();
                    texNames[i] = Encoding.UTF8.GetString(br.ReadBytes(len));
                }
                var textures = new Texture2D[texCount];
                for (int i = 0; i < texCount; i++)
                    textures[i] = LoadTexture(Path.Combine(packPath, "textures", texNames[i]), texNames[i], pack.MeshPrefix);

                Shader shader = Shader.Find("Universal Render Pipeline/Lit");
                if (shader == null) shader = Shader.Find("Universal Render Pipeline/Simple Lit");
                if (shader == null) shader = Shader.Find("Standard");
                if (shader == null) { Log.LogWarning("no shader for " + pack.Folder); pack.Disabled = true; return false; }

                int matCount = (int)br.ReadUInt32();
                var rawParts = new List<RawPart>(matCount);
                Vector3 allMin = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue);
                Vector3 allMax = new Vector3(float.MinValue, float.MinValue, float.MinValue);
                for (int m = 0; m < matCount; m++)
                {
                    int nameLen = (int)br.ReadUInt32();
                    var name = Encoding.ASCII.GetString(br.ReadBytes(nameLen));
                    int texIndex = (int)br.ReadUInt32();
                    var rgba = new Color(br.ReadSingle(), br.ReadSingle(), br.ReadSingle(), br.ReadSingle());
                    bool blend = br.ReadUInt32() != 0;
                    int vc = (int)br.ReadUInt32();
                    int ic = (int)br.ReadUInt32();

                    var rawPart = new RawPart
                    {
                        Name = name, TexIndex = texIndex, Rgba = rgba, Blend = blend,
                        Verts = new Vector3[vc], Normals = new Vector3[vc], Uvs = new Vector2[vc], Tris = new int[ic],
                        Min = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue),
                        Max = new Vector3(float.MinValue, float.MinValue, float.MinValue),
                    };
                    for (int i = 0; i < vc; i++)
                    {
                        float px = br.ReadSingle(), py = br.ReadSingle(), pz = br.ReadSingle();
                        float nx = br.ReadSingle(), ny = br.ReadSingle(), nz = br.ReadSingle();
                        float u = br.ReadSingle(), v = br.ReadSingle();
                        rawPart.Verts[i] = new Vector3(px, py, pz);
                        rawPart.Normals[i] = new Vector3(nx, ny, nz);
                        rawPart.Uvs[i] = new Vector2(u, v);
                        if (px < rawPart.Min.x) rawPart.Min.x = px; if (py < rawPart.Min.y) rawPart.Min.y = py; if (pz < rawPart.Min.z) rawPart.Min.z = pz;
                        if (px > rawPart.Max.x) rawPart.Max.x = px; if (py > rawPart.Max.y) rawPart.Max.y = py; if (pz > rawPart.Max.z) rawPart.Max.z = pz;
                    }
                    for (int i = 0; i < ic; i++) rawPart.Tris[i] = (int)br.ReadUInt32();
                    allMin = Vector3.Min(allMin, rawPart.Min);
                    allMax = Vector3.Max(allMax, rawPart.Max);
                    rawParts.Add(rawPart);
                }

                // A few source models (for example THUG Paul Iceman) lie flat:
                // the face normal is along Y and the body height along Z. Rotate
                // those to the normal XY face / +Z front layout.
                var allSize = allMax - allMin;
                if (pack.Kind != InstrumentKind.DrumSet && allSize.y < allSize.z * 0.6f && allSize.z > 0.1f)
                {
                    foreach (var rawPart in rawParts)
                    {
                        for (int i = 0; i < rawPart.Verts.Length; i++)
                        {
                            var p = rawPart.Verts[i];
                            rawPart.Verts[i] = new Vector3(p.x, -p.z, p.y);
                            var n = rawPart.Normals[i];
                            rawPart.Normals[i] = new Vector3(n.x, -n.z, n.y);
                        }
                        var oldMin = rawPart.Min;
                        var oldMax = rawPart.Max;
                        rawPart.Min = new Vector3(oldMin.x, -oldMax.z, oldMin.y);
                        rawPart.Max = new Vector3(oldMax.x, -oldMin.z, oldMax.y);
                    }
                    Log.LogInfo("rotated flat model to upright: " + pack.Folder);
                }

                foreach (var rawPart in rawParts)
                {
                    var name = rawPart.Name;
                    int texIndex = rawPart.TexIndex;
                    var rgba = rawPart.Rgba;
                    bool blend = rawPart.Blend;
                    int vc = rawPart.Verts.Length;
                    var verts = new Il2CppStructArray<Vector3>(vc);
                    var normals = new Il2CppStructArray<Vector3>(vc);
                    var uvs = new Il2CppStructArray<Vector2>(vc);
                    for (int i = 0; i < vc; i++)
                    {
                        verts[i] = rawPart.Verts[i];
                        normals[i] = rawPart.Normals[i];
                        uvs[i] = rawPart.Uvs[i];
                    }
                    var tris = new Il2CppStructArray<int>(rawPart.Tris.Length);
                    for (int i = 0; i < rawPart.Tris.Length; i++) tris[i] = rawPart.Tris[i];

                    var mesh = new Mesh();
                    mesh.name = pack.MeshPrefix + name;
                    // Keep the runtime mesh alive across the game's scene load
                    // (Resources.UnloadUnusedAssets would destroy it otherwise).
                    mesh.hideFlags = HideFlags.DontUnloadUnusedAsset;
                    mesh.SetVertices(verts);
                    mesh.SetNormals(normals);
                    mesh.SetUVs(0, uvs);
                    mesh.triangles = tris;
                    mesh.RecalculateBounds();
                    if (vc > 0)
                    {
                        // Set bounds from the vertices as a safety net so
                        // culling is correct even if RecalculateBounds is a
                        // no-op on a runtime mesh.
                        mesh.bounds = new Bounds((rawPart.Min + rawPart.Max) * 0.5f, rawPart.Max - rawPart.Min);
                    }

                    var mat = new Material(shader);
                    mat.name = pack.MeshPrefix + name;
                    mat.hideFlags = HideFlags.DontUnloadUnusedAsset;
                    if (texIndex >= 0 && texIndex < textures.Length && textures[texIndex] != null)
                        mat.SetTexture("_BaseMap", textures[texIndex]);
                    mat.SetColor("_BaseColor", rgba);
                    float metal = (name == "Bridge" || name == "BridgeMetal" || name == "Knobs") ? 0.4f
                                : (name == "Cymbals" ? 0.35f : 0.05f);
                    mat.SetFloat("_Metallic", metal);
                    mat.SetFloat("_Smoothness", 0.5f);
                    mat.SetFloat("_Cull", 0f);
                    if (blend)
                    {
                        mat.SetFloat("_Surface", 1f);
                        mat.SetFloat("_Blend", 0f);
                        mat.SetFloat("_SrcBlend", 5f);
                        mat.SetFloat("_DstBlend", 10f);
                        mat.SetFloat("_ZWrite", 0f);
                        mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                        mat.DisableKeyword("_ALPHATEST_ON");
                        mat.renderQueue = 3000;
                    }
                    else
                    {
                        mat.SetFloat("_Surface", 0f);
                        mat.SetFloat("_ZWrite", 1f);
                        mat.DisableKeyword("_SURFACE_TYPE_TRANSPARENT");
                        mat.DisableKeyword("_ALPHATEST_ON");
                        mat.renderQueue = 2000;
                    }
                    pack.Parts.Add(new Part { Name = name, Mesh = mesh, Material = mat });
                }
                pack.Loaded = pack.Parts.Count > 0;
                if (!pack.Loaded) { Log.LogWarning("no parts loaded for " + pack.Folder); pack.Disabled = true; }
                else Log.LogInfo("model loaded " + pack.Folder + ": " + pack.Parts.Count + " parts, " + texCount + " textures, version " + version);
                return pack.Loaded;
            }
            catch (Exception ex)
            {
                Log.LogWarning("load assets failed (" + pack.Folder + "): " + ex);
                pack.Parts.Clear();
                pack.Disabled = true;
                return false;
            }
        }

        private static Texture2D LoadTexture(string path, string name, string prefix)
        {
            try
            {
                var bytes = File.ReadAllBytes(path);
                var rgba = CustomSongData.DecodePng(bytes, out var width, out var height);
                var colors = new Il2CppStructArray<Color32>(width * height);
                for (int y = 0; y < height; y++)
                {
                    int source = y * width * 4;
                    int target = (height - 1 - y) * width;
                    for (int x = 0; x < width; x++)
                    {
                        int at = source + x * 4;
                        colors[target + x] = new Color32(rgba[at], rgba[at + 1], rgba[at + 2], rgba[at + 3]);
                    }
                }
                var tex = new Texture2D(width, height, TextureFormat.RGBA32, true);
                tex.name = prefix + name;
                tex.hideFlags = HideFlags.DontUnloadUnusedAsset;
                tex.wrapMode = TextureWrapMode.Repeat;
                tex.filterMode = FilterMode.Trilinear;
                tex.anisoLevel = 8;
                tex.SetPixels32(colors);
                tex.Apply(true, false);
                return tex;
            }
            catch (Exception ex)
            {
                Log.LogWarning("texture read failed " + name + ": " + ex.Message);
                return null;
            }
        }

        internal static string PathOf(Transform t)
        {
            if (t == null) return "null";
            try { return t.parent == null ? t.name : PathOf(t.parent) + "/" + t.name; }
            catch { return "?"; }
        }

        private static void PatchInstrumentMenus()
        {
            try
            {
                var harmony = new HarmonyLib.Harmony("stagetour.instruments.ui");
                var groupMethod = typeof(CosmeticPanel).GetMethod("ShowCosmeticGroup",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                var groupPrefix = typeof(InstrumentPort).GetMethod(nameof(ShowCosmeticGroupPrefix),
                    BindingFlags.Static | BindingFlags.NonPublic);
                if (groupMethod != null) harmony.Patch(groupMethod, prefix: new HarmonyMethod(groupPrefix));
                else Log.LogWarning("CosmeticPanel.ShowCosmeticGroup not found");
                var listMethod = typeof(CosmeticPanel).GetMethod("ShowCosmeticList",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                var listPrefix = typeof(InstrumentPort).GetMethod(nameof(ShowCosmeticListPrefix),
                    BindingFlags.Static | BindingFlags.NonPublic);
                if (listMethod != null) harmony.Patch(listMethod, prefix: new HarmonyMethod(listPrefix));
                else Log.LogWarning("CosmeticPanel.ShowCosmeticList not found");
                var initMethod = typeof(CosmeticsMenu).GetMethod("Initialize",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                var initPostfix = typeof(InstrumentPort).GetMethod(nameof(CosmeticsMenuInitializePostfix),
                    BindingFlags.Static | BindingFlags.NonPublic);
                if (initMethod != null) harmony.Patch(initMethod, postfix: new HarmonyMethod(initPostfix));
                else Log.LogWarning("CosmeticsMenu.Initialize not found");
                if (groupMethod != null && listMethod != null && initMethod != null) Log.LogInfo("patched instrument list menus");
            }
            catch (Exception ex) { Log.LogWarning("instrument menu patch failed: " + ex.Message); }
        }

        private static bool _collectionSortLogged;

        /// <summary>
        /// The collection page sorts instruments by rarity first, then by name,
        /// so names are not alphabetical across rarities. Sort every instrument
        /// page by display name only.
        /// </summary>
        private static void CosmeticsMenuInitializePostfix(CosmeticsMenu __instance, CosmeticPageType pageType, bool hasVariants)
        {
            try
            {
                if (__instance == null) return;
                if (pageType != CosmeticPageType.Guitars && pageType != CosmeticPageType.Basses && pageType != CosmeticPageType.Drums) return;
                var current = __instance._cosmetics;
                if (current == null) return;
                var items = new List<Cosmetic>();
                for (int i = 0; i < 5000; i++)
                {
                    Cosmetic c;
                    try { c = current[i]; } catch { break; }
                    if (c != null) items.Add(c);
                }
                if (items.Count < 2) return;
                var before = new List<Cosmetic>(items);
                SortCosmeticsByDisplayName(items);
                bool same = true;
                for (int i = 0; i < items.Count && same; i++)
                    if (before[i] == null || items[i] == null || before[i].Pointer != items[i].Pointer) same = false;
                if (same) return;
                var sorted = new Il2CppSystem.Collections.Generic.List<Cosmetic>();
                for (int i = 0; i < items.Count; i++) sorted.Add(items[i]);
                __instance._cosmetics = sorted.TryCast<Il2CppSystem.Collections.Generic.IReadOnlyList<Cosmetic>>();
                if (!_collectionSortLogged)
                {
                    _collectionSortLogged = true;
                    Log.LogInfo("collection menu: sorted instrument page " + pageType + " (" + items.Count + " items)");
                }
            }
            catch (Exception ex) { Log.LogWarning("collection sort failed: " + ex.Message); }
        }

        private static void SortCosmeticsByDisplayName(List<Cosmetic> list)
        {
            list.Sort((a, b) =>
            {
                if (ReferenceEquals(a, b)) return 0;
                if (a == null) return -1;
                if (b == null) return 1;
                string an = "", bn = "", ai = "", bi = "";
                try { an = a.ToLocalizedName() ?? ""; } catch { }
                try { bn = b.ToLocalizedName() ?? ""; } catch { }
                int c = string.Compare(an, bn, StringComparison.OrdinalIgnoreCase);
                if (c != 0) return c;
                try { ai = a.Id ?? ""; } catch { }
                try { bi = b.Id ?? ""; } catch { }
                return string.Compare(ai, bi, StringComparison.OrdinalIgnoreCase);
            });
        }

        /// <summary>
        /// Band Setup shows guitars and basses as variant-group rows named after
        /// their source game. Show every instrument as its own sorted row, like
        /// the drum set page already does.
        /// </summary>
        private static bool ShowCosmeticGroupPrefix(CosmeticPanel __instance,
            Il2CppSystem.Collections.Generic.IReadOnlyList<CosmeticGroupEntry> cosmeticGroupEntries,
            BandMemberProfile bandMemberProfile, CosmeticType cosmeticType)
        {
            try
            {
                if (cosmeticType != CosmeticType.Instrument || __instance == null || cosmeticGroupEntries == null) return true;
                var flat = new List<Cosmetic>();
                int gc = 0;
                while (gc < 5000)
                {
                    CosmeticGroupEntry entry;
                    try { entry = cosmeticGroupEntries[gc]; } catch { break; }
                    gc++;
                    var list = entry == null ? null : entry.Cosmetics;
                    if (list == null) continue;
                    int n = 0;
                    while (n < 5000)
                    {
                        Cosmetic c;
                        try { c = list[n]; } catch { break; }
                        n++;
                        if (c != null) flat.Add(c);
                    }
                }
                if (flat.Count == 0) return true;
                SortCosmeticsByDisplayName(flat);
                var ilist = new Il2CppSystem.Collections.Generic.List<Cosmetic>();
                for (int i = 0; i < flat.Count; i++) ilist.Add(flat[i]);
                if (!_bandGroupLogged) { _bandGroupLogged = true; Log.LogInfo("band setup: flattened instrument groups to " + flat.Count + " rows"); }
                __instance.ShowCosmeticList(ilist, bandMemberProfile, cosmeticType);
                return false;
            }
            catch (Exception ex)
            {
                Log.LogWarning("flat instrument groups failed: " + ex.Message);
                return true;
            }
        }

        /// <summary>Sorts flat instrument lists (for example the drum set page) by name.</summary>
        private static bool ShowCosmeticListPrefix(CosmeticPanel __instance,
            Il2CppSystem.Collections.Generic.List<Cosmetic> cosmetics,
            BandMemberProfile bandMemberProfile, CosmeticType cosmeticType)
        {
            try
            {
                if (cosmeticType != CosmeticType.Instrument || __instance == null || cosmetics == null) return true;
                int n = cosmetics.Count;
                if (n < 2) return true;
                var items = new List<Cosmetic>(n);
                for (int i = 0; i < n; i++) items.Add(cosmetics[i]);
                SortCosmeticsByDisplayName(items);
                bool same = true;
                for (int i = 0; i < n && same; i++)
                {
                    var a = cosmetics[i];
                    var b = items[i];
                    if (a == null || b == null) { if (!ReferenceEquals(a, b)) same = false; }
                    else if (a.Pointer != b.Pointer) same = false;
                }
                if (same) return true;
                // Write the sorted order into the caller's list. A ref
                // assignment to a class parameter is not guaranteed to write
                // back under Harmony on IL2CPP.
                for (int i = 0; i < n; i++) cosmetics[i] = items[i];
                if (!_bandListLogged) { _bandListLogged = true; Log.LogInfo("band setup: sorted instrument list " + n + " rows"); }
                return true;
            }
            catch (Exception ex)
            {
                Log.LogWarning("sort instrument list failed: " + ex.Message);
                return true;
            }
        }

        private static bool _flatPagesLogged;
        private static bool _bandGroupLogged;
        private static bool _bandListLogged;

        /// <summary>
        /// The collection menu groups guitars and basses by variant group, which
        /// shows the source game names instead of the instruments. Disable that
        /// for the instrument pages so every instrument is listed by its own name.
        /// </summary>
        internal static void EnsureFlatCollectionPages()
        {
            try
            {
                var dict = CollectionMenu.EnabledVariantsForCosmetics;
                if (dict == null) return;
                bool changed = false;
                foreach (var page in new[] { CosmeticPageType.Guitars, CosmeticPageType.Basses, CosmeticPageType.Drums })
                {
                    bool cur = true;
                    try { cur = dict.ContainsKey(page) && dict[page]; } catch { }
                    if (cur)
                    {
                        try { dict[page] = false; changed = true; } catch { }
                    }
                }
                if (changed && !_flatPagesLogged)
                {
                    _flatPagesLogged = true;
                    Log.LogInfo("collection menu: individual instrument lists enabled");
                }
            }
            catch (Exception ex)
            {
                if (!_flatPagesLogged)
                {
                    _flatPagesLogged = true;
                    Log.LogWarning("collection variants fix failed: " + ex.Message);
                }
            }
        }
    }

    /// <summary>Startup host: waits for the cosmetic config, adds the packs, and swaps visuals when shown.</summary>
    public class SynysterInstrumentHost : MonoBehaviour
    {
        public SynysterInstrumentHost(IntPtr ptr) : base(ptr) { }

        private float _next;
        private float _watchNext;
        private bool _savedProfileChecked;

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 0.5f;
            try
            {
                if (!InstrumentPort.Register()) return;
                InstrumentPort.EnsureFlatCollectionPages();
                if (!_savedProfileChecked)
                    _savedProfileChecked = InstrumentPort.CheckSavedProfile();
                if (Time.unscaledTime >= _watchNext)
                {
                    _watchNext = Time.unscaledTime + 1f;
                    WatchInstances();
                }
            }
            catch (Exception ex)
            {
                InstrumentPort.Log.LogWarning("host update error: " + ex.Message);
            }
        }

        private void WatchInstances()
        {
            var infos = Resources.FindObjectsOfTypeAll(Il2CppType.Of<GuitarAndBassCosmeticInfo>());
            if (infos != null)
            {
                foreach (var raw in infos)
                {
                    var info = raw?.TryCast<GuitarAndBassCosmeticInfo>();
                    if (info == null || info.gameObject == null || !info.gameObject.activeInHierarchy) continue;
                    var t = info.transform;
                    var template = t.GetComponentInParent<GuitaristPersonaTemplate>();
                    if (template == null) continue;
                    var root = template.transform;
                    string lookId = InstrumentPort.LookIdOf(root);
                    InstrumentPort.Pack pack;
                    if (!string.IsNullOrEmpty(lookId))
                    {
                        // Explicit look: one of our guitar/bass packs swaps, a vanilla look stays vanilla.
                        pack = InstrumentPort.FindPack(lookId);
                        if (pack == null || pack.Kind == InstrumentKind.DrumSet) continue;
                    }
                    else
                    {
                        // Stage performer: follow the main profile choice for the matching kind.
                        var kind = InstrumentPort.KindOfTemplate(t);
                        if (!kind.HasValue) continue;
                        pack = InstrumentPort.MainPackFor(kind.Value);
                        if (pack == null) continue;
                    }
                    if (InstrumentPort.FindDeep(root, pack.Marker) != null) continue;
                    InstrumentPort.EnsureInstrumentVisuals(info.gameObject, pack, "watch");
                }
            }
            InstrumentPort.WatchDrumKits();
        }
    }
}
