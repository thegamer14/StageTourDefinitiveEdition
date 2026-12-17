using System;
using System.Reflection;
using BepInEx.Logging;
using Cysharp.Threading.Tasks;
using EliteSDF;
using HarmonyLib;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.Injection;
using Il2CppInterop.Runtime.InteropTypes;
using RebirthClient.Common.Helpers;
using RebirthClient.Common.Song;
using RebirthClient.Menu.MusicLibrary;
using RebirthCommon.Song;
using UnityEngine;
using UnityEngine.UI;

namespace StageTourModKit
{
    /// <summary>
    /// Makes the music library show the NF cover for The Search. The cover is a
    /// SDF (or a RawImage on some builds). The game can overwrite the texture
    /// after the row is selected, so this class keeps the right texture on the
    /// object that draws the large card.
    /// </summary>
    public static class CoverFix
    {
        internal static readonly ManualLogSource Log =
            BepInEx.Logging.Logger.CreateLogSource("coverfix");

        private static bool _installed;
        private static bool _setting;
        private static Sprite _sprite;
        private static Texture2D _spriteSource;
        private static Graphic _target;
        private static float _targetAt;
        private static GameObject _overlay;
        private static bool _overlayReady;
        private static float _scanAt;
        private static bool _nativeLogged;

        public static void Install(Harmony harmony)
        {
            if (_installed) return;
            _installed = true;
            try
            {
                // The chart already carries the 512x512 NF art, so do not
                // replace the native art loader with the smaller 300x300 PNG.
                PatchLibrary(harmony);
                PatchSdfSetter(harmony);

                ClassInjector.RegisterTypeInIl2Cpp<CoverFixBehaviour>();
                var host = new GameObject("StageTourCoverFix");
                UnityEngine.Object.DontDestroyOnLoad(host);
                host.hideFlags = HideFlags.HideAndDontSave;
                host.AddComponent<CoverFixBehaviour>();
                Log.LogInfo("cover fix installed");
            }
            catch (Exception ex) { Log.LogWarning("cover fix install failed: " + ex); }
        }

        private static void PatchStaticArt(Harmony harmony, Type type)
        {
            try
            {
                MethodInfo method = null;
                foreach (var candidate in type.GetMethods(BindingFlags.Public | BindingFlags.NonPublic |
                                                         BindingFlags.Static))
                {
                    if (candidate.Name != "LoadAlbumArt") continue;
                    if (candidate.ReturnType != typeof(UniTask<Texture2D>)) continue;
                    method = candidate;
                    break;
                }
                if (method == null)
                {
                    Log.LogWarning("LoadAlbumArt not found on " + type.Name);
                    return;
                }
                var parameters = method.GetParameters();
                var bySong = parameters.Length > 0 && parameters[0].ParameterType == typeof(SongEntry);
                var prefix = typeof(CoverFix).GetMethod(bySong ? nameof(LoadAlbumArtPrefix)
                        : nameof(LoadAlbumArtByIdPrefix),
                    BindingFlags.Static | BindingFlags.NonPublic);
                harmony.Patch(method, prefix: new HarmonyMethod(prefix));
                Log.LogInfo("patched " + type.Name + ".LoadAlbumArt");
            }
            catch (Exception ex) { Log.LogWarning("patch " + type.Name + " failed: " + ex.Message); }
        }

        private static bool LoadAlbumArtPrefix(SongEntry song, ref UniTask<Texture2D> __result)
        {
            try
            {
                if (song == null || song.Id != CustomSongData.Id) return true;
                var texture = CustomSongData.GetCoverTexture();
                if (texture == null) return true;
                __result = UniTask.FromResult(texture);
                Log.LogInfo("album art replaced with NF cover");
                return false;
            }
            catch (Exception ex)
            {
                Log.LogWarning("album art prefix failed: " + ex.Message);
                return true;
            }
        }

        private static bool LoadAlbumArtByIdPrefix(string id, ref UniTask<Texture2D> __result)
        {
            try
            {
                if (id != CustomSongData.Id) return true;
                var texture = CustomSongData.GetCoverTexture();
                if (texture == null) return true;
                __result = UniTask.FromResult(texture);
                Log.LogInfo("album art by id replaced with NF cover");
                return false;
            }
            catch (Exception ex)
            {
                Log.LogWarning("album art by id prefix failed: " + ex.Message);
                return true;
            }
        }

        private static void PatchLibrary(Harmony harmony)
        {
            foreach (var name in new[] { "OpenCurrentSongView", "UpdateRightHandColumnState" })
            {
                try
                {
                    MethodInfo method = null;
                    foreach (var candidate in typeof(MusicLibrary).GetMethods(BindingFlags.Instance |
                             BindingFlags.Public | BindingFlags.NonPublic))
                    {
                        if (candidate.Name == name) { method = candidate; break; }
                    }
                    if (method == null) { Log.LogWarning(name + " not found on MusicLibrary"); continue; }
                    var postfix = typeof(CoverFix).GetMethod(nameof(LibraryPostfix),
                        BindingFlags.Static | BindingFlags.NonPublic);
                    harmony.Patch(method, postfix: new HarmonyMethod(postfix));
                    Log.LogInfo("patched MusicLibrary." + name);
                }
                catch (Exception ex) { Log.LogWarning("patch " + name + " failed: " + ex.Message); }
            }
        }

        private static void LibraryPostfix(MusicLibrary __instance)
        {
            try
            {
                if (__instance == null || !CustomSongData.CoverReady) return;
                if (!IsOurs(__instance)) return;
                var texture = CustomSongData.GetCoverTexture();
                if (texture == null) return;
                var target = FindTarget(__instance);
                if (target == null)
                {
                    HideOverlay();
                    LogNativeOnce(__instance);
                    return;
                }
                ApplyTo(target, texture);
                EnsureOverlay(target, texture);
            }
            catch (Exception ex) { Log.LogWarning("library postfix failed: " + ex.Message); }
        }

        private static void PatchSdfSetter(Harmony harmony)
        {
            try
            {
                var property = typeof(SDF).GetProperty("texture",
                    BindingFlags.Public | BindingFlags.Instance);
                var setter = property == null ? null : property.GetSetMethod(true);
                if (setter == null) { Log.LogWarning("SDF.texture setter not found"); return; }
                var postfix = typeof(CoverFix).GetMethod(nameof(SdfTexturePostfix),
                    BindingFlags.Static | BindingFlags.NonPublic);
                harmony.Patch(setter, postfix: new HarmonyMethod(postfix));
                Log.LogInfo("patched SDF.texture");
            }
            catch (Exception ex) { Log.LogWarning("patch SDF.texture failed: " + ex.Message); }
        }

        /// <summary>The game sets the default texture after selection. Put ours back.</summary>
        private static void SdfTexturePostfix(SDF __instance)
        {
            try
            {
                if (_setting || __instance == null || !__instance.gameObject.activeInHierarchy) return;
                if (!IsOurs(FindLibrary())) return;
                if (!IsCoverObject(__instance)) return;
                if (!ShouldForce(__instance)) return;
                var texture = CustomSongData.GetCoverTexture();
                if (texture != null) ApplyTo(__instance, texture);
            }
            catch { }
        }

        internal static MusicLibrary FindLibrary()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MusicLibrary>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var library = obj?.TryCast<MusicLibrary>();
                    if (library == null || library.gameObject == null) continue;
                    if (!library.gameObject.activeInHierarchy) continue;
                    if (library._albumCover == null) continue;
                    return library;
                }
            }
            catch { }
            return null;
        }

        internal static bool IsOurs(MusicLibrary library)
        {
            try
            {
                var entry = library == null ? null : library._selectedEntry;
                if (entry != null) return entry.Id == CustomSongData.Id;
                return MusicLibrary._selectedSongId == CustomSongData.Id;
            }
            catch { return false; }
        }

        internal static Graphic FindTarget(MusicLibrary library)
        {
            if (_target != null && _target.gameObject != null &&
                _target.gameObject.activeInHierarchy && _target.canvas != null &&
                Time.unscaledTime - _targetAt < 2f &&
                LooksLikeCard(ScreenRect(_target.rectTransform)))
                return _target;

            // A missing target is normal: the card can be drawn by a 3D TV
            // renderer, not by a UI Graphic. Do not scan every frame.
            if (_target == null && Time.unscaledTime < _scanAt) return null;
            _scanAt = Time.unscaledTime + 2f;

            Graphic best = null;
            var bestScore = float.MinValue;
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Graphic>());
                if (all != null)
                {
                    foreach (var obj in all)
                    {
                        var graphic = obj?.TryCast<Graphic>();
                        if (graphic == null || graphic.gameObject == null) continue;
                        if (!graphic.gameObject.activeInHierarchy || graphic.canvas == null) continue;
                        var path = PathOf(graphic.transform);
                        if (path.Contains("NF_CoverArt")) continue;
                        if (path.Contains("Leaderboard") || path.Contains("Background")) continue;
                        if (!path.Contains("Album") && !path.Contains("Cover")) continue;

                        var rect = ScreenRect(graphic.rectTransform);
                        if (!LooksLikeCard(rect)) continue;

                        var score = Mathf.Abs(rect.width) * Mathf.Abs(rect.height) / 100f;
                        if (graphic is SDF) score += 1000f;
                        if (score > bestScore) { bestScore = score; best = graphic; }
                    }
                }
            }
            catch (Exception ex) { Log.LogWarning("cover scan failed: " + ex.Message); }

            if (best == null)
            {
                try
                {
                    var cover = library == null ? null : library._albumCover;
                    if (cover != null && cover.gameObject.activeInHierarchy &&
                        LooksLikeCard(ScreenRect(cover.rectTransform))) best = cover;
                }
                catch { }
            }
            _target = best;
            _targetAt = Time.unscaledTime;
            return best;
        }

        /// <summary>True only for a large card on the right side of the menu.</summary>
        private static bool LooksLikeCard(Rect rect)
        {
            var xMin = Mathf.Min(rect.xMin, rect.xMax);
            var yMin = Mathf.Min(rect.yMin, rect.yMax);
            var width = Mathf.Abs(rect.width);
            var height = Mathf.Abs(rect.height);
            if (width < 200f || height < 200f) return false;
            if (xMin < Screen.width * 0.35f) return false;
            if (yMin < Screen.height * 0.30f) return false;
            var aspect = width / height;
            return aspect >= 0.8f && aspect <= 1.4f;
        }

        /// <summary>
        /// Only replace a cover texture that is missing or is the Stage Tour
        /// default. A texture with any other name is left alone, because the
        /// native chart art may already be the correct NF cover.
        /// </summary>
        private static bool ShouldForce(Graphic graphic)
        {
            try
            {
                var texture = graphic.mainTexture;
                if (texture == null) return true;
                var name = texture.name ?? "";
                if (name.IndexOf("nf_thesearch", StringComparison.OrdinalIgnoreCase) >= 0) return false;
                if (name.IndexOf("stage", StringComparison.OrdinalIgnoreCase) >= 0) return true;
                if (name.IndexOf("default", StringComparison.OrdinalIgnoreCase) >= 0) return true;
                return false;
            }
            catch { return false; }
        }

        /// <summary>Logs the texture that the native card already uses, once.</summary>
        internal static void LogNativeOnce(MusicLibrary library)
        {
            if (_nativeLogged) return;
            _nativeLogged = true;
            try
            {
                var cover = library == null ? null : library._albumCover;
                var texture = cover == null ? null : cover.mainTexture;
                Log.LogInfo("cover native AlbumCover texture=" + TexName(texture) +
                            (cover == null ? " (no AlbumCover)" : " size=" + Mathf.Abs(ScreenRect(cover.rectTransform).width).ToString("0") +
                             "x" + Mathf.Abs(ScreenRect(cover.rectTransform).height).ToString("0")));
            }
            catch (Exception ex) { Log.LogWarning("native cover log failed: " + ex.Message); }
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Renderer>());
                if (all == null) return;
                var shown = 0;
                foreach (var obj in all)
                {
                    var renderer = obj?.TryCast<Renderer>();
                    if (renderer == null || renderer.gameObject == null) continue;
                    if (!renderer.gameObject.activeInHierarchy) continue;
                    var material = renderer.sharedMaterial;
                    var texture = material == null ? null : material.mainTexture;
                    if (texture == null) continue;
                    var name = texture.name ?? "";
                    var path = PathOf(renderer.transform);
                    if (name.IndexOf("search", StringComparison.OrdinalIgnoreCase) < 0 &&
                        name.IndexOf("cover", StringComparison.OrdinalIgnoreCase) < 0 &&
                        name.IndexOf("album", StringComparison.OrdinalIgnoreCase) < 0 &&
                        path.IndexOf("TV", StringComparison.OrdinalIgnoreCase) < 0) continue;
                    Log.LogInfo("cover native renderer " + path + " tex=" + TexName(texture));
                    if (++shown >= 6) break;
                }
            }
            catch { }
        }

        internal static void ApplyTo(Graphic graphic, Texture2D texture)
        {
            if (graphic == null || texture == null || _setting) return;
            if (!ShouldForce(graphic)) return;
            _setting = true;
            _target = graphic;
            try
            {
                if (graphic is SDF sdf)
                {
                    if (sdf.texture != texture) sdf.texture = texture;
                    try
                    {
                        var config = sdf.config;
                        if (config != null && !config.enableTexture)
                        {
                            config.enableTexture = true;
                            Log.LogInfo("enabled texture on the cover SDF config");
                        }
                    }
                    catch { }
                }
                else if (graphic is RawImage raw)
                {
                    if (raw.texture != texture) raw.texture = texture;
                }
                else if (graphic is Image image)
                {
                    image.sprite = GetSprite(texture);
                }

                //The cover may use any texture property name. Set the common ones
                //on the per-renderer material only, so other UI is not touched.
                try
                {
                    var material = graphic.materialForRendering;
                    if (material != null)
                    {
                        material.mainTexture = texture;
                        foreach (var name in new[] { "_MainTex", "_BaseMap", "_BaseColorMap",
                                                     "_Texture", "_Tex", "_SDFTex",
                                                     "_SDFTexture", "_Atlas", "_AtlasTex" })
                        {
                            if (material.HasProperty(name)) material.SetTexture(name, texture);
                        }
                    }
                }
                catch { }

                try
                {
                    var renderer = graphic.canvasRenderer;
                    if (renderer != null) renderer.SetTexture(texture);
                }
                catch { }

                graphic.SetMaterialDirty();
                graphic.SetVerticesDirty();
            }
            finally { _setting = false; }
        }

        private static Sprite GetSprite(Texture2D texture)
        {
            if (_sprite != null && _spriteSource == texture) return _sprite;
            _spriteSource = texture;
            _sprite = Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height),
                new Vector2(0.5f, 0.5f));
            return _sprite;
        }

        internal static void EnsureOverlay(Graphic target, Texture2D texture)
        {
            if (target == null || texture == null) { HideOverlay(); return; }
            var card = ScreenRect(target.rectTransform);
            if (!LooksLikeCard(card)) { HideOverlay(); return; }
            try
            {
                if (_overlay == null)
                {
                    _overlay = new GameObject("NF_CoverArt");
                    _overlay.hideFlags = HideFlags.HideAndDontSave;
                    _overlay.AddComponent<RectTransform>();
                    var raw = _overlay.AddComponent<RawImage>();
                    raw.raycastTarget = false;
                    raw.texture = texture;
                    var group = _overlay.AddComponent<CanvasGroup>();
                    group.blocksRaycasts = false;
                    group.interactable = false;
                    var layout = _overlay.AddComponent<LayoutElement>();
                    layout.ignoreLayout = true;
                    _overlayReady = true;
                    Log.LogInfo("cover overlay created at " + card.width.ToString("0") + "x" + card.height.ToString("0"));
                }

                // Parent the overlay to the canvas root, not to the card. The
                // card uses FlexLayout, which can move a child out of place.
                var canvas = target.canvas;
                if (canvas == null) { HideOverlay(); return; }
                var canvasRect = canvas.transform as RectTransform;
                if (canvasRect == null) { HideOverlay(); return; }
                var camera = canvas.renderMode != RenderMode.ScreenSpaceOverlay ? canvas.worldCamera : null;
                if (!RectTransformUtility.ScreenPointToLocalPointInRectangle(canvasRect,
                        new Vector2(card.xMin, card.yMin), camera, out var bottomLeft) ||
                    !RectTransformUtility.ScreenPointToLocalPointInRectangle(canvasRect,
                        new Vector2(card.xMax, card.yMax), camera, out var topRight))
                {
                    HideOverlay();
                    return;
                }

                var rect = _overlay.GetComponent<RectTransform>();
                if (rect.parent != canvas.transform) rect.SetParent(canvas.transform, false);
                rect.anchorMin = new Vector2(0.5f, 0.5f);
                rect.anchorMax = new Vector2(0.5f, 0.5f);
                rect.pivot = new Vector2(0.5f, 0.5f);
                rect.anchoredPosition = (bottomLeft + topRight) * 0.5f;
                rect.sizeDelta = new Vector2(Mathf.Abs(topRight.x - bottomLeft.x) - 12f,
                                             Mathf.Abs(topRight.y - bottomLeft.y) - 12f);
                rect.localScale = Vector3.one;
                rect.localRotation = Quaternion.identity;
                _overlay.transform.SetAsLastSibling();

                var image = _overlay.GetComponent<RawImage>();
                if (image != null && image.texture != texture) image.texture = texture;
                if (!_overlay.activeSelf) _overlay.SetActive(true);
            }
            catch (Exception ex)
            {
                HideOverlay();
                if (_overlayReady) { _overlayReady = false; Log.LogWarning("cover overlay failed: " + ex.Message); }
            }
        }

        internal static void HideOverlay()
        {
            try { if (_overlay != null && _overlay.activeSelf) _overlay.SetActive(false); }
            catch { }
        }

        internal static bool IsCoverObject(SDF sdf)
        {
            if (sdf == null) return false;
            try
            {
                if (_target != null && sdf.GetInstanceID() == _target.GetInstanceID()) return true;
                return PathOf(sdf.transform).Contains("AlbumCover");
            }
            catch { return false; }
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

        internal static Rect ScreenRect(RectTransform rect)
        {
            try
            {
                var corners = new Vector3[4];
                rect.GetWorldCorners(corners);
                var canvas = rect.GetComponentInParent<Canvas>();
                var camera = canvas != null && canvas.renderMode != RenderMode.ScreenSpaceOverlay
                    ? canvas.worldCamera : null;
                var bottomLeft = RectTransformUtility.WorldToScreenPoint(camera, corners[0]);
                var topRight = RectTransformUtility.WorldToScreenPoint(camera, corners[2]);
                return new Rect(bottomLeft.x, bottomLeft.y,
                    topRight.x - bottomLeft.x, topRight.y - bottomLeft.y);
            }
            catch { return new Rect(0, 0, 0, 0); }
        }

        internal static string TexName(Texture texture)
        {
            if (texture == null) return "null";
            try { return (texture.name ?? "?") + " " + texture.width + "x" + texture.height; }
            catch { return "?"; }
        }

        internal static void Dump(Graphic target, MusicLibrary library)
        {
            try
            {
                var rect = ScreenRect(target.rectTransform);
                Log.LogInfo("cover target " + PathOf(target.transform) +
                            " type=" + target.GetType().Name +
                            " rect=" + rect.x.ToString("0") + "," + rect.y.ToString("0") + " " +
                            rect.width.ToString("0") + "x" + rect.height.ToString("0") +
                            " tex=" + TexName(target.mainTexture));
                if (library != null)
                    Log.LogInfo("default cover=" + TexName(library._defaultAlbumCover) +
                                " selected=" + MusicLibrary._selectedSongId);
                try
                {
                    var material = target.materialForRendering;
                    Log.LogInfo("cover material=" + (material == null || material.shader == null
                        ? "null" : material.shader.name));
                    if (material != null)
                    {
                        foreach (var name in new[] { "_MainTex", "_BaseMap", "_Texture", "_Tex",
                                                     "_SDFTex", "_SDFTexture", "_Atlas" })
                        {
                            if (material.HasProperty(name))
                                Log.LogInfo("cover prop " + name + "=" + TexName(material.GetTexture(name)));
                        }
                    }
                }
                catch { }
            }
            catch (Exception ex) { Log.LogWarning("cover dump failed: " + ex.Message); }
        }

        internal static void DumpCandidates()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Graphic>());
                if (all == null) return;
                var shown = 0;
                foreach (var obj in all)
                {
                    var graphic = obj?.TryCast<Graphic>();
                    if (graphic == null || graphic.gameObject == null) continue;
                    if (!graphic.gameObject.activeInHierarchy || graphic.canvas == null) continue;
                    var path = PathOf(graphic.transform);
                    if (path.Contains("NF_CoverArt")) continue;
                    if (!path.Contains("Album") && !path.Contains("Cover") &&
                        !path.Contains("SongDetails")) continue;
                    var rect = ScreenRect(graphic.rectTransform);
                    if (rect.width * rect.height < 20000) continue;
                    Log.LogInfo("cover candidate " + path + " type=" + graphic.GetType().Name +
                                " rect=" + rect.x.ToString("0") + "," + rect.y.ToString("0") + " " +
                                rect.width.ToString("0") + "x" + rect.height.ToString("0") +
                                " tex=" + TexName(graphic.mainTexture));
                    if (++shown >= 12) break;
                }
            }
            catch { }
        }
    }

    /// <summary>Keeps the selected cover correct and logs what object draws it.</summary>
    public class CoverFixBehaviour : MonoBehaviour
    {
        public CoverFixBehaviour(IntPtr ptr) : base(ptr) { }

        private float _next;
        private int _logs;
        private int _candidates;

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 0.25f;
            try
            {
                var library = CoverFix.FindLibrary();
                if (library == null || !CoverFix.IsOurs(library))
                {
                    CoverFix.HideOverlay();
                    return;
                }
                var texture = CustomSongData.GetCoverTexture();
                if (texture == null) return;
                var target = CoverFix.FindTarget(library);
                if (target == null)
                {
                    CoverFix.HideOverlay();
                    CoverFix.LogNativeOnce(library);
                    return;
                }
                CoverFix.ApplyTo(target, texture);
                CoverFix.EnsureOverlay(target, texture);
                if (_logs < 6 && Time.unscaledTime > 3f)
                {
                    _logs++;
                    CoverFix.Dump(target, library);
                }
                if (_candidates < 2 && Time.unscaledTime > 4f)
                {
                    _candidates++;
                    CoverFix.DumpCandidates();
                }
            }
            catch (Exception ex)
            {
                if (_logs < 3)
                {
                    _logs++;
                    CoverFix.Log.LogWarning("cover update failed: " + ex.Message);
                }
            }
        }
    }
}
