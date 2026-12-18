using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.Json;
using BepInEx;
using BepInEx.Logging;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using RebirthClient.Common;
using RebirthClient.Common.Cosmetics;
using RebirthClient.Common.Cosmetics.Templates;
using RebirthClient.Common.Localization;
using RebirthClient.Common.Players;
using UnityEngine;

namespace StageTourModKit
{
    public static class CharacterPort
    {
        internal static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("characters");

        internal sealed class Pack
        {
            public string Folder;
            public string PackPath;
            public string Id;
            public string Name;
            public string AssetName;
            public string DisplayName;
            public string Description;
            public string VariantGroup;
            public string CarrierId;
            public string CarrierName;
            public string MeshPrefix;

            public bool Loaded;
            public bool Registered;
            public bool Disabled;

            public CharacterCosmetic Cosmetic;
            public string[] BoneNames;
            public Texture2D[] Textures;
            public readonly List<RawPart> RawParts = new List<RawPart>();

            public Mesh BodyMesh;
            public Material[] BodyMaterials;
            public Mesh HeadMesh;
            public Material[] HeadMaterials;
            public bool BodyBuilt;
            public bool HeadBuilt;
            public bool HasBody;
            public bool HasHead;
        }

        internal sealed class RawPart
        {
            public string Name;
            public int Slot;
            public int TexIndex;
            public bool Blend;
            public Vector3[] Verts;
            public Vector3[] Normals;
            public Vector4[] Tangents;
            public Vector2[] Uvs;
            public int[] BoneIndices;
            public float[] Weights;
            public int[] Tris;
        }

        private sealed class RigState
        {
            public Pack Pack;
            public SkinnedMeshRenderer Body;
            public SkinnedMeshRenderer Head;
            public Mesh BodyMesh;
            public Material[] BodyMaterials;
            public bool BodyUpdate;
            public Bounds BodyBounds;
            public Mesh HeadMesh;
            public Material[] HeadMaterials;
            public bool HeadUpdate;
            public Bounds HeadBounds;
            public readonly List<GameObject> DisabledObjects = new List<GameObject>();
            public readonly List<SkinnedMeshRenderer> DisabledRenderers = new List<SkinnedMeshRenderer>();
            public readonly List<bool> DisabledRendererEnabled = new List<bool>();
            public readonly List<LODGroup> DisabledLodGroups = new List<LODGroup>();
        }

        internal static readonly List<Pack> Packs = new List<Pack>();
        private static readonly Dictionary<string, Pack> PacksById =
            new Dictionary<string, Pack>(StringComparer.OrdinalIgnoreCase);
        private static readonly Dictionary<string, CosmeticVariantGroup> GroupsById =
            new Dictionary<string, CosmeticVariantGroup>(StringComparer.OrdinalIgnoreCase);
        private static readonly Dictionary<int, RigState> RigStates = new Dictionary<int, RigState>();
        private static readonly HashSet<string> MissingBonesLogged = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        private static bool _installed;
        private static bool _animDatabaseMissingLogged;
        private static bool _savedProfileRead;
        private static Pack _savedCharacterPack;
        private static string _savedCharacterId = "";
        private static bool _savedCharacterTried;
        private static CharacterAnimationDatabase _animDb;
        internal static string RootPath = "";

        public static void Install()
        {
            if (_installed) return;
            _installed = true;
            try
            {
                RootPath = Paths.GameRootPath;
                ClassInjector.RegisterTypeInIl2Cpp<CharacterHost>();
                var host = new GameObject("StageTourCharacterPort");
                UnityEngine.Object.DontDestroyOnLoad(host);
                host.hideFlags = HideFlags.HideAndDontSave;
                host.AddComponent<CharacterHost>();
                LoadPacks();
                Log.LogInfo("character port installed");
            }
            catch (Exception ex)
            {
                Log.LogWarning("character port install failed: " + ex);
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

        private static void LoadPacks()
        {
            Packs.Clear();
            PacksById.Clear();
            GroupsById.Clear();
            try
            {
                var root = Path.Combine(RootPath, "Mods", "Characters");
                if (!Directory.Exists(root)) { Log.LogWarning("characters folder not found: " + root); return; }
                var dirs = Directory.GetDirectories(root);
                Array.Sort(dirs, StringComparer.OrdinalIgnoreCase);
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
                        string kind = Str("Kind");
                        if (!string.IsNullOrEmpty(kind) && !kind.Equals("Character", StringComparison.OrdinalIgnoreCase)) continue;
                        string id = Str("CharacterId");
                        string name = Str("CharacterName");
                        if (string.IsNullOrEmpty(id) || string.IsNullOrEmpty(name)) continue;
                        var pack = new Pack
                        {
                            Folder = Path.GetFileName(dir),
                            PackPath = dir,
                            Id = id,
                            Name = name,
                            AssetName = Str("AssetName") ?? Sanitize(name),
                            DisplayName = Str("DisplayName") ?? name,
                            Description = Str("Description") ?? "",
                            VariantGroup = Str("VariantGroup") ?? Sanitize(name),
                            CarrierId = Str("CarrierId") ?? "Character.EldricVeyne.Default",
                            CarrierName = Str("CarrierName") ?? "EldricVeyne",
                        };
                        pack.MeshPrefix = "Char" + Sanitize(id) + "_";
                        if (PacksById.ContainsKey(id))
                        {
                            Log.LogWarning("duplicate character id skipped: " + id + " (" + pack.Folder + ")");
                            continue;
                        }
                        PacksById[id] = pack;
                        Packs.Add(pack);
                    }
                    catch (Exception ex) { Log.LogWarning("character manifest failed (" + Path.GetFileName(dir) + "): " + ex.Message); }
                }
            }
            catch (Exception ex) { Log.LogWarning("load character packs failed: " + ex); }
            Packs.Sort((a, b) => string.Compare(a.DisplayName, b.DisplayName, StringComparison.OrdinalIgnoreCase));
            Log.LogInfo("character packs found: " + Packs.Count);
        }

        internal static Pack FindPack(string id)
        {
            if (string.IsNullOrEmpty(id)) return null;
            PacksById.TryGetValue(id, out var pack);
            return pack;
        }

        internal static Pack MainPack()
        {
            try
            {
                var persona = GlobalVariables.Players?.MainProfile?.Persona;
                if (persona == null) return null;
                return FindPack(persona.CharacterId);
            }
            catch { return null; }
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
                Log.LogWarning("character register failed: " + ex);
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
                    Log.LogWarning("character pack has no model.bin: " + pack.Folder);
                    pack.Disabled = true;
                    return false;
                }
                CharacterCosmetic carrier = null;
                try { carrier = config.GetCharacter(pack.CarrierId); } catch { }
                if (carrier == null)
                {
                    var list = config._characters;
                    if (list != null)
                    {
                        for (int i = 0; i < list.Count; i++)
                        {
                            var candidate = list[i];
                            if (candidate == null) continue;
                            try { if (string.Equals(candidate.Id, pack.CarrierId, StringComparison.OrdinalIgnoreCase)) { carrier = candidate; break; } } catch { }
                        }
                    }
                }
                if (carrier == null)
                {
                    Log.LogWarning("character carrier not found: " + pack.CarrierId);
                    pack.Disabled = true;
                    return false;
                }

                var clone = UnityEngine.Object.Instantiate(carrier);
                var c = clone == null ? null : clone.TryCast<CharacterCosmetic>();
                if (c == null)
                {
                    Log.LogWarning("character carrier clone failed: " + pack.Folder);
                    pack.Disabled = true;
                    return false;
                }

                CosmeticVariantGroup group = null;
                if (!string.IsNullOrEmpty(pack.VariantGroup))
                {
                    if (!GroupsById.TryGetValue(pack.VariantGroup, out group) || group == null)
                    {
                        group = ScriptableObject.CreateInstance(Il2CppType.Of<CosmeticVariantGroup>())
                            ?.TryCast<CosmeticVariantGroup>();
                        if (group == null)
                        {
                            Log.LogWarning("character variant group create failed: " + pack.Folder);
                            pack.Disabled = true;
                            return false;
                        }
                        group.name = "Group" + Sanitize(pack.VariantGroup);
                        group._FullId_k__BackingField = "Character." + pack.VariantGroup;
                        group._HasCommonDescription_k__BackingField = false;
                        GroupsById[pack.VariantGroup] = group;
                    }
                }

                pack.Cosmetic = c;
                c.name = pack.AssetName;
                c._Name_k__BackingField = pack.Name;
                c._VariantGroup_k__BackingField = group;
                c._Source_k__BackingField = CosmeticUnlockType.UnlockedByDefault;
                c._Rarity_k__BackingField = 0;

                string id = "?";
                try { id = c.Id; } catch (Exception ex) { Log.LogWarning("character Id read failed: " + ex.Message); }
                TryAddLocalization(pack);
                string locName = "";
                try { locName = c.ToLocalizedName(); } catch { }

                try { config._charactersById[id] = c; } catch (Exception ex) { Log.LogWarning("_charactersById add failed: " + ex.Message); }
                try { config._cosmeticsById[id] = c; } catch (Exception ex) { Log.LogWarning("_cosmeticsById add failed: " + ex.Message); }
                try { config._characters.Add(c); } catch (Exception ex) { Log.LogWarning("_characters add failed: " + ex.Message); }
                try
                {
                    var old = config._cosmetics;
                    int n = old == null ? 0 : old.Length;
                    var arr = new Il2CppReferenceArray<Cosmetic>(n + 1);
                    for (int i = 0; i < n; i++) arr[i] = old[i];
                    arr[n] = c;
                    config._cosmetics = arr;
                    if (!string.Equals(id, pack.Id, StringComparison.Ordinal))
                        Log.LogWarning("character id mismatch: manifest=" + pack.Id + " game=" + id + " folder=" + pack.Folder);
                    Log.LogInfo("registered character: id=" + id + " loc=" + locName + " characters=" + config._characters.Count + " cosmetics=" + arr.Length);
                }
                catch (Exception ex) { Log.LogWarning("_cosmetics array update failed: " + ex.Message); }

                pack.Registered = true;
                EnsureAnimationEntries(pack);
                return true;
            }
            catch (Exception ex)
            {
                Log.LogWarning("register character failed (" + pack.Folder + "): " + ex);
                pack.Disabled = true;
                return false;
            }
        }

        private static CharacterAnimationDatabase FindAnimationDatabase()
        {
            if (_animDb != null) return _animDb;
            try
            {
                var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CharacterAnimationDatabase>());
                if (arr != null)
                {
                    foreach (var raw in arr)
                    {
                        var db = raw?.TryCast<CharacterAnimationDatabase>();
                        if (db != null) { _animDb = db; return db; }
                    }
                }
                var templates = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CharacterSelectionPersonaTemplate>());
                if (templates != null)
                {
                    foreach (var raw in templates)
                    {
                        var t = raw?.TryCast<CharacterSelectionPersonaTemplate>();
                        if (t != null && t._animationDatabase != null)
                        {
                            _animDb = t._animationDatabase;
                            return _animDb;
                        }
                    }
                }
            }
            catch (Exception ex) { Log.LogWarning("animation database lookup failed: " + ex.Message); }
            return null;
        }

        private static bool EnsureAnimationEntries(Pack pack)
        {
            try
            {
                var db = FindAnimationDatabase();
                if (db == null)
                {
                    if (!_animDatabaseMissingLogged)
                    {
                        _animDatabaseMissingLogged = true;
                        Log.LogInfo("character animation database not loaded yet");
                    }
                    return false;
                }
                if (db._lookup == null)
                {
                    Log.LogInfo("character animation database found with null lookup, initializing");
                    try { db.Initialize(); } catch (Exception ex) { Log.LogWarning("animation db initialize failed: " + ex.Message); }
                    if (db._lookup == null)
                    {
                        Log.LogWarning("character animation database lookup still null (entries=" +
                                       (db._characterEntries == null ? -1 : db._characterEntries.Count) + ")");
                        return false;
                    }
                }
                if (db._lookup.ContainsKey(pack.Id)) return true;
                CharacterAnimationDatabase.CharacterAnimationEntry carrierEntry = null;
                foreach (var kv in db._lookup)
                {
                    var key = kv.Key;
                    if (string.IsNullOrEmpty(key)) continue;
                    bool exact = key.Equals(pack.CarrierName, StringComparison.OrdinalIgnoreCase) ||
                                 key.Equals(pack.CarrierName + "Default", StringComparison.OrdinalIgnoreCase) ||
                                 key.Equals(pack.CarrierId, StringComparison.OrdinalIgnoreCase) ||
                                 key.Equals(pack.CarrierName + ".Default", StringComparison.OrdinalIgnoreCase);
                    if (exact)
                    {
                        carrierEntry = kv.Value;
                        break;
                    }
                    if (carrierEntry == null && key.IndexOf(pack.CarrierName, StringComparison.OrdinalIgnoreCase) >= 0)
                        carrierEntry = kv.Value;
                }
                if (carrierEntry == null)
                {
                    Log.LogWarning("character animation carrier entry not found for " + pack.Folder);
                    return false;
                }
                var addKeys = new[]
                {
                    pack.Id,
                    pack.Name,
                    pack.AssetName,
                    pack.Name.EndsWith(".Default", StringComparison.OrdinalIgnoreCase)
                        ? pack.Name.Substring(0, pack.Name.Length - ".Default".Length) : pack.Name,
                };
                var lookupDict = db._lookup.TryCast<Il2CppSystem.Collections.IDictionary>();
                if (lookupDict == null)
                {
                    Log.LogWarning("character animation lookup cannot be cast to IDictionary");
                    return false;
                }
                foreach (var key in addKeys)
                {
                    if (string.IsNullOrEmpty(key) || db._lookup.ContainsKey(key)) continue;
                    var entry = new CharacterAnimationDatabase.CharacterAnimationEntry();
                    entry.CharacterName = carrierEntry.CharacterName;
                    entry.RigType = carrierEntry.RigType;
                    entry.MenuClip0 = carrierEntry.MenuClip0;
                    entry.MenuClip1 = carrierEntry.MenuClip1;
                    lookupDict[key] = entry;
                    Log.LogInfo("character animation entry added: key=" + key + " char=" + entry.CharacterName + " rig=" + entry.RigType +
                                " clip0=" + (entry.MenuClip0 == null ? "null" : entry.MenuClip0.name) +
                                " clip1=" + (entry.MenuClip1 == null ? "null" : entry.MenuClip1.name));
                }
                return true;
            }
            catch (Exception ex) { Log.LogWarning("character animation entry failed: " + ex.Message); return false; }
        }

        private static void TryAddLocalization(Pack pack)
        {
            try
            {
                var dict = LocalizationManager._map?._map;
                if (dict == null) return;
                if (!string.IsNullOrEmpty(pack.VariantGroup))
                {
                    dict["Cosmetic.Character." + pack.VariantGroup] = pack.DisplayName;
                    dict["Cosmetic.Character." + pack.VariantGroup + ".Description"] = pack.Description;
                }
                dict["Cosmetic." + pack.Id] = pack.DisplayName;
                dict["Cosmetic." + pack.Id + ".Description"] = pack.Description;
            }
            catch (Exception ex) { Log.LogWarning("character localization add failed (" + pack.Id + "): " + ex.Message); }
        }

        private static bool LoadAssets(Pack pack)
        {
            if (pack.Loaded) return true;
            if (pack.Disabled) return false;
            try
            {
                var modelPath = Path.Combine(pack.PackPath, "model.bin");
                if (!File.Exists(modelPath)) { Log.LogWarning("character model not found: " + pack.Folder); pack.Disabled = true; return false; }
                using var fs = File.OpenRead(modelPath);
                using var br = new BinaryReader(fs, Encoding.UTF8);
                var magic = br.ReadBytes(4);
                if (magic.Length != 4 || magic[0] != 'S' || magic[1] != 'G' || magic[2] != 'T' || magic[3] != 'C')
                {
                    Log.LogWarning("character model.bin has a bad magic value: " + pack.Folder);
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
                    textures[i] = InstrumentPort.LoadTexture(Path.Combine(pack.PackPath, "textures", texNames[i]), texNames[i], pack.MeshPrefix);
                int boneCount = (int)br.ReadUInt32();
                var boneNames = new string[boneCount];
                for (int i = 0; i < boneCount; i++)
                {
                    int len = (int)br.ReadUInt32();
                    boneNames[i] = Encoding.UTF8.GetString(br.ReadBytes(len));
                }
                int partCount = (int)br.ReadUInt32();
                var parts = new List<RawPart>(partCount);
                for (int p = 0; p < partCount; p++)
                {
                    int nameLen = (int)br.ReadUInt32();
                    var name = Encoding.ASCII.GetString(br.ReadBytes(nameLen));
                    int slot = (int)br.ReadUInt32();
                    int texIndex = br.ReadInt32();
                    bool blend = br.ReadUInt32() != 0;
                    int vc = (int)br.ReadUInt32();
                    int ic = (int)br.ReadUInt32();
                    var part = new RawPart
                    {
                        Name = name, Slot = slot, TexIndex = texIndex, Blend = blend,
                        Verts = new Vector3[vc], Normals = new Vector3[vc], Tangents = new Vector4[vc],
                        Uvs = new Vector2[vc], BoneIndices = new int[vc * 4], Weights = new float[vc * 4],
                        Tris = new int[ic],
                    };
                    for (int i = 0; i < vc; i++)
                    {
                        part.Verts[i] = new Vector3(br.ReadSingle(), br.ReadSingle(), br.ReadSingle());
                        part.Normals[i] = new Vector3(br.ReadSingle(), br.ReadSingle(), br.ReadSingle());
                        part.Tangents[i] = new Vector4(br.ReadSingle(), br.ReadSingle(), br.ReadSingle(), br.ReadSingle());
                        part.Uvs[i] = new Vector2(br.ReadSingle(), br.ReadSingle());
                        for (int k = 0; k < 4; k++) part.BoneIndices[i * 4 + k] = br.ReadInt32();
                        for (int k = 0; k < 4; k++) part.Weights[i * 4 + k] = br.ReadSingle();
                    }
                    for (int i = 0; i < ic; i++) part.Tris[i] = (int)br.ReadUInt32();
                    parts.Add(part);
                }
                pack.Textures = textures;
                pack.BoneNames = boneNames;
                pack.RawParts.Clear();
                pack.RawParts.AddRange(parts);
                pack.HasBody = false;
                pack.HasHead = false;
                foreach (var part in parts)
                {
                    if (part.Slot == 0) pack.HasBody = true;
                    else if (part.Slot == 1) pack.HasHead = true;
                }
                pack.Loaded = true;
                Log.LogInfo("character model loaded " + pack.Folder + ": " + parts.Count + " parts, " + texCount + " textures, " + boneCount + " bones, version " + version);
                return true;
            }
            catch (Exception ex)
            {
                Log.LogWarning("load character assets failed (" + pack.Folder + "): " + ex);
                pack.Disabled = true;
                return false;
            }
        }

        private static void BuildSlot(Pack pack, int slot, SkinnedMeshRenderer smr)
        {
            if (slot == 0 && pack.BodyBuilt) return;
            if (slot == 1 && pack.HeadBuilt) return;
            if (smr == null || smr.sharedMesh == null) return;
            var parts = new List<RawPart>();
            foreach (var part in pack.RawParts)
                if (part.Slot == slot) parts.Add(part);
            if (parts.Count == 0)
            {
                if (slot == 0) pack.BodyBuilt = true; else pack.HeadBuilt = true;
                return;
            }
            var bones = smr.bones;
            var boneMap = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            int rootIndex = 0;
            if (bones != null)
            {
                for (int i = 0; i < bones.Length; i++)
                {
                    var b = bones[i];
                    if (b == null) continue;
                    string bn = b.name;
                    if (!boneMap.ContainsKey(bn)) boneMap[bn] = i;
                    if (string.Equals(bn, "Root_M", StringComparison.OrdinalIgnoreCase) ||
                        string.Equals(bn, "Head_M", StringComparison.OrdinalIgnoreCase) ||
                        string.Equals(bn, "Chest_M", StringComparison.OrdinalIgnoreCase))
                    {
                        if (rootIndex == 0) rootIndex = i;
                    }
                }
            }
            if (boneMap.Count == 0)
            {
                Log.LogWarning("character carrier SMR has no bones: " + pack.Folder);
                return;
            }
            var verts = new List<Vector3>();
            var normals = new List<Vector3>();
            var tangents = new List<Vector4>();
            var uvs = new List<Vector2>();
            var weights = new List<BoneWeight>();
            var subTris = new List<int[]>();
            var materials = new List<Material>();
            Shader shader = Shader.Find("Universal Render Pipeline/Lit");
            if (shader == null) shader = Shader.Find("Universal Render Pipeline/Simple Lit");
            if (shader == null) shader = Shader.Find("Standard");
            if (shader == null) { Log.LogWarning("no shader for character " + pack.Folder); return; }
            foreach (var part in parts)
            {
                int baseVertex = verts.Count;
                int vc = part.Verts.Length;
                for (int i = 0; i < vc; i++)
                {
                    verts.Add(part.Verts[i]);
                    normals.Add(part.Normals[i]);
                    tangents.Add(part.Tangents[i]);
                    uvs.Add(part.Uvs[i]);
                    var bw = new BoneWeight();
                    float sum = 0f;
                    int[] mapped = new int[4];
                    float[] w = new float[4];
                    for (int k = 0; k < 4; k++)
                    {
                        int bi = part.BoneIndices[i * 4 + k];
                        float wk = part.Weights[i * 4 + k];
                        if (wk <= 0f) { mapped[k] = rootIndex; w[k] = 0f; continue; }
                        string bn = bi >= 0 && bi < pack.BoneNames.Length ? pack.BoneNames[bi] : null;
                        int si;
                        if (bn == null || !boneMap.TryGetValue(bn, out si))
                        {
                            if (bn != null && MissingBonesLogged.Add(pack.Folder + ":" + bn))
                                Log.LogWarning("character bone not on carrier SMR: " + bn + " (" + pack.Folder + ", slot " + slot + ")");
                            si = rootIndex;
                        }
                        mapped[k] = si;
                        w[k] = wk;
                        sum += wk;
                    }
                    if (sum <= 1e-6f) { mapped[0] = rootIndex; w[0] = 1f; sum = 1f; }
                    bw.boneIndex0 = mapped[0]; bw.boneIndex1 = mapped[1]; bw.boneIndex2 = mapped[2]; bw.boneIndex3 = mapped[3];
                    bw.weight0 = w[0] / sum; bw.weight1 = w[1] / sum; bw.weight2 = w[2] / sum; bw.weight3 = w[3] / sum;
                    weights.Add(bw);
                }
                var tris = new int[part.Tris.Length];
                for (int i = 0; i < part.Tris.Length; i++) tris[i] = part.Tris[i] + baseVertex;
                subTris.Add(tris);
                var mat = new Material(shader);
                mat.name = pack.MeshPrefix + part.Name;
                mat.hideFlags = HideFlags.DontUnloadUnusedAsset;
                if (part.TexIndex >= 0 && part.TexIndex < pack.Textures.Length && pack.Textures[part.TexIndex] != null)
                    mat.SetTexture("_BaseMap", pack.Textures[part.TexIndex]);
                mat.SetColor("_BaseColor", Color.white);
                mat.SetFloat("_Metallic", 0f);
                mat.SetFloat("_Smoothness", 0.35f);
                mat.SetFloat("_Cull", 0f);
                if (part.Blend)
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
                materials.Add(mat);
            }
            var mesh = new Mesh();
            mesh.name = pack.MeshPrefix + (slot == 0 ? "Body" : "Head");
            mesh.hideFlags = HideFlags.DontUnloadUnusedAsset;
            var vArr = new Il2CppStructArray<Vector3>(verts.Count);
            var nArr = new Il2CppStructArray<Vector3>(verts.Count);
            var tArr = new Il2CppStructArray<Vector4>(verts.Count);
            var uArr = new Il2CppStructArray<Vector2>(verts.Count);
            var wArr = new Il2CppStructArray<BoneWeight>(verts.Count);
            Vector3 min = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue);
            Vector3 max = new Vector3(float.MinValue, float.MinValue, float.MinValue);
            for (int i = 0; i < verts.Count; i++)
            {
                vArr[i] = verts[i]; nArr[i] = normals[i]; tArr[i] = tangents[i]; uArr[i] = uvs[i]; wArr[i] = weights[i];
                min = Vector3.Min(min, verts[i]);
                max = Vector3.Max(max, verts[i]);
            }
            mesh.SetVertices(vArr);
            mesh.SetNormals(nArr);
            mesh.SetTangents(tArr);
            mesh.SetUVs(0, uArr);
            mesh.boneWeights = wArr;
            mesh.bindposes = smr.sharedMesh.bindposes;
            mesh.subMeshCount = subTris.Count;
            for (int s = 0; s < subTris.Count; s++)
            {
                var tArr2 = new Il2CppStructArray<int>(subTris[s].Length);
                for (int i = 0; i < subTris[s].Length; i++) tArr2[i] = subTris[s][i];
                mesh.SetTriangles(tArr2, s);
            }
            mesh.RecalculateBounds();
            if (verts.Count > 0) mesh.bounds = new Bounds((min + max) * 0.5f, max - min);
            var matArr = new Il2CppReferenceArray<Material>(materials.Count);
            for (int i = 0; i < materials.Count; i++) matArr[i] = materials[i];
            if (slot == 0)
            {
                pack.BodyMesh = mesh;
                pack.BodyMaterials = materials.ToArray();
                pack.BodyBuilt = true;
            }
            else
            {
                pack.HeadMesh = mesh;
                pack.HeadMaterials = materials.ToArray();
                pack.HeadBuilt = true;
            }
            Log.LogInfo("built character " + (slot == 0 ? "body" : "head") + " mesh for " + pack.Folder + ": " + verts.Count + " verts, " + subTris.Count + " submeshes");
        }

        private static Material[] CopyMaterials(Il2CppReferenceArray<Material> arr)
        {
            if (arr == null) return new Material[0];
            var result = new Material[arr.Length];
            for (int i = 0; i < arr.Length; i++) result[i] = arr[i];
            return result;
        }

        private static SkinnedMeshRenderer FindSmr(Transform rig, string name)
        {
            var t = InstrumentPort.FindDeep(rig, name);
            if (t == null)
            {
                foreach (var smr in rig.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                {
                    if (smr != null && smr.name.IndexOf(name, StringComparison.OrdinalIgnoreCase) >= 0) return smr;
                }
                return null;
            }
            return t.GetComponent<SkinnedMeshRenderer>();
        }

        private static Transform FindRig(Transform templateRoot)
        {
            if (templateRoot == null) return null;
            var t = InstrumentPort.FindDeep(templateRoot, "Geometry");
            if (t == null) return null;
            for (var cur = t; cur != null && cur != templateRoot; cur = cur.parent)
            {
                if (cur.name.EndsWith("_Rig", StringComparison.OrdinalIgnoreCase)) return cur;
            }
            return t.parent != null ? t.parent : templateRoot;
        }

        private static void RestoreRig(RigState state)
        {
            try
            {
                if (state.Body != null)
                {
                    state.Body.sharedMesh = state.BodyMesh;
                    var mats = new Il2CppReferenceArray<Material>(state.BodyMaterials == null ? 0 : state.BodyMaterials.Length);
                    if (state.BodyMaterials != null) for (int i = 0; i < state.BodyMaterials.Length; i++) mats[i] = state.BodyMaterials[i];
                    state.Body.sharedMaterials = mats;
                    state.Body.updateWhenOffscreen = state.BodyUpdate;
                    state.Body.localBounds = state.BodyBounds;
                }
                if (state.Head != null)
                {
                    state.Head.sharedMesh = state.HeadMesh;
                    var mats = new Il2CppReferenceArray<Material>(state.HeadMaterials == null ? 0 : state.HeadMaterials.Length);
                    if (state.HeadMaterials != null) for (int i = 0; i < state.HeadMaterials.Length; i++) mats[i] = state.HeadMaterials[i];
                    state.Head.sharedMaterials = mats;
                    state.Head.updateWhenOffscreen = state.HeadUpdate;
                    state.Head.localBounds = state.HeadBounds;
                }
                for (int i = 0; i < state.DisabledRenderers.Count; i++)
                {
                    var smr = state.DisabledRenderers[i];
                    if (smr != null) smr.enabled = state.DisabledRendererEnabled[i];
                }
                foreach (var go in state.DisabledObjects)
                    if (go != null) go.SetActive(true);
                foreach (var lg in state.DisabledLodGroups)
                    if (lg != null) lg.enabled = true;
            }
            catch (Exception ex) { Log.LogWarning("restore character rig failed: " + ex.Message); }
        }

        private static bool SameMesh(Mesh a, Mesh b)
        {
            if (a == null || b == null) return a == null && b == null;
            return a.Pointer == b.Pointer;
        }

        private static void DisableSlotRenderer(RigState state, SkinnedMeshRenderer smr)
        {
            if (smr == null) return;
            if (smr.enabled)
            {
                smr.enabled = false;
                if (!state.DisabledRenderers.Contains(smr))
                {
                    state.DisabledRenderers.Add(smr);
                    state.DisabledRendererEnabled.Add(true);
                }
            }
        }

        private static void ApplyMeshes(RigState state, Pack pack)
        {
            if (state.Body != null)
            {
                if (pack.BodyMesh != null)
                {
                    state.Body.sharedMesh = pack.BodyMesh;
                    var mats = new Il2CppReferenceArray<Material>(pack.BodyMaterials.Length);
                    for (int i = 0; i < pack.BodyMaterials.Length; i++) mats[i] = pack.BodyMaterials[i];
                    state.Body.sharedMaterials = mats;
                    state.Body.updateWhenOffscreen = true;
                    state.Body.localBounds = pack.BodyMesh.bounds;
                    state.Body.enabled = true;
                }
                else
                {
                    DisableSlotRenderer(state, state.Body);
                }
            }
            if (state.Head != null)
            {
                if (pack.HeadMesh != null)
                {
                    state.Head.sharedMesh = pack.HeadMesh;
                    var mats = new Il2CppReferenceArray<Material>(pack.HeadMaterials.Length);
                    for (int i = 0; i < pack.HeadMaterials.Length; i++) mats[i] = pack.HeadMaterials[i];
                    state.Head.sharedMaterials = mats;
                    state.Head.updateWhenOffscreen = true;
                    state.Head.localBounds = pack.HeadMesh.bounds;
                    state.Head.enabled = true;
                }
                else
                {
                    DisableSlotRenderer(state, state.Head);
                }
            }
        }

        private static void DisableExtraRenderers(Transform rig, RigState state, SkinnedMeshRenderer body, SkinnedMeshRenderer head)
        {
            try
            {
                foreach (var lg in rig.GetComponentsInChildren<LODGroup>(true))
                {
                    if (lg == null || !lg.enabled) continue;
                    lg.enabled = false;
                    if (!state.DisabledLodGroups.Contains(lg)) state.DisabledLodGroups.Add(lg);
                }
            }
            catch (Exception ex) { Log.LogWarning("disable character LODGroup failed: " + ex.Message); }
            try
            {
                var geometry = InstrumentPort.FindDeep(rig, "Geometry");
                if (geometry == null) return;
                for (int i = 0; i < geometry.childCount; i++)
                {
                    var child = geometry.GetChild(i);
                    if (child == null) continue;
                    if (child.name.StartsWith("LOD_", StringComparison.OrdinalIgnoreCase) &&
                        !child.name.Equals("LOD_00", StringComparison.OrdinalIgnoreCase))
                    {
                        if (child.gameObject.activeSelf)
                        {
                            child.gameObject.SetActive(false);
                            if (!state.DisabledObjects.Contains(child.gameObject)) state.DisabledObjects.Add(child.gameObject);
                        }
                    }
                }
                foreach (var smr in geometry.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                {
                    if (smr == null || smr == body || smr == head) continue;
                    if (smr.enabled)
                    {
                        smr.enabled = false;
                        if (!state.DisabledRenderers.Contains(smr))
                        {
                            state.DisabledRenderers.Add(smr);
                            state.DisabledRendererEnabled.Add(true);
                        }
                    }
                }
            }
            catch (Exception ex) { Log.LogWarning("disable character LODs failed: " + ex.Message); }
        }

        private static bool RigNeedsSwap(RigState state, Pack pack)
        {
            if (state.Body != null)
            {
                if (pack.BodyMesh != null && !SameMesh(state.Body.sharedMesh, pack.BodyMesh)) return true;
                if (pack.BodyMesh == null && state.Body.enabled) return true;
            }
            if (state.Head != null)
            {
                if (pack.HeadMesh != null && !SameMesh(state.Head.sharedMesh, pack.HeadMesh)) return true;
                if (pack.HeadMesh == null && state.Head.enabled) return true;
            }
            foreach (var lg in state.DisabledLodGroups)
                if (lg != null && lg.enabled) return true;
            return false;
        }

        private static void ApplyToRig(Transform rig, Pack pack, string why)
        {
            if (rig == null) return;
            int key = rig.GetInstanceID();
            RigStates.TryGetValue(key, out var state);
            if (pack == null)
            {
                if (state != null)
                {
                    RestoreRig(state);
                    RigStates.Remove(key);
                    Log.LogInfo("restored vanilla character rig: " + InstrumentPort.PathOf(rig));
                }
                return;
            }
            if (state != null && ReferenceEquals(state.Pack, pack))
            {
                if (RigNeedsSwap(state, pack))
                {
                    ApplyMeshes(state, pack);
                    DisableExtraRenderers(rig, state, state.Body, state.Head);
                    Log.LogInfo("SWAP [refresh] character id=" + pack.Id + " rig=" + InstrumentPort.PathOf(rig) +
                                " body=" + (state.Body == null ? "none" : state.Body.sharedMesh.vertexCount.ToString()) +
                                " head=" + (state.Head == null ? "none" : state.Head.sharedMesh.vertexCount.ToString()));
                }
                return;
            }
            if (state != null)
            {
                RestoreRig(state);
                RigStates.Remove(key);
                state = null;
            }
            if (!LoadAssets(pack)) return;
            var body = FindSmr(rig, "LOD00_Body");
            var head = FindSmr(rig, "LOD00_Head");
            if (body == null && head == null)
            {
                Log.LogWarning("character rig has no LOD00 body/head: " + InstrumentPort.PathOf(rig));
                return;
            }
            if (body != null) BuildSlot(pack, 0, body);
            if (head != null) BuildSlot(pack, 1, head);
            if ((body != null && pack.HasBody && pack.BodyMesh == null) || (head != null && pack.HasHead && pack.HeadMesh == null))
            {
                Log.LogWarning("character meshes not built for " + pack.Folder);
                return;
            }
            state = new RigState { Pack = pack, Body = body, Head = head };
            if (body != null)
            {
                state.BodyMesh = body.sharedMesh;
                state.BodyMaterials = CopyMaterials(body.sharedMaterials);
                state.BodyUpdate = body.updateWhenOffscreen;
                state.BodyBounds = body.localBounds;
            }
            if (head != null)
            {
                state.HeadMesh = head.sharedMesh;
                state.HeadMaterials = CopyMaterials(head.sharedMaterials);
                state.HeadUpdate = head.updateWhenOffscreen;
                state.HeadBounds = head.localBounds;
            }
            ApplyMeshes(state, pack);
            DisableExtraRenderers(rig, state, body, head);
            RigStates[key] = state;
            Log.LogInfo("SWAP [" + why + "] character id=" + pack.Id + " rig=" + InstrumentPort.PathOf(rig) +
                        " body=" + (body == null ? "none" : body.sharedMesh.vertexCount.ToString()) +
                        " head=" + (head == null ? "none" : head.sharedMesh.vertexCount.ToString()));
        }

        internal static bool EnsureAllAnimationEntries()
        {
            bool allDone = true;
            foreach (var p in Packs)
            {
                if (!p.Registered || p.Disabled) continue;
                if (!EnsureAnimationEntries(p)) allDone = false;
            }
            return allDone;
        }

        internal static bool CheckSavedProfile()
        {
            try
            {
                if (!_savedProfileRead)
                {
                    _savedProfileRead = true;
                    var path = Path.Combine(Application.persistentDataPath, "release", "save", "profiles.json");
                    if (!File.Exists(path)) { Log.LogInfo("profiles.json not found at " + path); return true; }
                    string savedCharacter = "";
                    using (var doc = JsonDocument.Parse(File.ReadAllText(path)))
                    {
                        if (doc.RootElement.ValueKind != JsonValueKind.Array) return true;
                        foreach (var profile in doc.RootElement.EnumerateArray())
                        {
                            bool isMain = profile.TryGetProperty("IsMain", out var m) && m.ValueKind == JsonValueKind.True;
                            if (!isMain) continue;
                            if (profile.TryGetProperty("Persona", out var savedPersona) &&
                                savedPersona.TryGetProperty("CharacterId", out var cid) && cid.ValueKind == JsonValueKind.String)
                                savedCharacter = cid.GetString() ?? "";
                            break;
                        }
                    }
                    _savedCharacterId = savedCharacter;
                    _savedCharacterPack = FindPack(savedCharacter);
                    Log.LogInfo("saved main character id=" + savedCharacter + (_savedCharacterPack == null ? " (vanilla)" : " (custom pack)"));
                    if (_savedCharacterPack == null) return true;
                }
                if (_savedCharacterPack == null) return true;
                var persona = GlobalVariables.Players?.MainProfile?.Persona;
                if (persona == null) return false;
                var cosmetic = _savedCharacterPack.Cosmetic;
                if (cosmetic == null) return false;
                bool applied = persona.Character != null && persona.Character.Pointer == cosmetic.Pointer;
                if (!applied && !_savedCharacterTried)
                {
                    _savedCharacterTried = true;
                    persona.SetCosmetic(cosmetic);
                    Log.LogInfo("saved custom character selected on main profile: " + persona.CharacterId);
                    applied = persona.Character != null && persona.Character.Pointer == cosmetic.Pointer;
                }
                return applied || _savedCharacterTried;
            }
            catch (Exception ex) { Log.LogWarning("character saved profile check failed: " + ex.Message); return true; }
        }

        private static void WatchTemplate(Transform templateRoot, bool allowMainFallback)
        {
            if (templateRoot == null) return;
            string lookId = InstrumentPort.LookIdOf(templateRoot);
            Pack pack = null;
            if (!string.IsNullOrEmpty(lookId))
            {
                pack = FindPack(lookId);
            }
            else if (allowMainFallback)
            {
                pack = MainPack();
            }
            var rig = FindRig(templateRoot);
            if (rig == null) return;
            ApplyToRig(rig, pack, "watch");
        }

        internal static void WatchCharacters()
        {
            try
            {
                var cst = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CharacterSelectionPersonaTemplate>());
                if (cst != null)
                {
                    foreach (var raw in cst)
                    {
                        var t = raw?.TryCast<CharacterSelectionPersonaTemplate>();
                        if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                        WatchTemplate(t.transform, false);
                    }
                }
                var gst = Resources.FindObjectsOfTypeAll(Il2CppType.Of<GuitaristPersonaTemplate>());
                if (gst != null)
                {
                    foreach (var raw in gst)
                    {
                        var t = raw?.TryCast<GuitaristPersonaTemplate>();
                        if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                        WatchTemplate(t.transform, true);
                    }
                }
                var vst = Resources.FindObjectsOfTypeAll(Il2CppType.Of<VocalistPersonaTemplate>());
                if (vst != null)
                {
                    foreach (var raw in vst)
                    {
                        var t = raw?.TryCast<VocalistPersonaTemplate>();
                        if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                        WatchTemplate(t.transform, true);
                    }
                }
                var dst = Resources.FindObjectsOfTypeAll(Il2CppType.Of<DrummerPersonaTemplate>());
                if (dst != null)
                {
                    foreach (var raw in dst)
                    {
                        var t = raw?.TryCast<DrummerPersonaTemplate>();
                        if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                        WatchTemplate(t.transform, true);
                    }
                }
            }
            catch (Exception ex) { Log.LogWarning("watch characters failed: " + ex.Message); }
        }
    }

    public class CharacterHost : MonoBehaviour
    {
        public CharacterHost(IntPtr ptr) : base(ptr) { }

        private float _next;
        private float _watchNext;
        private bool _animDone;
        private bool _savedProfileChecked;

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 0.5f;
            try
            {
                if (!CharacterPort.Register()) return;
                if (!_savedProfileChecked)
                    _savedProfileChecked = CharacterPort.CheckSavedProfile();
                if (!_animDone && CharacterPort.Packs.Count > 0)
                    _animDone = CharacterPort.EnsureAllAnimationEntries();
                if (CharacterPort.Packs.Count == 0) return;
                if (Time.unscaledTime >= _watchNext)
                {
                    _watchNext = Time.unscaledTime + 0.5f;
                    CharacterPort.WatchCharacters();
                }
            }
            catch (Exception ex)
            {
                CharacterPort.Log.LogWarning("character host update error: " + ex.Message);
            }
        }
    }
}
