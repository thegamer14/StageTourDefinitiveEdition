using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using BepInEx.Logging;
using EliteSDF;
using HarmonyLib;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using Il2CppInterop.Runtime.InteropTypes;
using RebirthClient.Menu.MusicLibrary;
using UnityEngine;
using UnityEngine.UI;

namespace StageTourModKit
{
    /// <summary>
    /// Read-only check for the album art. It logs what the library holds and
    /// what object draws the large card. It never sets a texture.
    /// </summary>
    public static class CoverAudit
    {
        internal static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("coveraudit");

        private static bool _installed;

        public static void Install(Harmony harmony)
        {
            if (_installed) return;
            _installed = true;
            try
            {
                ClassInjector.RegisterTypeInIl2Cpp<CoverAuditBehaviour>();
                var host = new GameObject("StageTourCoverAudit");
                UnityEngine.Object.DontDestroyOnLoad(host);
                host.hideFlags = HideFlags.HideAndDontSave;
                host.AddComponent<CoverAuditBehaviour>();
                Log.LogInfo("cover audit installed (read only)");
            }
            catch (Exception ex) { Log.LogWarning("cover audit install failed: " + ex); }
        }

        internal static void Check()
        {
            try
            {
                var library = FindLibrary();
                if (library == null) return;

                string selected = "?";
                try
                {
                    var entry = library._selectedEntry;
                    selected = entry == null ? "null" : entry.Id;
                }
                catch { }
                if (selected != CustomSongData.Id)
                {
                    if (MusicLibrary._selectedSongId != CustomSongData.Id) return;
                    selected = MusicLibrary._selectedSongId;
                }

                Texture album = null, fallback = null;
                try { album = library._albumCover == null ? null : library._albumCover.mainTexture; } catch { }
                try { fallback = library._defaultAlbumCover; } catch { }

                Log.LogInfo("cover audit: selected=" + selected +
                            " albumCover=" + TexName(album) +
                            " defaultCover=" + TexName(fallback));

                DumpHashes();
                DumpVisibleCard();
            }
            catch (Exception ex) { Log.LogWarning("cover audit failed: " + ex.Message); }
        }

        private static MusicLibrary FindLibrary()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MusicLibrary>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var library = obj?.TryCast<MusicLibrary>();
                    if (library == null || library.gameObject == null) continue;
                    if (!library.gameObject.activeInHierarchy || !library.isActiveAndEnabled) continue;
                    return library;
                }
            }
            catch { }
            return null;
        }

        private static void DumpHashes()
        {
            try
            {
                var chartArt = ReadChartArt();
                if (chartArt == null)
                {
                    Log.LogWarning("cover audit: chart art not readable");
                    return;
                }
                var chartHash = Md5(chartArt);
                var coverHash = File.Exists(CustomSongData.CoverPath)
                    ? Md5(File.ReadAllBytes(CustomSongData.CoverPath)) : null;
                var tableHash = ReadTableArtHash(CustomSongData.Id);

                Log.LogInfo("cover audit: chartArt=" + chartArt.Length + "B " + Hex(chartHash) +
                            " tableArt=" + (tableHash == null ? "missing" : Hex(tableHash)) +
                            " tableMatchesChart=" + (tableHash != null && Same(tableHash, chartHash)) +
                            " coverFile=" + (coverHash == null ? "missing" : Hex(coverHash)));
            }
            catch (Exception ex) { Log.LogWarning("cover audit hash failed: " + ex.Message); }
        }

        private static byte[] ReadChartArt()
        {
            if (!File.Exists(CustomSongData.StsgPath)) return null;
            var data = File.ReadAllBytes(CustomSongData.StsgPath);
            if (data.Length < 64 || data[0] != (byte)'S' || data[1] != (byte)'T' ||
                data[2] != (byte)'S' || data[3] != (byte)'G') return null;
            var chartAt = BitConverter.ToInt64(data, 24);
            if (chartAt <= 56 || chartAt > data.Length) return null;
            var art = new byte[chartAt - 56];
            Array.Copy(data, 56, art, 0, art.Length);
            return art;
        }

        private static byte[] ReadTableArtHash(string id)
        {
            const long TableAt = 0xA210C;
            try
            {
                if (!File.Exists(PlainPac.CopyPath)) return null;
                using var stream = File.OpenRead(PlainPac.CopyPath);
                if (stream.Length < TableAt + 4) return null;
                stream.Position = TableAt;
                var countBytes = new byte[4];
                if (stream.Read(countBytes, 0, 4) != 4) return null;
                var count = BitConverter.ToUInt32(countBytes, 0);
                for (var i = 0; i < count; i++)
                {
                    var length = stream.ReadByte();
                    if (length <= 0) return null;
                    var name = new byte[length];
                    if (stream.Read(name, 0, length) != length) return null;
                    if (Encoding.UTF8.GetString(name) == id)
                    {
                        var hash = new byte[16];
                        if (stream.Read(hash, 0, 16) != 16) return null;
                        return hash;
                    }
                    stream.Seek(16 + 16 + 12 + 16 + 12, SeekOrigin.Current);
                }
            }
            catch (Exception ex) { Log.LogWarning("cover audit table read failed: " + ex.Message); }
            return null;
        }

        private static void DumpVisibleCard()
        {
            try
            {
                string best = null;
                var bestArea = 0f;
                var minimum = Screen.width * (float)Screen.height * 0.01f;

                var graphics = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Graphic>());
                if (graphics != null)
                {
                    foreach (var obj in graphics)
                    {
                        var graphic = obj?.TryCast<Graphic>();
                        if (graphic == null || graphic.gameObject == null) continue;
                        if (!graphic.gameObject.activeInHierarchy || graphic.canvas == null) continue;
                        var rect = ScreenRect(graphic.rectTransform, graphic.canvas);
                        if (rect.width * rect.height < minimum) continue;
                        if (rect.center.x <= Screen.width * 0.45f) continue;
                        var area = Mathf.Abs(rect.width * rect.height);
                        if (area <= bestArea) continue;
                        bestArea = area;
                        best = "Graphic " + PathOf(graphic.transform) + " type=" + graphic.GetType().Name +
                               " tex=" + TexName(graphic.mainTexture) + " rect=" + RectText(rect);
                    }
                }

                var renderers = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Renderer>());
                if (renderers != null)
                {
                    foreach (var obj in renderers)
                    {
                        var renderer = obj?.TryCast<Renderer>();
                        if (renderer == null || renderer.gameObject == null) continue;
                        if (!renderer.gameObject.activeInHierarchy) continue;
                        var rect = ScreenRect(renderer);
                        if (rect.width * rect.height < minimum) continue;
                        if (rect.center.x <= Screen.width * 0.45f) continue;
                        var area = Mathf.Abs(rect.width * rect.height);
                        if (area <= bestArea) continue;
                        Texture texture = null;
                        try
                        {
                            var material = renderer.sharedMaterial;
                            if (material != null) texture = material.mainTexture;
                        }
                        catch { }
                        bestArea = area;
                        best = "Renderer " + PathOf(renderer.transform) + " type=" + renderer.GetType().Name +
                               " tex=" + TexName(texture) + " rect=" + RectText(rect);
                    }
                }

                if (best == null) Log.LogInfo("cover audit: no large right-side graphic or renderer found");
                else Log.LogInfo("cover audit: visible " + best);
            }
            catch (Exception ex) { Log.LogWarning("cover audit card scan failed: " + ex.Message); }
        }

        private static Rect ScreenRect(RectTransform rect, Canvas canvas)
        {
            try
            {
                var corners = new Vector3[4];
                rect.GetWorldCorners(corners);
                var camera = canvas != null && canvas.renderMode != RenderMode.ScreenSpaceOverlay
                    ? canvas.worldCamera : null;
                var a = RectTransformUtility.WorldToScreenPoint(camera, corners[0]);
                var b = RectTransformUtility.WorldToScreenPoint(camera, corners[2]);
                return new Rect(a.x, a.y, b.x - a.x, b.y - a.y);
            }
            catch { return new Rect(0, 0, 0, 0); }
        }

        private static Rect ScreenRect(Renderer renderer)
        {
            try
            {
                var camera = Camera.main;
                if (camera == null) return new Rect(0, 0, 0, 0);
                var bounds = renderer.bounds;
                var min = new Vector2(float.MaxValue, float.MaxValue);
                var max = new Vector2(float.MinValue, float.MinValue);
                for (var i = 0; i < 8; i++)
                {
                    var corner = new Vector3(
                        (i & 1) == 0 ? bounds.min.x : bounds.max.x,
                        (i & 2) == 0 ? bounds.min.y : bounds.max.y,
                        (i & 4) == 0 ? bounds.min.z : bounds.max.z);
                    var point = camera.WorldToScreenPoint(corner);
                    min = Vector2.Min(min, point);
                    max = Vector2.Max(max, point);
                }
                return new Rect(min.x, min.y, max.x - min.x, max.y - min.y);
            }
            catch { return new Rect(0, 0, 0, 0); }
        }

        internal static string PathOf(Transform transform)
        {
            try
            {
                var name = transform.name;
                var parent = transform.parent;
                var guard = 0;
                while (parent != null && guard++ < 32)
                {
                    name = parent.name + "/" + name;
                    parent = parent.parent;
                }
                return name;
            }
            catch { return "?"; }
        }

        internal static string TexName(Texture texture)
        {
            if (texture == null) return "null";
            try { return (texture.name ?? "?") + " " + texture.width + "x" + texture.height; }
            catch { return "?"; }
        }

        private static string RectText(Rect rect) =>
            rect.x.ToString("0") + "," + rect.y.ToString("0") + " " +
            rect.width.ToString("0") + "x" + rect.height.ToString("0");

        private static byte[] Md5(byte[] data)
        {
            using var md5 = MD5.Create();
            return md5.ComputeHash(data);
        }

        private static bool Same(byte[] a, byte[] b)
        {
            if (a == null || b == null || a.Length != b.Length) return false;
            for (var i = 0; i < a.Length; i++) if (a[i] != b[i]) return false;
            return true;
        }

        private static string Hex(byte[] data) => data == null ? "null" : Convert.ToHexString(data);
    }

    /// <summary>Runs the read-only cover check every two seconds.</summary>
    public class CoverAuditBehaviour : MonoBehaviour
    {
        public CoverAuditBehaviour(IntPtr ptr) : base(ptr) { }

        private float _next;

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 2f;
            CoverAudit.Check();
        }
    }
}
