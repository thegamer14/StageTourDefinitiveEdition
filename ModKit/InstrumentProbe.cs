using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes;
using RebirthClient.Common;
using RebirthClient.Common.Cosmetics;
using RebirthClient.Common.Cosmetics.Templates;
using RebirthClient.Common.Players;
using UnityEngine;

namespace StageTourModKit
{
    /// <summary>Diagnostic probe for guitar cosmetics and spawned guitar objects.</summary>
    public class InstrumentProbe : MonoBehaviour
    {
        public InstrumentProbe(IntPtr ptr) : base(ptr) { }

        private static readonly string Root = Paths.GameRootPath;
        private static readonly string LogPath = Path.Combine(Root, "Mods", "instrument_probe.log");
        private float _next;
        private bool _configDumped;
        private int _shotIndex;
        private float _shotNext;
        private readonly HashSet<int> _seen = new HashSet<int>();

        private static void Write(string line)
        {
            try { File.AppendAllText(LogPath, line + "\n"); } catch { }
        }

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 1f;
            try
            {
                if (!_configDumped)
                {
                    var manager = GlobalVariables.Cosmetics;
                    var config = manager?.Config;
                    if (config != null)
                    {
                        _configDumped = true;
                        DumpConfig(manager, config);
                    }
                }

                DumpPersona();
                DumpSpawnedGuitars();
            }
            catch (Exception ex)
            {
                Write("probe error: " + ex);
            }
        }

        private void DumpConfig(CosmeticsManager manager, CosmeticsConfig config)
        {
            Write("== CONFIG at " + Time.unscaledTime.ToString("0.0"));
            try
            {
                var def = config.DefaultGuitar;
                Write("DefaultGuitar=" + (def == null ? "null" : FormatGuitar(def)));
                Write("Manager guitars count=" + (config._guitars == null ? -1 : config._guitars.Count));
                var guitars = config._guitars;
                if (guitars != null)
                {
                    for (int i = 0; i < guitars.Count; i++)
                    {
                        try { Write("  guitar[" + i + "] " + FormatGuitar(guitars[i])); }
                        catch (Exception ex) { Write("  guitar[" + i + "] error " + ex.Message); }
                    }
                }
                Write("Raw cosmetics array=" + (config._cosmetics == null ? -1 : config._cosmetics.Length));
            }
            catch (Exception ex) { Write("DumpConfig error: " + ex); }
        }

        private static string FormatGuitar(GuitarCosmetic g)
        {
            try
            {
                var sb = new StringBuilder();
                sb.Append("type=").Append(g.GetType().Name);
                sb.Append(" name=").Append(g.name);
                sb.Append(" Id=").Append(g.Id);
                sb.Append(" Name=").Append(g.Name);
                sb.Append(" Rarity=").Append(g.Rarity);
                sb.Append(" Source=").Append(g.Source);
                try { sb.Append(" VariantGroup=").Append(g.VariantGroup == null ? "null" : g.VariantGroup.name); } catch { }
                try
                {
                    var pr = g.PrefabReference;
                    sb.Append(" PrefabGUID=").Append(pr == null ? "null" : pr.AssetGUID);
                    sb.Append(" SubObject=").Append(pr == null ? "" : pr.SubObjectName);
                    sb.Append(" RefString=").Append(pr == null ? "" : pr.ToString());
                }
                catch (Exception ex) { sb.Append(" PrefabRefError=").Append(ex.Message); }
                try
                {
                    var ic = g.Icon;
                    sb.Append(" IconGUID=").Append(ic == null ? "null" : ic.AssetGUID);
                }
                catch { }
                return sb.ToString();
            }
            catch (Exception ex) { return "format error: " + ex.Message; }
        }

        private void DumpPersona()
        {
            try
            {
                var profile = GlobalVariables.Players?.MainProfile;
                var p = profile?.Persona;
                if (p == null) return;
                Write("Persona GuitarId=" + p.GuitarId + " Guitar=" + (p.Guitar == null ? "null" : p.Guitar.Id + "/" + p.Guitar.Name) +
                      " CharacterId=" + p.CharacterId + " BassId=" + p.BassId);
            }
            catch (Exception ex) { Write("DumpPersona error: " + ex.Message); }
        }

        private void DumpSpawnedGuitars()
        {
            var infos = Resources.FindObjectsOfTypeAll(Il2CppType.Of<GuitarAndBassCosmeticInfo>());
            if (infos == null || infos.Length == 0) return;
            foreach (var raw in infos)
            {
                var info = raw?.TryCast<GuitarAndBassCosmeticInfo>();
                if (info == null || info.gameObject == null) continue;
                if (!info.gameObject.activeInHierarchy) continue;
                int id = info.gameObject.GetInstanceID();
                if (!_seen.Add(id)) continue;
                Write("== GuitarAndBassCosmeticInfo on " + PathOf(info.transform) + " id=" + id);
                DumpTree(info.transform, 0, 4);
                try
                {
                    if (_shotIndex < 6 && Time.unscaledTime >= _shotNext)
                    {
                        _shotIndex++;
                        _shotNext = Time.unscaledTime + 2f;
                        var path = Path.Combine(Root, "Mods", "instrument_probe_" + _shotIndex + ".png");
                        ScreenCapture.CaptureScreenshot(path);
                        Write("screenshot " + path);
                    }
                }
                catch (Exception ex) { Write("screenshot error: " + ex.Message); }
            }
        }

        private void DumpTree(Transform t, int depth, int maxDepth)
        {
            if (t == null || depth > maxDepth) return;
            var pad = new string(' ', depth * 2);
            string extra = "";
            try
            {
                var go = t.gameObject;
                var mf = go.GetComponent<MeshFilter>();
                if (mf != null && mf.sharedMesh != null)
                {
                    var m = mf.sharedMesh;
                    extra += " mesh=" + m.name + " bounds=" + m.bounds.size + " center=" + m.bounds.center;
                }
                var mr = go.GetComponent<MeshRenderer>();
                if (mr != null)
                {
                    extra += " mats=";
                    if (mr.sharedMaterials != null)
                    {
                        for (int i = 0; i < mr.sharedMaterials.Length; i++)
                        {
                            var mat = mr.sharedMaterials[i];
                            extra += (i > 0 ? "," : "") + (mat == null ? "null" : mat.name);
                        }
                    }
                    extra += " bounds=" + mr.bounds.size;
                }
                var skinned = go.GetComponent<SkinnedMeshRenderer>();
                if (skinned != null) extra += " skinned=1";
            }
            catch (Exception ex) { extra += " err=" + ex.Message; }
            Write(pad + t.name + " pos=" + t.position + " localPos=" + t.localPosition + " localRot=" + t.localEulerAngles + " localScale=" + t.localScale + extra);
            for (int i = 0; i < t.childCount && depth < maxDepth; i++)
                DumpTree(t.GetChild(i), depth + 1, maxDepth);
        }

        private static string PathOf(Transform t)
        {
            if (t == null) return "?";
            return t.parent == null ? t.name : PathOf(t.parent) + "/" + t.name;
        }
    }
}
