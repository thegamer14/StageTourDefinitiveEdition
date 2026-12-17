using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using BepInEx;
using BepInEx.Logging;
using Cysharp.Threading.Tasks;
using HarmonyLib;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using Il2CppInterop.Runtime.Injection;
using RebirthClient.Common;
using RebirthClient.Common.Loading;
using RebirthClient.Common.Audio;
using RebirthClient.Common.Playback;
using RebirthClient.Common.Song;
using RebirthClient.Menu;
using RebirthCommon.IO.Native;
using RebirthCommon.Parsing;
using RebirthCommon.Song;
using RebirthCommon.Song.Cache;
using Song.Cache;
using System.Collections.Generic;
using RebirthClient.Menu.MainMenu;
using EliteSDF;
using RebirthClient.Menu.MusicLibrary;
using UnityEngine.UI;
using UnityEngine;

namespace StageTourModKit
{
    /// <summary>
    /// Data for the custom song. The Search replaces the unused tutorial row
    /// that has no notes. Its node reads the appended chart and custom bank
    /// through the hooks in PlainPac.
    /// </summary>
    public static class CustomSongData
    {
        public const string Id = PlainPac.HostId;
        public const string HostId = PlainPac.HostId;
        public static readonly string DumpDir = Path.Combine(Paths.GameRootPath, "Mods", "dump");
        public static string StsgPath = Path.Combine(DumpDir, "search_game.stsg");
        // The host row owns (2970705920, 1321904). The native audio loader
        // accepts only the song's own pair, so the bank fits that exact slot
        // and the fresh hook serves this file at that position.
        public const long AudioPosition = 2970705920L;
        public static readonly string BankPath = Path.Combine(DumpDir, "nf_bank_host.fsb");
        public static int BankLength => File.Exists(BankPath) ? (int)new FileInfo(BankPath).Length : 0;
        public static readonly string CoverPath = Path.Combine(DumpDir, "thesearch_cover.png");

        public static byte[] Stsg;
        public static byte[] ChartHash;
        public static byte[] BankHash;
        public static NativeSpan<byte> ChartSpan;
        public static Chart InnerChart;

        public static bool CoverStarted;
        public static volatile bool CoverReady;

        public static bool IsLoaded => _loaded;
        public static volatile bool Ready;

        /// <summary>Decodes the indexed PNG into a texture for the menu cover.</summary>
        public static void StartCover()
        {
            if (CoverStarted) return;
            CoverStarted = true;
            try
            {
                if (!File.Exists(CoverPath)) return;
                var rgba = DecodePng(File.ReadAllBytes(CoverPath), out var width, out var height);
                var colors = new Il2CppStructArray<Color32>(width * height);
                // PNG rows go from top to bottom. SetPixels32 expects the first
                // row at the bottom, so copy the rows in reverse order.
                for (var y = 0; y < height; y++)
                {
                    var source = y * width;
                    var target = (height - 1 - y) * width;
                    for (var x = 0; x < width; x++)
                    {
                        var at = (source + x) * 4;
                        colors[target + x] = new Color32(rgba[at], rgba[at + 1],
                            rgba[at + 2], rgba[at + 3]);
                    }
                }

                var texture = new Texture2D(width, height, TextureFormat.RGBA32, false);
                texture.name = "nf_thesearch_cover";
                texture.wrapMode = TextureWrapMode.Clamp;
                texture.SetPixels32(colors);
                texture.Apply(false, false);
                CoverTexture = texture;
                CoverReady = true;
                _logger.LogInfo("cover texture ready: " + width + "x" + height);
            }
            catch (Exception ex) { _logger.LogWarning("cover decode failed: " + ex.Message); }
        }

        internal static byte[] DecodePng(byte[] png, out int width, out int height)
        {
            width = 0;
            height = 0;
            if (png.Length < 33 || png[0] != 0x89 || png[1] != 0x50 || png[2] != 0x4E || png[3] != 0x47)
                throw new InvalidDataException("not a PNG");

            var pos = 8;
            var depth = 0;
            var color = 0;
            byte[] palette = null;
            byte[] transparency = null;
            using var idat = new MemoryStream();

            while (pos + 8 <= png.Length)
            {
                var length = ReadBe32(png, pos);
                var type = Encoding.ASCII.GetString(png, pos + 4, 4);
                pos += 8;
                if (length < 0 || pos + length > png.Length) break;

                if (type == "IHDR")
                {
                    width = ReadBe32(png, pos);
                    height = ReadBe32(png, pos + 4);
                    depth = png[pos + 8];
                    color = png[pos + 9];
                    if (png[pos + 12] != 0) throw new InvalidDataException("interlaced PNG");
                }
                else if (type == "PLTE")
                {
                    palette = new byte[length];
                    Array.Copy(png, pos, palette, 0, length);
                }
                else if (type == "tRNS")
                {
                    transparency = new byte[length];
                    Array.Copy(png, pos, transparency, 0, length);
                }
                else if (type == "IDAT") idat.Write(png, pos, length);
                else if (type == "IEND") break;

                pos += length + 4;
            }

            if (width <= 0 || height <= 0 || depth != 8) throw new InvalidDataException("bad PNG header");
            var bpp = color == 3 ? 1 : color == 2 ? 3 : color == 6 ? 4 : 0;
            if (bpp == 0) throw new InvalidDataException("unsupported PNG color type " + color);

            idat.Position = 0;
            using var zlib = new System.IO.Compression.ZLibStream(idat,
                System.IO.Compression.CompressionMode.Decompress);
            var stride = width * bpp;
            var raw = new byte[height * (stride + 1)];
            var read = 0;
            while (read < raw.Length)
            {
                var n = zlib.Read(raw, read, raw.Length - read);
                if (n <= 0) break;
                read += n;
            }
            if (read < raw.Length) throw new InvalidDataException("short PNG data");

            var previous = new byte[stride];
            var current = new byte[stride];
            var rgba = new byte[width * height * 4];
            var source = 0;
            var target = 0;
            for (var y = 0; y < height; y++)
            {
                var filter = raw[source++];
                Array.Copy(raw, source, current, 0, stride);
                source += stride;

                for (var i = 0; i < stride; i++)
                {
                    int left = i >= bpp ? current[i - bpp] : 0;
                    int up = previous[i];
                    int upLeft = i >= bpp ? previous[i - bpp] : 0;
                    int value = current[i];
                    switch (filter)
                    {
                        case 1: value += left; break;
                        case 2: value += up; break;
                        case 3: value += (left + up) / 2; break;
                        case 4: value += Paeth(left, up, upLeft); break;
                    }
                    current[i] = (byte)value;
                }

                for (var x = 0; x < width; x++)
                {
                    if (color == 3)
                    {
                        var index = current[x];
                        if (palette == null || index * 3 + 2 >= palette.Length)
                            throw new InvalidDataException("bad PNG palette");
                        rgba[target++] = palette[index * 3];
                        rgba[target++] = palette[index * 3 + 1];
                        rgba[target++] = palette[index * 3 + 2];
                        rgba[target++] = transparency != null && index < transparency.Length
                            ? transparency[index] : (byte)255;
                    }
                    else
                    {
                        var at = x * bpp;
                        rgba[target++] = current[at];
                        rgba[target++] = current[at + 1];
                        rgba[target++] = current[at + 2];
                        rgba[target++] = bpp == 4 ? current[at + 3] : (byte)255;
                    }
                }

                var swap = previous;
                previous = current;
                current = swap;
            }

            return rgba;
        }

        private static int ReadBe32(byte[] data, int at) =>
            (data[at] << 24) | (data[at + 1] << 16) | (data[at + 2] << 8) | data[at + 3];

        private static int Paeth(int a, int b, int c)
        {
            var p = a + b - c;
            var pa = Math.Abs(p - a);
            var pb = Math.Abs(p - b);
            var pc = Math.Abs(p - c);
            return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
        }


        private static bool _loaded;
        private static bool _failed;
        private static IntPtr _chartBuffer;

        /// <summary>Loads the files and prepares the chart buffer. No native chart yet.</summary>
        public static unsafe bool EnsureMetadata()
        {
            if (_loaded) return true;
            if (_failed) return false;
            try
            {
                if (!File.Exists(StsgPath) || !File.Exists(BankPath))
                {
                    _failed = true;
                    return false;
                }

                Stsg = File.ReadAllBytes(StsgPath);
                var chartOff = BitConverter.ToInt64(Stsg, 24);
                var chartLen = BitConverter.ToInt64(Stsg, 32);
                if (chartOff < 0 || chartLen <= 0 || chartOff + chartLen > Stsg.Length)
                {
                    _failed = true;
                    return false;
                }

                var chart = new byte[chartLen];
                Array.Copy(Stsg, chartOff, chart, 0, chart.Length);

                _chartBuffer = System.Runtime.InteropServices.Marshal.AllocHGlobal(chart.Length);
                System.Runtime.InteropServices.Marshal.Copy(chart, 0, _chartBuffer, chart.Length);
                ChartSpan = new NativeSpan<byte> { Ptr = (byte*)_chartBuffer, Length = chart.Length };
                ChartHash = Hash(Stsg);
                // LoadAudioFile ignores the bank hash (tested), so keep a fixed
                // value only for code that still reads the field.
                BankHash = Convert.FromHexString("73E016154D895D96ACA2D12FA9E72C5F");

                _loaded = true;
                return true;
            }
            catch (Exception ex)
            {
                _failed = true;
                BepInEx.Logging.Logger.CreateLogSource("custom").LogError("custom data load failed: " + ex);
                return false;
            }
        }



        private static bool _entryCreated;

        /// <summary>Adds the new song entry to the cache, the list and the node table.</summary>
        public static bool EnsureEntry()
        {
            if (_entryCreated) return true;
            try
            {
                var manager = GlobalVariables.Songs;
                var cache = manager?.Cache;
                var songs = cache?.SongsByID;
                if (songs == null) return false;
                if (!EnsureMetadata()) return false;
                if (!songs.ContainsKey(Id))
                {
                    _logger.LogWarning("host song entry not found: " + Id);
                    return false;
                }

                var entry = songs[Id];
                SongEntry template = null;
                try
                {
                    if (songs.ContainsKey("muse_starlight")) template = songs["muse_starlight"];
                }
                catch { }
                if (template != null)
                {
                    // The Search chart has all four instruments. Use the
                    // normal song data so Quickplay offers them.
                    try { entry._difficulties = template._difficulties; }
                    catch (Exception ex) { _logger.LogWarning("difficulty copy failed: " + ex.Message); }
                    try { entry._settings = template._settings; }
                    catch (Exception ex) { _logger.LogWarning("settings copy failed: " + ex.Message); }
                }

                ApplyMetadata(entry);
                AddToContainer(cache);
                _entryCreated = true;
                _logger.LogInfo("The Search placed on " + Id + " (" + songs.Count + " songs)");
                return true;
            }
            catch (Exception ex)
            {
                _logger.LogWarning("new song entry failed: " + ex);
                return false;
            }
        }


        /// <summary>Adds the custom song to a song container and its title section.</summary>
        public static void AddToContainer(SongContainer container)
        {
            try
            {
                var songs = container?.SongsByID;
                if (songs == null) return;

                SongEntry entry = null;
                if (songs.ContainsKey(Id)) entry = songs[Id];
                else
                {
                    var global = GlobalVariables.Songs?.Cache?.SongsByID;
                    if (global != null && global.ContainsKey(Id)) entry = global[Id];
                    if (entry != null) songs[Id] = entry;
                }
                if (entry == null) return;

                var list = container._songList;
                if (list != null)
                {
                    foreach (var item in list) if (item != null && item.Id == Id) return;
                }

                var grown = new Il2CppReferenceArray<SongEntry>((list == null ? 0 : list.Length) + 1);
                if (list != null)
                    for (var i = 0; i < list.Length; i++) grown[i] = list[i];
                grown[grown.Length - 1] = entry;
                container._songList = grown;

                var sections = container._titleSections;
                var key = "The Search";
                if (key.StartsWith("The ", StringComparison.OrdinalIgnoreCase)) key = key.Substring(4);
                var letter = key.Substring(0, 1).ToUpperInvariant();

                if (sections != null)
                {
                    foreach (var section in sections)
                    {
                        if (section == null) continue;
                        string name = null;
                        try { name = section.Name == null ? null : section.Name.ToString(); } catch { }
                        if (name != letter) continue;
                        var old = section._songs;
                        if (old != null)
                            foreach (var item in old) if (item != null && item.Id == Id) return;
                        var bigger = new Il2CppReferenceArray<SongEntry>((old == null ? 0 : old.Length) + 1);
                        if (old != null)
                            for (var i = 0; i < old.Length; i++) bigger[i] = old[i];
                        bigger[bigger.Length - 1] = entry;
                        section._songs = bigger;
                        break;
                    }
                }

                // Add the row to every sort list, so it stays visible in each sort.
                AddToSections(container._artistSections, "NF", entry, StripThe);
                AddToSections(container._albumSections, "The Search", entry, StripThe);
                AddToSections(container._genreSections, "Hip-Hop", entry, StripThe);
                AddToSections(container._yearSections, "2010s", entry, StripThe);
                AddToLengthSection(container._lengthSections, entry);
                // The Search now has its full chart.  Offer each instrument
                // that the chart has: guitar, bass, drums and vocals.
                AddToTemplateSections(container._fiveFretGuitarSections, entry);
                AddToTemplateSections(container._fiveFretRhythmSections, entry);
                AddToTemplateSections(container._drumsSections, entry);
                AddToTemplateSections(container._vocalsSections, entry);

                // The menu walks the current sections by index. Rebuild them.
                if (container._titleSections != null)
                    container._currentSections = container._titleSections;
                ResetIndex(container, SongAttribute.Artist);
                ResetIndex(container, SongAttribute.Album);
                ResetIndex(container, SongAttribute.Genre);
                ResetIndex(container, SongAttribute.Year);
                ResetIndex(container, SongAttribute.SongLength);
                ResetIndex(container, SongAttribute.FiveFretGuitar);
                ResetIndex(container, SongAttribute.FiveFretRhythm);
                ResetIndex(container, SongAttribute.Drums);
                ResetIndex(container, SongAttribute.FourLanePad);
                ResetIndex(container, SongAttribute.FiveLanePad);
                ResetIndex(container, SongAttribute.Vocals);
                ResetIndex(container, SongAttribute.Harmony);
                container.ResetSectionIndices(SongAttribute.Name);
            }
            catch (Exception ex) { _logger.LogWarning("add to container failed: " + ex.Message); }
        }

        private static void ResetIndex(SongContainer container, SongAttribute attribute)
        {
            try { container.ResetSectionIndices(attribute); }
            catch (Exception ex) { _logger.LogWarning("section index " + attribute + " failed: " + ex.Message); }
        }

        private static string StripThe(string name)
        {
            if (string.IsNullOrEmpty(name)) return "";
            if (name.StartsWith("The ", StringComparison.OrdinalIgnoreCase)) return name.Substring(4);
            return name;
        }

        private static bool HasEntry(SongSection section, SongEntry entry)
        {
            var songs = section == null ? null : section._songs;
            if (songs == null) return false;
            foreach (var item in songs)
                if (item != null && item.Id == entry.Id) return true;
            return false;
        }

        private static void AppendEntry(SongSection section, SongEntry entry)
        {
            var old = section._songs;
            if (old != null && HasEntry(section, entry)) return;
            var bigger = new Il2CppReferenceArray<SongEntry>((old == null ? 0 : old.Length) + 1);
            if (old != null)
                for (var i = 0; i < old.Length; i++) bigger[i] = old[i];
            bigger[bigger.Length - 1] = entry;
            section._songs = bigger;
        }

        /// <summary>Adds the entry to a named section list, in sorted position.</summary>
        private static void AddToSections(Il2CppSystem.Collections.Generic.List<SongSection> sections,
            string name, SongEntry entry, Func<string, string> sort)
        {
            if (sections == null) return;
            try
            {
                foreach (var section in sections)
                {
                    if (section == null) continue;
                    var current = section.Name == null ? null : section.Name.ToString();
                    if (current != name) continue;
                    AppendEntry(section, entry);
                    return;
                }

                var key = sort(name);
                var index = sections.Count;
                for (var i = 0; i < sections.Count; i++)
                {
                    var other = sections[i];
                    if (other == null) continue;
                    var otherName = other.Name == null ? "" : other.Name.ToString();
                    if (string.Compare(sort(otherName), key, StringComparison.OrdinalIgnoreCase) > 0)
                    {
                        index = i;
                        break;
                    }
                }

                var array = new Il2CppReferenceArray<SongEntry>(1);
                array[0] = entry;
                var added = new SongSection(name, array, null, null, null);
                sections.Insert(index, added);
                _logger.LogInfo("section added: " + name);
            }
            catch (Exception ex) { _logger.LogWarning("add section " + name + " failed: " + ex.Message); }
        }

        /// <summary>Adds the entry to the same instrument bucket as a normal visible song.</summary>
        private static void AddToTemplateSections(Il2CppSystem.Collections.Generic.List<SongSection> sections,
            SongEntry entry)
        {
            if (sections == null) return;
            SongEntry template = null;
            try
            {
                var songs = GlobalVariables.Songs?.Cache?.SongsByID;
                if (songs != null)
                {
                    try
                    {
                        if (songs.ContainsKey("muse_starlight")) template = songs["muse_starlight"];
                    }
                    catch { }
                }
            }
            catch { }
            if (template == null) return;

            foreach (var section in sections)
            {
                if (section == null || !HasEntry(section, template)) continue;
                AppendEntry(section, entry);
                return;
            }
        }

        private static void AddToLengthSection(Il2CppSystem.Collections.Generic.List<SongSection> sections, SongEntry entry)
        {
            if (sections == null) return;
            var seconds = entry.Song.SongLength / 1000;
            try
            {
                foreach (var section in sections)
                {
                    if (section == null || section.Name == null) continue;
                    var name = section.Name.ToString();
                    var parts = name.Split('-');
                    if (parts.Length != 2) continue;
                    var start = ParseTime(parts[0]);
                    var end = ParseTime(parts[1]);
                    if (seconds < start || seconds >= end) continue;
                    AppendEntry(section, entry);
                    return;
                }
            }
            catch (Exception ex) { _logger.LogWarning("length section failed: " + ex.Message); }
        }

        private static int ParseTime(string text)
        {
            var parts = (text ?? "").Trim().Split(':');
            if (parts.Length != 2) return -1;
            if (!int.TryParse(parts[0], out var minutes)) return -1;
            if (!int.TryParse(parts[1], out var seconds)) return -1;
            return minutes * 60 + seconds;
        }

        /// <summary>Adds every song that is missing from the list, so none stays hidden.</summary>
        private static void ShowAllSongs(SongContainer cache)
        {
            try
            {
                var songs = cache.SongsByID;
                var list = cache._songList;
                var known = new HashSet<string>();
                if (list != null)
                    foreach (var item in list) if (item != null) known.Add(item.Id);

                var missing = new List<SongEntry>();
                foreach (var pair in songs)
                    if (!known.Contains(pair.Key) && pair.Value != null) missing.Add(pair.Value);
                if (missing.Count == 0) { _logger.LogInfo("all songs are already in the list"); return; }

                var grown = new Il2CppReferenceArray<SongEntry>((list == null ? 0 : list.Length) + missing.Count);
                if (list != null)
                    for (var i = 0; i < list.Length; i++) grown[i] = list[i];
                for (var i = 0; i < missing.Count; i++) grown[(list == null ? 0 : list.Length) + i] = missing[i];
                cache._songList = grown;

                var sections = cache._titleSections;
                var added = 0;
                foreach (var entry in missing)
                {
                    var name = entry.Song.Name.ToString();
                    var letter = string.IsNullOrEmpty(name) ? "#" : name.Substring(0, 1).ToUpperInvariant();

                    var target = sections == null ? null : sections.Count > 0 ? sections[0] : null;
                    if (sections != null)
                    {
                        foreach (var section in sections)
                        {
                            if (section == null) continue;
                            try
                            {
                                if (section.Name != null && section.Name.ToString() == letter) { target = section; break; }
                            }
                            catch { }
                        }
                    }
                    if (target == null) continue;
                    var old = target._songs;
                    var bigger = new Il2CppReferenceArray<SongEntry>((old == null ? 0 : old.Length) + 1);
                    if (old != null)
                        for (var i = 0; i < old.Length; i++) bigger[i] = old[i];
                    bigger[bigger.Length - 1] = entry;
                    target._songs = bigger;
                    added++;
                }

                _logger.LogInfo("all songs shown: added " + added + " of " + missing.Count + " to the list");
            }
            catch (Exception ex) { _logger.LogWarning("show all songs failed: " + ex); }
        }

        private static SongEntry _filtersJoinedEntry;

        /// <summary>
        /// Puts the new song into the same filter groups as a normal visible song.
        /// The library hides every entry that does not pass these filters.
        /// </summary>
        public static void JoinFilters(SongEntry entry, Il2CppSystem.Collections.Generic.Dictionary<string, SongEntry> songs)
        {
            if (entry == null) return;
            if (ReferenceEquals(_filtersJoinedEntry, entry)) return;

            SongEntry template = null;
            if (songs != null)
            {
                foreach (var id in new[] { "muse_starlight", "tenaciousd_babyonemoretime", "polyphia_abc" })
                {
                    try
                    {
                        if (!songs.ContainsKey(id)) continue;
                        var candidate = songs[id];
                        if (candidate == null || ReferenceEquals(candidate, entry)) continue;
                        template = candidate;
                        break;
                    }
                    catch { continue; }
                }
            }
            if (template == null)
            {
                _logger.LogWarning("filter join: no template song found");
                return;
            }

            try
            {
                entry.IsEnabled = true;
                try { entry.Rating = template.Rating; } catch { }

                // Own artist and year filters, so the row is grouped as NF and 2019.
                var container = GlobalVariables.Songs?.Cache;
                var nf = FindOrAddFilter(container == null ? null : container.ArtistFilters, "NF", entry);
                if (nf != null) entry.ArtistFilter = nf;
                var year = FindOrAddFilter(container == null ? null : container.YearFilters, "2019", entry);
                if (year != null) entry.YearFilter = year;
                RefreshFilterMenus();

                entry.LengthFilter = template.LengthFilter;
                entry.FiveFretGuitarFilter = template.FiveFretGuitarFilter;
                entry.FiveFretRhythmFilter = template.FiveFretRhythmFilter;
                entry.DrumsFilter = template.DrumsFilter;
                entry.FourLanePadFilter = template.FourLanePadFilter;
                entry.FiveLanePadFilter = template.FiveLanePadFilter;
                entry.VocalsFilter = template.VocalsFilter;
                entry.HarmonyFilter = template.HarmonyFilter;

                JoinFilter(entry.LengthFilter, entry, "length");
                JoinFilter(entry.FiveFretGuitarFilter, entry, "guitar");
                JoinFilter(entry.FiveFretRhythmFilter, entry, "rhythm");
                JoinFilter(entry.DrumsFilter, entry, "drums");
                JoinFilter(entry.FourLanePadFilter, entry, "four lane pad");
                JoinFilter(entry.FiveLanePadFilter, entry, "five lane pad");
                JoinFilter(entry.VocalsFilter, entry, "vocals");
                                JoinFilter(entry.HarmonyFilter, entry, "harmony");

                // Genres own their own filter list. Use the same filters as a visible song.
                try
                {
                    var mine = entry.GenreFilters;
                    var theirs = template.GenreFilters;
                    if (mine != null && theirs != null && theirs.Count > 0)
                    {
                        mine.Clear();
                        foreach (var filter in theirs)
                        {
                            if (filter == null) continue;
                            mine.Add(filter);
                            filter.AddSong(entry);
                        }
                        _logger.LogInfo("filter join: copied " + theirs.Count + " genre filter(s)");
                    }
                    else _logger.LogInfo("filter join: genre list mine=" + (mine == null ? "null" : mine.Count.ToString()) +
                                          " theirs=" + (theirs == null ? "null" : theirs.Count.ToString()));
                }
                catch (Exception ex) { _logger.LogWarning("genre filter join failed: " + ex.Message); }

                _filtersJoinedEntry = entry;
                bool passes = false;
                try { passes = entry.SatisfiesFilters(); } catch { }
                _logger.LogInfo("filter join: template=" + template.Id + " passes=" + passes);
            }
            catch (Exception ex)
            {
                _logger.LogWarning("filter join failed: " + ex.Message);
            }
        }

        private static void RefreshFilterMenus()
        {
            try
            {
                var menus = Resources.FindObjectsOfTypeAll(Il2CppType.Of<SortingAndFilteringMenu>());
                if (menus == null) return;
                foreach (var obj in menus)
                {
                    var menu = obj?.TryCast<SortingAndFilteringMenu>();
                    menu?.Refresh();
                }
            }
            catch (Exception ex) { _logger.LogWarning("filter menu refresh failed: " + ex.Message); }
        }

        /// <summary>Finds a filter by name or adds a new one to the group.</summary>
        private static Filter FindOrAddFilter(FilterGroup group, string name, SongEntry entry)
        {
            if (group == null) return null;
            try
            {
                var filters = group._filters;
                if (filters != null)
                {
                    foreach (var filter in filters)
                    {
                        if (filter == null) continue;
                        string current = null;
                        try { current = filter.Name; } catch { }
                        if (current != name) continue;
                        filter.AddSong(entry);
                        _logger.LogInfo("filter join: found existing " + name + " filter");
                        return filter;
                    }
                }

                var added = group.AddFilter(name);
                if (added != null) added.AddSong(entry);
                _logger.LogInfo("filter join: added " + name + " filter = " + (added != null));
                return added;
            }
            catch (Exception ex)
            {
                _logger.LogWarning("filter join " + name + " failed: " + ex.Message);
                return null;
            }
        }

        private static void JoinFilter(Filter filter, SongEntry entry, string name)
        {
            if (filter == null)
            {
                _logger.LogInfo("filter join: " + name + " filter is empty");
                return;
            }
            try { filter.AddSong(entry); }
            catch (Exception ex) { _logger.LogWarning("filter join " + name + " failed: " + ex.Message); }
        }

        public static Texture2D CoverTexture;

        /// <summary>Returns the decoded cover texture, or null while loading.</summary>
        public static Texture2D GetCoverTexture()
        {
            if (CoverTexture == null) StartCover();
            return CoverTexture;
        }


        /// <summary>Changes the vanilla entry metadata before the menu sorts it.</summary>
        public static bool ApplyMetadata(SongEntry entry)
        {
            if (entry == null || entry.Id != Id) return false;
            if (!EnsureMetadata()) return false;
            try
            {
                var info = entry._song;
                info.Name = new StringGroup("The Search");
                var artists = new Il2CppReferenceArray<StringGroup>(1);
                artists[0] = new StringGroup("NF");
                info.Artist = artists;
                info.Album = new StringGroup("The Search");
                info.Year = 2019;
                info.SongLength = 205998;
                var genres = new Il2CppStringArray(1);
                genres[0] = "Hip-Hop/Rap";
                info.Genre = genres;
                info.AlbumTrack = 1;
                entry._song = info;

                var chart = entry._chart;
                chart.PreviewStart = 40000;
                chart.PreviewEnd = new Il2CppSystem.Nullable<uint>(70000u);
                chart.Hidden = new Il2CppSystem.Nullable<bool>(false);
                if (ChartHash != null && BankHash != null)
                {
                    var chartHash = new Il2CppStructArray<byte>(16);
                    var audioHash = new Il2CppStructArray<byte>(16);
                    for (var i = 0; i < 16; i++)
                    {
                        chartHash[i] = ChartHash[i];
                        audioHash[i] = BankHash[i];
                    }
                    chart.ChartHash = chartHash;
                    chart.AudioHash = audioHash;
                    chart.FileSize = Stsg.Length + BankLength;
                    _logger.LogInfo("entry hashes set: chart " + ChartHash.Length + " audio " + BankHash.Length);
                }
                entry._chart = chart;
                entry.IsEnabled = true;
                entry.Song.SongLength = 205998;

                // The filter lists decide which rows the library shows. Join the
                // normal filters of a visible song so the new song passes them.
                JoinFilters(entry, GlobalVariables.Songs?.Cache?.SongsByID);

                try { _logger.LogInfo("custom song filter state: " + entry.SatisfiesFilters()); }
                catch (Exception ex) { _logger.LogWarning("filter state read failed: " + ex.Message); }

                return true;
            }
            catch (Exception ex)
            {
                _logger.LogWarning("custom metadata failed: " + ex);
                return false;
            }
        }

        private static readonly ManualLogSource _logger = BepInEx.Logging.Logger.CreateLogSource("custom");

        public static byte[] Hash(byte[] data)
        {
            using var md5 = MD5.Create();
            return md5.ComputeHash(data);
        }

        private static readonly List<IntPtr> TestBuffers = new List<IntPtr>();

        /// <summary>Parses any STSG file with the game's own chart loader.</summary>
        public static unsafe Chart ParseChartFile(string path)
        {
            var bytes = File.ReadAllBytes(path);
            var chartOff = BitConverter.ToInt64(bytes, 24);
            var chartLen = BitConverter.ToInt64(bytes, 32);
            if (chartOff < 0 || chartLen <= 0 || chartOff + chartLen > bytes.Length) return null;
            var chart = new byte[chartLen];
            Array.Copy(bytes, chartOff, chart, 0, chart.Length);
            var buffer = Marshal.AllocHGlobal(chart.Length);
            Marshal.Copy(chart, 0, buffer, chart.Length);
            TestBuffers.Add(buffer);
            var span = new NativeSpan<byte> { Ptr = (byte*)buffer, Length = chart.Length };
            return Chart.LoadCompiled(span, null, null);
        }

    }

    /// <summary>
    /// Makes the native song node return our chart data and lets the audio stream
    /// read our FSB5 bank instead of the encrypted vanilla bank.
    /// </summary>
    public static class CustomSongPatches
    {
        private static readonly ManualLogSource Log = BepInEx.Logging.Logger.CreateLogSource("custom");

        public static void Install(Harmony harmony)
        {
            try
            {
                var routineBegin = typeof(SongManager.LoadRoutine).GetMethod("Begin",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (routineBegin != null)
                {
                    harmony.Patch(routineBegin, prefix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(PlainPacBeginPrefix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched SongManager.LoadRoutine.Begin");
                }
                else Log.LogWarning("SongManager.LoadRoutine.Begin not found");

                var load = typeof(SongManager.LoadRoutine).GetMethod("LoadBuiltInPackageStream",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (load != null)
                {
                    harmony.Patch(load, prefix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(PackageStreamPrefix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched LoadBuiltInPackageStream");
                }
                else Log.LogWarning("LoadBuiltInPackageStream not found");
            }
            catch (Exception ex) { Log.LogWarning("package path patch failed: " + ex); }

            try
            {
                var switchScene = typeof(LoadingManager).GetMethod("SwitchToScene",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (switchScene != null)
                {
                    harmony.Patch(switchScene, postfix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(SceneSwitchPostfix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched LoadingManager.SwitchToScene");
                }
                else Log.LogWarning("LoadingManager.SwitchToScene not found");
            }
            catch (Exception ex) { Log.LogWarning("patch SwitchToScene failed: " + ex); }

                        try
            {
                var mainMenu = typeof(MainMenu).GetMethod("Start",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                if (mainMenu != null)
                {
                    harmony.Patch(mainMenu, prefix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(MainMenuOnEnablePrefix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched MainMenu.Start");
                }
                else Log.LogWarning("MainMenu.Start not found");

                var mainMenuEnable = typeof(MainMenu).GetMethod("OnEnable",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                if (mainMenuEnable != null)
                {
                    harmony.Patch(mainMenuEnable, prefix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(MainMenuOnEnablePrefix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched MainMenu.OnEnable");
                }
                else Log.LogWarning("MainMenu.OnEnable not found");
            }
            catch (Exception ex) { Log.LogWarning("patch MainMenu.OnEnable failed: " + ex); }

            try
            {
                var onEnable = typeof(MusicLibrary).GetMethod("OnEnable",
                    BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
                if (onEnable != null)
                {
                    harmony.Patch(onEnable,
                        prefix: new HarmonyMethod(typeof(CustomSongPatches).GetMethod(nameof(MusicLibraryOnEnablePrefix),
                            BindingFlags.Static | BindingFlags.NonPublic)),
                        postfix: new HarmonyMethod(typeof(CustomSongPatches).GetMethod(nameof(MusicLibraryOnEnablePostfix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched MusicLibrary.OnEnable");
                }
                else Log.LogWarning("MusicLibrary.OnEnable not found");
            }
            catch (Exception ex) { Log.LogWarning("patch MusicLibrary.OnEnable failed: " + ex); }

            try
            {
                var loadCover = typeof(MusicLibrary).GetMethod("LoadAlbumCover",
                    BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (loadCover != null)
                {
                    harmony.Patch(loadCover, prefix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(LoadAlbumCoverPrefix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched MusicLibrary.LoadAlbumCover");
                }
                else Log.LogWarning("MusicLibrary.LoadAlbumCover not found");
            }
            catch (Exception ex) { Log.LogWarning("patch LoadAlbumCover failed: " + ex.Message); }
        }

        private static void PackageStreamPrefix(string path)
        {
            try { Log.LogInfo("package load path = " + path + " exists=" + File.Exists(path)); }
            catch (Exception ex) { Log.LogWarning("package path log failed: " + ex.Message); }
        }

        private static void PlainPacBeginPrefix(SongManager.LoadRoutine __instance)
        {
            if (!PlainPac.Ready || __instance == null) return;
            try
            {
                var original = __instance._builtInPath;
                var name = "songs_plain.pac";
                var pick = Path.Combine(Paths.GameRootPath, "Mods", "pac_name.txt");
                if (File.Exists(pick))
                {
                    var text = File.ReadAllText(pick).Trim();
                    if (text.Length > 0) name = text;
                }
                var copy = name;
                if (!string.IsNullOrEmpty(original))
                {
                    copy = original.Replace("songs.pac", name);
                    if (copy == original)
                        copy = Path.Combine(Path.GetDirectoryName(original) ?? "", name);
                }
                __instance._builtInPath = copy;
                PlainPac.Used = true;
                Log.LogInfo("song package path: " + original + " -> " + copy);
            }
            catch (Exception ex) { Log.LogWarning("package path set failed: " + ex.Message); }
        }

        private static void SceneSwitchPostfix()
        {
            TryApply("scene switch");
        }

        private static void MainMenuOnEnablePrefix(MainMenu __instance)
        {
            TryApply("main menu");
        }

        private static void MusicLibraryOnEnablePrefix(MusicLibrary __instance)
        {
            CustomSongData.StartCover();
            PlainPac.SetReadArmed(MusicLibrary._selectedSongId == CustomSongData.Id);
            TryApply("music library");
        }

        private static bool TryApply(string where)
        {
            try
            {
                var manager = GlobalVariables.Songs;
                var cache = manager?.Cache;
                var songs = cache?.SongsByID;
                if (songs == null)
                {
                    Log.LogWarning(where + ": the song cache is not ready");
                    return false;
                }

                if (!CustomSongData.EnsureEntry())
                {
                    Log.LogWarning(where + ": the new song entry is not ready yet");
                    return false;
                }
                var entry = songs[CustomSongData.Id];
                if (entry == null) return false;
                if (entry.Song.Name.ToString() != "The Search")
                {
                    CustomSongData.ApplyMetadata(entry);
                }
                CustomSongData.Ready = true;
                InstallRuntimePatches();
                PatchNode();

                try
                {
                    SongNode node = null;
                    if (manager._songNodes != null && manager._songNodes.ContainsKey(CustomSongData.Id))
                        node = manager.GetSongNode(CustomSongData.Id);
                    if (node != null)
                    {
                                                Log.LogInfo("node chart at " + node._chart.Position + " len " +
                                    node._chart.CipherLength + " | audio at " + node._audio.Position +
                                    " len " + node._audio.CipherLength);
                    }
                }
                catch (Exception ex) { Log.LogWarning("node offset read failed: " + ex.Message); }


                Log.LogInfo("custom entry applied in " + where + ": The Search / NF on " +
                            CustomSongData.Id + " (chart " + CustomSongData.Stsg.Length + " bytes)");
                return true;
            }
            catch (Exception ex)
            {
                Log.LogWarning(where + " custom setup failed: " + ex);
                return false;
            }
        }



        /// <summary>
        /// Points the host song node at the plain chart and bank appended to
        /// the package. The table and the manifest stay vanilla.
        /// </summary>
        public static bool PatchNode()
        {
            try
            {
                var manager = GlobalVariables.Songs;
                var id = CustomSongData.Id;
                if (manager == null || manager._songNodes == null || !manager._songNodes.ContainsKey(id)) return false;
                var node = manager.GetSongNode(id);
                if (node == null) return false;
                if (!CustomSongData.EnsureMetadata()) return false;
                var bankLength = CustomSongData.BankLength;

                var same = node._chart.Position == PlainPac.ChartPosition &&
                           node._chart.CipherLength == CustomSongData.Stsg.Length &&
                           node._audio.Position == PlainPac.BankPosition &&
                           node._audio.CipherLength == bankLength;

                var chartInfo = node._chart;
                chartInfo.Position = PlainPac.ChartPosition;
                chartInfo.CipherLength = CustomSongData.Stsg.Length;
                node._chart = chartInfo;
                var audioInfo = node._audio;
                audioInfo.Position = PlainPac.BankPosition;
                audioInfo.CipherLength = bankLength;
                node._audio = audioInfo;

                WriteHash(node._chart.Hash, CustomSongData.ChartHash ??= CustomSongData.Hash(CustomSongData.Stsg));
                WriteHash(node._audio.Hash, CustomSongData.BankHash);

                // The node caches the album art. Keep the decoded NF cover there,
                // so the menu cannot fall back to the Stage Tour default after
                // the chart art hash changes.
                try
                {
                    var cover = CustomSongData.GetCoverTexture();
                    // Always use our cover. The native default can already be set.
                    if (cover != null && node._AlbumArt_k__BackingField != cover)
                        node._AlbumArt_k__BackingField = cover;
                }
                catch (Exception ex) { Log.LogWarning("node album art set failed: " + ex.Message); }

                if (!same)
                    Log.LogInfo("node patched: chart " + node._chart.Position + " len " + node._chart.CipherLength +
                                " | audio " + node._audio.Position + " len " + node._audio.CipherLength);

                return true;
            }
            catch (Exception ex)
            {
                Log.LogWarning("node patch failed: " + ex.Message);
                return false;
            }
        }

        private static unsafe void WriteHash(NativeArray<byte> hash, byte[] value)
        {
            var span = hash.NativeSpan;
            if (span.Ptr == null || span.Length < 16)
            {
                Log.LogWarning("hash buffer length " + span.Length);
                return;
            }
            for (var i = 0; i < 16; i++) span.Ptr[i] = value[i];
        }

        private static bool _runtimePatched;

        private static void InstallRuntimePatches()
        {
            if (_runtimePatched) return;
            _runtimePatched = true;
            try
            {
                var harmony = new Harmony("stagetour.customruntime");
                MethodInfo loadSongs = null;
                foreach (var method in typeof(SongContainer).GetMethods(
                             BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic))
                {
                    if (method.Name == "LoadSongs" && method.GetParameters().Length == 1)
                    {
                        loadSongs = method;
                        break;
                    }
                }
                if (loadSongs == null) Log.LogWarning("SongContainer.LoadSongs not found at runtime");
                if (loadSongs != null)
                {
                    harmony.Patch(loadSongs, postfix: new HarmonyMethod(
                        typeof(CustomSongPatches).GetMethod(nameof(LoadSongsPostfix),
                            BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched SongContainer.LoadSongs at runtime");
                }

                try
                {
                    var selected = typeof(MusicLibrary).GetMethod("SongEntrySelected",
                        BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                    if (selected != null)
                    {
                        harmony.Patch(selected, postfix: new HarmonyMethod(
                            typeof(CustomSongPatches).GetMethod(nameof(SongEntrySelectedPostfix),
                                BindingFlags.Static | BindingFlags.NonPublic)));
                        Log.LogInfo("patched MusicLibrary.SongEntrySelected");
                    }
                }
                catch (Exception ex) { Log.LogWarning("select patch failed: " + ex.Message); }

                var itemInit = typeof(SongListItem).GetMethod("Initialize",
                    BindingFlags.Instance | BindingFlags.Public);
                if (itemInit != null)
                {
                    harmony.Patch(itemInit,
                        prefix: new HarmonyMethod(typeof(CustomSongPatches).GetMethod(
                            nameof(SongListItemInitializePrefix), BindingFlags.Static | BindingFlags.NonPublic)),
                        postfix: new HarmonyMethod(typeof(CustomSongPatches).GetMethod(
                            nameof(SongListItemInitializePostfix), BindingFlags.Static | BindingFlags.NonPublic)));
                    Log.LogInfo("patched SongListItem.Initialize at runtime");
                }
            }
            catch (Exception ex) { Log.LogWarning("runtime chart patch failed: " + ex); }
        }

        private static void MusicLibraryOnEnablePostfix(MusicLibrary __instance)
        {
            try
            {
                var list = __instance?._songList;
                if (list == null) { Log.LogWarning("music library has no song list"); return; }
                var index = list.GetSongIndex(CustomSongData.Id);
                Log.LogInfo("music library index for " + CustomSongData.Id + " = " + index);

                try
                {
                    var items = Resources.FindObjectsOfTypeAll(Il2CppType.Of<SongListItem>());
                    foreach (var obj in items)
                    {
                        var item = obj.TryCast<SongListItem>();
                        if (item == null || item._entry == null || item._entry.Id != CustomSongData.Id)
                            continue;
                        Log.LogInfo("music library item found: " + item._entry.Song.Name);
                    }
                }
                catch (Exception ex) { Log.LogWarning("item label read failed: " + ex.Message); }

                if (index >= 0 && CustomSongData.Ready)
                {
                    try
                    {
                        list.SetList(CustomSongData.Id);
                        PlainPac.SetReadArmed(true);
                        Log.LogInfo("music library selected the custom entry");
                    }
                    catch (Exception ex) { Log.LogWarning("custom entry select failed: " + ex.Message); }
                }
            }
            catch (Exception ex) { Log.LogWarning("music library postfix failed: " + ex.Message); }
        }

        private static void LoadSongsPostfix(SongContainer __result)
        {
            try { CustomSongData.AddToContainer(__result); }
            catch (Exception ex) { Log.LogWarning("LoadSongs add failed: " + ex.Message); }
        }

        /// <summary>
        /// The menu item reads a per-id table that only has vanilla songs. Fill the
        /// item directly for our id, so the item does not throw on every draw.
        /// </summary>
        private static bool SongListItemInitializePrefix(SongListItem __instance, MusicLibrary musicLibrary,
            SongEntry entry)
        {
            try
            {
                if (__instance == null || entry == null || entry.Id != CustomSongData.Id) return true;
                __instance._entry = entry;
                __instance._musicLibrary = musicLibrary;
                if (__instance._songNameText != null) __instance._songNameText.text = "The Search";
                if (__instance._artistNameText != null) __instance._artistNameText.text = "NF";
                return false;
            }
            catch (Exception ex)
            {
                Log.LogWarning("song list item prefix failed: " + ex.Message);
                return true;
            }
        }

        private static void SongListItemInitializePostfix(SongListItem __instance, SongEntry entry)
        {
            try
            {
                if (__instance == null || entry == null || entry.Id != CustomSongData.Id) return;
                if (__instance._songNameText != null) __instance._songNameText.text = "The Search";
                if (__instance._artistNameText != null) __instance._artistNameText.text = "NF";
                Log.LogInfo("custom song list item text applied");
            }
            catch (Exception ex) { Log.LogWarning("song list item patch failed: " + ex.Message); }
        }



        private static unsafe string Hex(byte* ptr, int count)
        {
            if (ptr == null || count <= 0) return "null";
            var bytes = new byte[count];
            System.Runtime.InteropServices.Marshal.Copy((IntPtr)ptr, bytes, 0, count);
            return BitConverter.ToString(bytes);
        }









        private static void SongEntrySelectedPostfix(MusicLibrary __instance, SongEntry entry)
        {
            try
            {
                var ours = __instance != null && entry != null && entry.Id == CustomSongData.Id;
                PlainPac.SetReadArmed(ours);
                if (!ours) return;
                var texture = CustomSongData.GetCoverTexture();
                if (texture == null) return;
                try
                {
                    if (__instance._albumCover != null)
                    {
                        __instance._albumCover.texture = texture;
                        var group = __instance._albumCover.GetComponent<UnityEngine.CanvasGroup>();
                        if (group != null) group.alpha = 1f;
                        Log.LogInfo("album cover texture set");
                    }
                }
                catch (Exception ex) { Log.LogWarning("album cover set failed: " + ex.Message); }
                ApplyCover(texture);
            }
            catch (Exception ex) { Log.LogWarning("cover on select failed: " + ex.Message); }
        }

        /// <summary>Puts our texture on the visible AlbumCover object.</summary>
        public static void ApplyCover(Texture2D texture)
        {
            if (texture == null) return;
            var cover = GameObject.Find("MusicLibrary/ScreenSafeZone/Columns/SongDetailsColumn/AlbumCover")
                        ?? GameObject.Find("AlbumCover");
            if (cover == null) { Log.LogWarning("AlbumCover object not found"); return; }
            var sprite = Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height),
                new Vector2(0.5f, 0.5f));
            foreach (var sdf in cover.GetComponentsInChildren<SDF>(true))
            {
                sdf.texture = texture;
                if (sdf.material != null) sdf.material.SetTexture("_MainTex", texture);
            }
            foreach (var raw in cover.GetComponentsInChildren<RawImage>(true))
            {
                raw.texture = texture;
                if (raw.material != null) raw.material.SetTexture("_MainTex", texture);
            }
            foreach (var image in cover.GetComponentsInChildren<Image>(true))
            {
                image.sprite = sprite;
                if (image.material != null) image.material.SetTexture("_MainTex", texture);
            }
            foreach (var renderer in cover.GetComponentsInChildren<Renderer>(true))
                if (renderer.material != null) renderer.material.mainTexture = texture;
            Log.LogInfo("cover applied to " + cover.transform.GetSiblingIndex() + " children");
            try
            {
                var top = cover.transform.parent;
                while (top != null && top.name != "SongDetailsColumn" && top.parent != null) top = top.parent;
                var root = top ?? cover.transform;
                string PathOf(Transform t) => t.parent == null ? t.name : PathOf(t.parent) + "/" + t.name;
                foreach (var t in root.GetComponentsInChildren<Transform>(true))
                {
                    var parts = new List<string>();
                    foreach (var c in t.GetComponents<Component>())
                    {
                        var n = c == null ? "null" : c.GetType().Name;
                        if (c is RawImage raw) n += "(" + (raw.texture == null ? "null" : raw.texture.width + "x" + raw.texture.height) + ")";
                        if (c is Image img) n += "(" + (img.sprite == null ? "null" : "sprite") + ")";
                        if (c is SDF sdf) n += "(" + (sdf.texture == null ? "null" : sdf.texture.width + "x" + sdf.texture.height) + ")";
                        parts.Add(n);
                    }
                    Log.LogInfo("tree " + PathOf(t) + " active=" + t.gameObject.activeSelf + " comps=" + string.Join(",", parts));
                }
            }
            catch (Exception ex) { Log.LogWarning("tree dump failed: " + ex.Message); }
        }




        private static bool LoadAlbumCoverPrefix(MusicLibrary __instance, SongEntry entry,
            ref UniTaskVoid __result)
        {
            try
            {
                if (entry == null || entry.Id != CustomSongData.Id) return true;
                var texture = CustomSongData.GetCoverTexture();
                if (texture == null) return true;
                __instance._albumCover.texture = texture;
                var group = __instance._albumCover.GetComponent<UnityEngine.CanvasGroup>();
                if (group != null) group.alpha = 1f;
                __result = default;
                Log.LogInfo("cover texture set: " + texture.width + "x" + texture.height);
                return false;
            }
            catch (Exception ex)
            {
                Log.LogWarning("cover prefix failed: " + ex.Message);
                return true;
            }
        }

        private static void SortEntriesPostfix(ref SongContainer __result)
        {
            try
            {
                if (__result == null) return;
                CustomSongData.Ready = true;
                Log.LogInfo("song cache is ready");
            }
            catch (Exception ex) { Log.LogWarning("SortEntries postfix failed: " + ex.Message); }
        }
    }

}
