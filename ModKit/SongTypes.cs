using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Logging;
using RebirthClient.Common;
using RebirthClient.Common.Song;
using RebirthClient.Menu.MusicLibrary;
using RebirthCommon.Song;
using UnityEngine;

namespace StageTourModKit
{
    /// <summary>Writes the shape of the song data types, to plan a new song entry.</summary>
    public class SongTypesProbe : MonoBehaviour
    {
        public SongTypesProbe(IntPtr ptr) : base(ptr) { }

        private static readonly ManualLogSource Log = BepInEx.Logging.Logger.CreateLogSource("types");
        private float _next;
        private bool _done;

        private unsafe void Update()
        {
            if (_done || Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 3f;

            try
            {
                var manager = GlobalVariables.Songs;
                var cache = manager?.Cache;
                if (cache == null) return;
                _done = true;

                var text = new StringBuilder();
                DumpType(text, typeof(SongEntry));
                DumpType(text, typeof(SongInfo));
                DumpType(text, typeof(ChartInfo));
                DumpType(text, typeof(SongNode));
                DumpType(text, typeof(SongContainer));
                DumpType(text, typeof(SongManager));

                text.AppendLine("== node ctor");
                foreach (var c in typeof(SongNode).GetConstructors(BindingFlags.Public | BindingFlags.Instance))
                {
                    var names = new List<string>();
                    foreach (var p in c.GetParameters())
                    {
                        names.Add(p.Name + ":" + p.ParameterType.FullName);
                        DumpStructFields(text, p.ParameterType);
                    }
                    text.AppendLine("  .ctor(" + string.Join(" | ", names) + ")");
                }

                var node = manager.GetSongNode("calibration_track");

                text.AppendLine("== metadata test");
                try
                {
                    var metaType = node._audio.GetType();
                    text.AppendLine("audio meta type: " + metaType.FullName);
                    foreach (var p in metaType.GetProperties(BindingFlags.Public | BindingFlags.Instance))
                        text.AppendLine("  prop " + p.PropertyType.Name + " " + p.Name + (p.CanWrite ? " set" : ""));
                    foreach (var f in metaType.GetFields(BindingFlags.Public | BindingFlags.Instance))
                        text.AppendLine("  field " + f.FieldType.Name + " " + f.Name);

                    var md = node._audio;
                    md.Position = 1000000000L;
                    md.CipherLength = 32000000;
                    node._audio = md;
                    text.AppendLine("  write test: position=" + node._audio.Position + " len=" + node._audio.CipherLength);
                    node._audio = md;
                    md.Position = 696320;
                    md.CipherLength = 648080;
                    node._audio = md;
                }
                catch (Exception ex) { text.AppendLine("  metadata test failed: " + ex); }

                try
                {
                    foreach (var id in new[] { "calibration_track", "muse_starlight" })
                    {
                        var n = manager.GetSongNode(id);
                        if (n == null) continue;
                        var dir = Path.Combine(Paths.GameRootPath, "Mods", "dump");
                        File.WriteAllBytes(Path.Combine(dir, id + "_hash_chart.bin"), HashBytes(n._chart.Hash));
                        File.WriteAllBytes(Path.Combine(dir, id + "_hash_audio.bin"), HashBytes(n._audio.Hash));
                        File.WriteAllBytes(Path.Combine(dir, id + "_idhash.bin"), HashBytes(n._idHash));
                        if (n._assetLength > 0 && n._assetLength < 64 * 1024 * 1024)
                        {
                            var art = new byte[n._assetLength];
                            System.Runtime.InteropServices.Marshal.Copy((IntPtr)n._assetPtr, art, 0, art.Length);
                            File.WriteAllBytes(Path.Combine(dir, id + "_asset.bin"), art);
                        }
                        text.AppendLine("dumped " + id + " asset=" + n._assetLength);
                    }
                }
                catch (Exception ex) { text.AppendLine("meta file dump failed: " + ex.Message); }

                try
                {
                    var dir = Path.Combine(Paths.GameRootPath, "Mods", "dump");
                    var artDir = Path.Combine(dir, "assets");
                    Directory.CreateDirectory(artDir);
                    using var writer = new StreamWriter(Path.Combine(dir, "idhashes.txt"));
                    foreach (var id in cache.SongsByID.Keys)
                    {
                        var n = manager.GetSongNode(id);
                        if (n == null) continue;
                        writer.WriteLine(id + " " + Convert.ToHexString(HashBytes(n._idHash)));
                        try
                        {
                            if (n._assetLength > 0 && n._assetPtr != null)
                            {
                                var art = new byte[n._assetLength];
                                System.Runtime.InteropServices.Marshal.Copy((IntPtr)n._assetPtr, art, 0, art.Length);
                                File.WriteAllBytes(Path.Combine(artDir, id + ".png"), art);
                            }
                        }
                        catch { }
                    }
                    text.AppendLine("id hashes dumped");
                }
                catch (Exception ex) { text.AppendLine("id hash dump failed: " + ex.Message); }

                text.AppendLine("== runtime");
                text.AppendLine("songsbyid type: " + (cache.SongsByID == null ? "null" : cache.SongsByID.GetType().FullName));

                if (node != null)
                {
                    text.AppendLine("calibration node: id=" + node.Id + " chart=" + node._chart.Position +
                                    " len=" + node._chart.CipherLength + " audio=" + node._audio.Position +
                                    " len=" + node._audio.CipherLength);
                    DumpValue(text, "chart meta", node._chart);
                    DumpValue(text, "audio meta", node._audio);
                    text.AppendLine("asset ptr=" + (IntPtr)node._assetPtr + " len=" + node._assetLength +
                                    " stream=" + (IntPtr)node._nativeFileStream);
                    DumpValue(text, "id hash", node._idHash);
                }

                var entry = cache.SongsByID != null && cache.SongsByID.ContainsKey("calibration_track")
                    ? cache.SongsByID["calibration_track"] : null;
                if (entry != null)
                {
                    text.AppendLine("calibration entry: id=" + entry.Id + " name=" + entry.Song.Name +
                                    " hidden=" + entry.Chart.Hidden);
                }

                File.WriteAllText(Path.Combine(Paths.GameRootPath, "Mods", "songtypes.txt"), text.ToString());
                Log.LogInfo("song type dump written");
            }
            catch (Exception ex)
            {
                _done = true;
                Log.LogWarning("type dump failed: " + ex.Message);
            }
        }

        private static unsafe byte[] HashBytes(RebirthCommon.IO.Native.NativeArray<byte> hash)
        {
            var span = hash.NativeSpan;
            var bytes = new byte[span.Length];
            for (var i = 0; i < bytes.Length; i++) bytes[i] = span.Ptr[i];
            return bytes;
        }

        private static void DumpStructFields(StringBuilder text, Type type)
        {
            text.AppendLine("  type " + type.FullName + " fields:");
            foreach (var f in type.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance))
                text.AppendLine("    " + f.FieldType.Name + " " + f.Name);
        }

        private static void DumpValue(StringBuilder text, string label, object value)
        {
            if (value == null) { text.AppendLine(label + " = null"); return; }
            var type = value.GetType();
            text.AppendLine(label + " (" + type.FullName + "):");
            foreach (var f in type.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance))
            {
                try { text.AppendLine("  " + f.Name + " = " + f.GetValue(value)); }
                catch (Exception ex) { text.AppendLine("  " + f.Name + " = ? (" + ex.Message + ")"); }
            }
            foreach (var p in type.GetProperties(BindingFlags.Public | BindingFlags.Instance))
            {
                try { text.AppendLine("  prop " + p.Name + " = " + p.GetValue(value) + (p.CanWrite ? " (set)" : "")); }
                catch { }
            }
        }

        private static void DumpType(StringBuilder text, Type type)
        {
            text.AppendLine("== " + type.FullName);
            text.AppendLine("constructors:");
            foreach (var c in type.GetConstructors(BindingFlags.Public | BindingFlags.Instance))
            {
                var names = new List<string>();
                foreach (var p in c.GetParameters()) names.Add(p.ParameterType.Name + " " + p.Name);
                text.AppendLine("  .ctor(" + string.Join(", ", names) + ")");
            }
            text.AppendLine("properties:");
            foreach (var p in type.GetProperties(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
                text.AppendLine("  " + p.PropertyType.Name + " " + p.Name + (p.CanWrite ? " {get;set;}" : " {get;}"));
            text.AppendLine("fields:");
            foreach (var f in type.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.DeclaredOnly))
                text.AppendLine("  " + f.FieldType.Name + " " + f.Name);
            text.AppendLine("methods:");
            foreach (var m in type.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly))
            {
                var names = new List<string>();
                foreach (var p in m.GetParameters()) names.Add(p.ParameterType.Name);
                text.AppendLine("  " + m.ReturnType.Name + " " + m.Name + "(" + string.Join(", ", names) + ")");
            }
        }
    }
}
