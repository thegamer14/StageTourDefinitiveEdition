using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.IO.Compression;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace StageTourLauncher
{
    internal static class Program
    {
        public static readonly Color Bg = Color.FromArgb(16, 18, 23);
        public static readonly Color Panel = Color.FromArgb(28, 31, 39);
        public static readonly Color PanelAlt = Color.FromArgb(35, 39, 49);
        public static readonly Color Accent = Color.FromArgb(230, 72, 45);
        public static readonly Color Text = Color.FromArgb(232, 234, 240);
        public static readonly Color Muted = Color.FromArgb(148, 155, 172);
        public static readonly string Version = ReadVersion();

        private static string ReadVersion()
        {
            var version = typeof(Program).Assembly.GetName().Version;
            if (version == null) return "2.1";
            return version.Major + "." + version.Minor + (version.Build > 0 ? "." + version.Build : "");
        }

        public static Image LoadLogoMark()
        {
            try
            {
                using (var stream = typeof(Program).Assembly.GetManifestResourceStream("logo-mark.png"))
                {
                    if (stream == null) return null;
                    using (var source = Image.FromStream(stream)) return new Bitmap(source);
                }
            }
            catch { return null; }
        }

        [STAThread]
        private static int Main(string[] args)
        {
            var root = GameRoot();
            if (root == null)
            {
                MessageBox.Show("StageTour.exe was not found next to this launcher.\nPut the launcher in the Stage Tour folder.",
                    "Stage Tour Mod Launcher", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }

            var mode = args.Length > 0 ? args[0].ToLowerInvariant() : "";
            switch (mode)
            {
                case "--version":
                    Console.WriteLine("Stage Tour Definitive Edition " + Version);
                    return 0;
                case "--check":
                    Console.WriteLine(Status(root));
                    return 0;
                case "--play":
                    Console.WriteLine(Launch(root, modded: true));
                    return 0;
                case "--vanilla":
                    Console.WriteLine(Launch(root, modded: false));
                    return 0;
                case "--keys":
                    Console.WriteLine(ControlsData.Describe(root, args.Length > 1 ? args[1] : null));
                    return 0;
                case "--install":
                    Console.WriteLine(Installer.Install(root, Console.WriteLine));
                    return 0;
                case "--check-update":
                    var check = Updater.Check();
                    if (!check.Ok)
                    {
                        Console.WriteLine("Update check failed: " + check.Error);
                        return 1;
                    }
                    Console.WriteLine("Current version: " + Version);
                    Console.WriteLine("Latest version: " + check.Info.Version);
                    Console.WriteLine(check.Newer ? "Update available." : "Up to date.");
                    return 0;
                case "--download-update":
                    var downloadCheck = Updater.Check();
                    if (!downloadCheck.Ok)
                    {
                        Console.WriteLine("Update check failed: " + downloadCheck.Error);
                        return 1;
                    }
                    if (!downloadCheck.Newer)
                    {
                        Console.WriteLine("Up to date (" + Version + ").");
                        return 0;
                    }
                    var downloaded = Updater.Download(downloadCheck.Info, null);
                    if (!downloaded.Ok)
                    {
                        Console.WriteLine("Update download failed: " + downloaded.Error);
                        return 1;
                    }
                    Console.WriteLine("Downloaded " + downloadCheck.Info.Version + " to " + downloaded.Path);
                    return 0;
                case "--convert":
                    if (args.Length < 2)
                    {
                        Console.WriteLine("usage: --convert <song folder | .con file> [output.pac]");
                        return 2;
                    }
                    var output = args.Length > 2 ? args[2] : null;
                    var converted = ConverterData.Run(root, args[1], output, Console.WriteLine);
                    Console.WriteLine(converted);
                    return converted.StartsWith("Converted", StringComparison.Ordinal) ? 0 : 1;
                case "--keytest":
                    foreach (var key in new[] { Keys.Tab, Keys.Enter, Keys.CapsLock, Keys.Space, Keys.F5, Keys.Left, Keys.Oemtilde })
                    {
                        Console.WriteLine($"{key} -> {ControlsData.ToKeyPath(key) ?? "NOT MAPPED"}");
                    }
                    return 0;
                case "--setkey":
                    if (args.Length < 3)
                    {
                        Console.WriteLine("usage: --setkey Map/Action <Keyboard>/key");
                        return 2;
                    }
                    Console.WriteLine(ControlsData.SaveKey(root, args[1], args[2]));
                    return 0;
            }

            ApplicationConfiguration.Initialize();
            Application.Run(new LauncherForm(root));
            return 0;
        }

        /// <summary>The folder that holds StageTour.exe: this exe's folder, or a parent.</summary>
        public static string GameRoot()
        {
            var dir = new DirectoryInfo(AppContext.BaseDirectory);
            for (var i = 0; i < 4 && dir != null; i++, dir = dir.Parent)
            {
                if (File.Exists(Path.Combine(dir.FullName, "StageTour.exe"))) return dir.FullName;
            }
            return null;
        }

        public static bool ModLoaderInstalled(string root) =>
            File.Exists(Path.Combine(root, "winhttp.dll")) &&
            File.Exists(Path.Combine(root, "BepInEx", "core", "BepInEx.Unity.IL2CPP.dll"));

        public static int CountFiles(string dir, string pattern) =>
            Directory.Exists(dir) ? Directory.GetFiles(dir, pattern, SearchOption.AllDirectories).Length : 0;

        public static string Status(string root)
        {
            var mods = Path.Combine(root, "Mods");
            var plugins = Directory.Exists(Path.Combine(root, "BepInEx", "plugins"))
                ? Directory.GetFiles(Path.Combine(root, "BepInEx", "plugins"), "*.dll").Length
                : 0;

            var sb = new StringBuilder();
            sb.AppendLine($"Game folder: {root}");
            sb.AppendLine($"Mod loader: {(ModLoaderInstalled(root) ? "installed" : "NOT installed")}");
            sb.AppendLine($"Plugin DLLs: {plugins}");
            sb.AppendLine($"Song packs: {CountFiles(Path.Combine(mods, "Songs"), "manifest.json")}");
            sb.AppendLine($"Character packs: {CountFiles(Path.Combine(mods, "Characters"), "manifest.json")}");
            sb.AppendLine($"Instrument packs: {CountFiles(Path.Combine(mods, "Instruments"), "manifest.json")}");
            sb.AppendLine($"Venue packs: {CountFiles(Path.Combine(mods, "Venues"), "manifest.json")}");
            sb.AppendLine($"Controls file: {(File.Exists(Path.Combine(mods, "controls", "bindings.json")) ? "yes" : "no")}");
            sb.AppendLine($"Game running: {(IsGameRunning() ? "yes" : "no")}");
            return sb.ToString().TrimEnd();
        }

        public static bool IsGameRunning() => Process.GetProcessesByName("StageTour").Length > 0;

        public static string Launch(string root, bool modded)
        {
            if (!ModLoaderInstalled(root) && modded) return "Mod loader is not installed. Install BepInEx first.";
            if (IsGameRunning()) return "Stage Tour is already running.";

            var info = new ProcessStartInfo(Path.Combine(root, "StageTour.exe"))
            {
                WorkingDirectory = root,
                UseShellExecute = false
            };

            // Doorstop reads this switch and skips BepInEx, so the game runs vanilla.
            if (!modded) info.Environment["DOORSTOP_DISABLE"] = "TRUE";

            Process.Start(info);
            return modded ? "Started Stage Tour with mods." : "Started Stage Tour without mods.";
        }
    }

    /// <summary>Runs the bundled converter for Clone Hero / YARG song folders and Rock Band .con packages.</summary>
    public static class ConverterData
    {
        public sealed class TrackInfo
        {
            public string Host = "";
            public string Name = "";
            public string Artist = "";
            public string Album = "";
            public long AudioBytes;
        }

        public sealed class TrackListResult
        {
            public bool Ok;
            public string Error = "";
            public readonly List<TrackInfo> Tracks = new List<TrackInfo>();
            public int Free;
            public int Capacity;
            public string Package = "";
        }

        public static string ConverterPath(string root) =>
            Path.Combine(root, "ModKit", "tools", "StageTourConverter.exe");

        public static string DefaultOutput(string root) =>
            Path.Combine(root, "Mods", "songs_custom.pac");

        public static string DefaultFolder(string root)
        {
            var cloneHero = Path.Combine(root, "Mods", "clone_hero");
            return Directory.Exists(cloneHero) ? cloneHero : Path.Combine(root, "Mods");
        }

        public static string ResolveInput(string root, string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return null;
            path = path.Trim().Trim('"');
            if (Path.IsPathRooted(path)) return Path.GetFullPath(path);
            var local = Path.GetFullPath(path);
            if (Directory.Exists(local) || File.Exists(local)) return local;
            return Path.GetFullPath(Path.Combine(root, path));
        }

        public static bool IsConFile(string path)
        {
            if (string.IsNullOrEmpty(path) || !File.Exists(path)) return false;
            if (path.EndsWith(".con", StringComparison.OrdinalIgnoreCase)) return true;
            try
            {
                using var stream = File.OpenRead(path);
                var magic = new byte[4];
                if (stream.Read(magic, 0, 4) < 4) return false;
                return (magic[0] == 'C' && magic[1] == 'O' && magic[2] == 'N' && magic[3] == ' ') ||
                       (magic[0] == 'L' && magic[1] == 'I' && magic[2] == 'V' && magic[3] == 'E') ||
                       (magic[0] == 'P' && magic[1] == 'I' && magic[2] == 'R' && magic[3] == 'S');
            }
            catch (IOException)
            {
                return false;
            }
            catch (UnauthorizedAccessException)
            {
                return false;
            }
        }

        public static bool IsInputPath(string path) =>
            !string.IsNullOrEmpty(path) && (Directory.Exists(path) || IsConFile(path));

        public static string ResolveOutput(string root, string output)
        {
            if (string.IsNullOrWhiteSpace(output)) return DefaultOutput(root);
            output = output.Trim().Trim('"');
            if (Path.IsPathRooted(output)) return Path.GetFullPath(output);
            return Path.GetFullPath(Path.Combine(root, output));
        }

        public static string Run(string root, string folder, string output, Action<string> progress)
        {
            if (Program.IsGameRunning()) return "Close Stage Tour first.";
            var converter = ConverterPath(root);
            if (!File.Exists(converter))
                return "Converter program not found: " + converter + " (reinstall the mod pack).";
            var folderPath = ResolveInput(root, folder);
            if (string.IsNullOrEmpty(folderPath) || !IsInputPath(folderPath))
                return "Song folder or .con file not found: " + (folder ?? "");
            var outputPath = ResolveOutput(root, output);

            var info = new ProcessStartInfo(converter)
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
                CreateNoWindow = true
            };
            info.ArgumentList.Add(folderPath);
            info.ArgumentList.Add("--out");
            info.ArgumentList.Add(outputPath);

            var log = new List<string>();
            var gate = new object();
            void Add(string line)
            {
                if (line == null) return;
                lock (gate) log.Add(line);
                progress?.Invoke(line);
            }

            try
            {
                using var process = new Process { StartInfo = info };
                process.OutputDataReceived += (_, e) => Add(e.Data);
                process.ErrorDataReceived += (_, e) => { if (e.Data != null) Add(e.Data); };
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                var code = process.ExitCode;
                if (code == 0)
                {
                    var relative = Path.GetRelativePath(root, outputPath);
                    int imported;
                    lock (gate) imported = log.Count(l => l.StartsWith("imported ", StringComparison.Ordinal));
                    return (imported > 1
                               ? "Converted the tracks and added them to "
                               : "Converted the track and added it to ") + relative + "." + Environment.NewLine +
                           "Press PLAY WITH MODS and open Quickplay to play it.";
                }
                string tail;
                string reason = "";
                lock (gate)
                {
                    var lines = log.Where(l => !string.IsNullOrWhiteSpace(l)).ToList();
                    tail = Tail(lines, 8);
                    var errorLine = lines.LastOrDefault(l => l.TrimStart().StartsWith("error:", StringComparison.OrdinalIgnoreCase));
                    if (errorLine != null)
                    {
                        var detail = errorLine.Substring(errorLine.IndexOf(':') + 1).Trim();
                        if (detail.Length > 0) reason = " " + detail;
                    }
                }
                return "Conversion failed (exit " + code + ")." + reason +
                       (tail.Length > 0 ? Environment.NewLine + tail : "");
            }
            catch (Exception ex)
            {
                return "Conversion failed: " + ex.Message;
            }
        }

        private static string Tail(List<string> lines, int count)
        {
            return string.Join(Environment.NewLine, lines.Skip(Math.Max(0, lines.Count - count)));
        }

        private static (int code, List<string> lines, string error) RunScript(
            string root, IEnumerable<string> scriptArgs, Action<string> progress)
        {
            var converter = ConverterPath(root);
            if (!File.Exists(converter))
                return (-1, new List<string>(),
                    "Converter program not found: " + converter + " (reinstall the mod pack).");

            var info = new ProcessStartInfo(converter)
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
                CreateNoWindow = true
            };
            foreach (var arg in scriptArgs) info.ArgumentList.Add(arg);

            var log = new List<string>();
            var gate = new object();
            void Add(string line)
            {
                if (line == null) return;
                lock (gate) log.Add(line);
                progress?.Invoke(line);
            }

            try
            {
                using var process = new Process { StartInfo = info };
                process.OutputDataReceived += (_, e) => Add(e.Data);
                process.ErrorDataReceived += (_, e) => { if (e.Data != null) Add(e.Data); };
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                lock (gate) return (process.ExitCode, new List<string>(log), null);
            }
            catch (Exception ex)
            {
                lock (gate) return (-1, new List<string>(log), ex.Message);
            }
        }

        public static TrackListResult ListTracks(string root, string output)
        {
            var result = new TrackListResult();
            var outputPath = ResolveOutput(root, output);
            var run = RunScript(root, new[] { "--list", "--json", "--out", outputPath }, null);
            if (run.error != null)
            {
                result.Error = run.error;
                return result;
            }
            if (run.code != 0)
            {
                result.Error = Tail(run.lines, 3);
                if (string.IsNullOrWhiteSpace(result.Error)) result.Error = "exit " + run.code;
                return result;
            }
            var jsonLine = run.lines.LastOrDefault(l => l != null && l.TrimStart().StartsWith("{", StringComparison.Ordinal));
            if (jsonLine == null)
            {
                result.Error = "no track list data from the converter.";
                return result;
            }
            try
            {
                using var doc = JsonDocument.Parse(jsonLine);
                var rootEl = doc.RootElement;
                if (rootEl.TryGetProperty("package", out var pkg) && pkg.ValueKind == JsonValueKind.String)
                    result.Package = pkg.GetString() ?? "";
                if (rootEl.TryGetProperty("free", out var free) && free.TryGetInt32(out var freeCount))
                    result.Free = freeCount;
                if (rootEl.TryGetProperty("capacity", out var cap) && cap.TryGetInt32(out var capCount))
                    result.Capacity = capCount;
                if (rootEl.TryGetProperty("tracks", out var arr) && arr.ValueKind == JsonValueKind.Array)
                {
                    foreach (var item in arr.EnumerateArray())
                    {
                        var track = new TrackInfo();
                        if (item.TryGetProperty("host", out var host)) track.Host = host.GetString() ?? "";
                        if (item.TryGetProperty("name", out var name)) track.Name = name.GetString() ?? "";
                        if (item.TryGetProperty("artist", out var artist)) track.Artist = artist.GetString() ?? "";
                        if (item.TryGetProperty("album", out var album)) track.Album = album.GetString() ?? "";
                        if (item.TryGetProperty("audio_bytes", out var bytes) &&
                            bytes.ValueKind == JsonValueKind.Number && bytes.TryGetInt64(out var size))
                            track.AudioBytes = size;
                        if (!string.IsNullOrEmpty(track.Host)) result.Tracks.Add(track);
                    }
                }
                result.Ok = true;
                return result;
            }
            catch (Exception ex)
            {
                result.Error = ex.Message;
                return result;
            }
        }

        public static string RemoveTrack(string root, string output, string host, Action<string> progress)
        {
            if (Program.IsGameRunning()) return "Close Stage Tour first.";
            var outputPath = ResolveOutput(root, output);
            var run = RunScript(root, new[] { "--remove", host ?? "", "--out", outputPath }, progress);
            if (run.error != null) return "Remove failed: " + run.error;
            if (run.code == 0)
            {
                var relative = Path.GetRelativePath(root, outputPath);
                if (!File.Exists(outputPath))
                    return "Removed the last custom track. " + relative + " was deleted." + Environment.NewLine +
                           "Stage Tour will use the normal song list.";
                return "Removed the track from " + relative + ".";
            }
            var tail = Tail(run.lines, 6);
            return "Remove failed (exit " + run.code + ")." + (tail.Length > 0 ? Environment.NewLine + tail : "");
        }

        public static string ImportPackages(string root, string output, IEnumerable<string> packages, Action<string> progress)
        {
            if (Program.IsGameRunning()) return "Close Stage Tour first.";
            var outputPath = ResolveOutput(root, output);
            var args = new List<string> { "--merge" };
            args.AddRange(packages);
            args.Add("--out");
            args.Add(outputPath);
            var run = RunScript(root, args, progress);
            if (run.error != null) return "Import failed: " + run.error;
            if (run.code == 0)
            {
                var relative = Path.GetRelativePath(root, outputPath);
                var imported = run.lines.Any(l => l != null && l.StartsWith("imported ", StringComparison.OrdinalIgnoreCase));
                if (!imported)
                    return "No new custom tracks were imported." + Environment.NewLine +
                           "The tracks were already in " + relative + " or the package has none.";
                return "Imported custom tracks into " + relative + "." + Environment.NewLine +
                       "Press PLAY WITH MODS and open Quickplay to play them.";
            }
            var tail = Tail(run.lines, 8);
            return "Import failed (exit " + run.code + ")." + (tail.Length > 0 ? Environment.NewLine + tail : "");
        }

        public sealed class InstrumentModInfo
        {
            public string Rel = "";
            public string Name = "";
            public string DisplayName = "";
            public string Kind = "";
            public string Status = "";
            public string Existing = "";
            public string Reason = "";
            public string PackFolder = "";
            public string PackId = "";
        }

        public sealed class InstrumentScanResult
        {
            public bool Ok;
            public string Error = "";
            public string Folder = "";
            public string Library = "";
            public int Count;
            public int Ready;
            public int Installed;
            public int Duplicate;
            public int Unsupported;
            public readonly List<InstrumentModInfo> Mods = new List<InstrumentModInfo>();
        }

        public static string DefaultInstrumentsFolder(string root) =>
            Path.Combine(root, "Mods", "Instruments");

        /// <summary>Finds the GHWTDE DATA\MODS folder in Documents, if present.</summary>
        public static string FindGhwtdeModFolder()
        {
            var docs = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
            if (string.IsNullOrEmpty(docs)) docs = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            var candidates = new List<string>();
            foreach (var game in new[] { "Guitar Hero World Tour", "Guitar Hero World Tour Definitive Edition", "GHWTDE" })
                candidates.Add(Path.Combine(docs, game, "DATA", "MODS"));
            foreach (var candidate in candidates)
                if (Directory.Exists(candidate)) return candidate;
            try
            {
                foreach (var dir in Directory.EnumerateDirectories(docs))
                {
                    var mods = Path.Combine(dir, "DATA", "MODS");
                    if (Directory.Exists(mods)) return mods;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            return candidates[0];
        }

        public static string ResolveInstrumentFolder(string root, string folder)
        {
            if (string.IsNullOrWhiteSpace(folder)) return "";
            folder = folder.Trim().Trim('"');
            if (Path.IsPathRooted(folder)) return Path.GetFullPath(folder);
            return Path.GetFullPath(Path.Combine(root, folder));
        }

        public static InstrumentScanResult ScanInstruments(string root, string folder, Action<string> progress)
        {
            var result = new InstrumentScanResult();
            var folderPath = ResolveInstrumentFolder(root, folder);
            result.Folder = folderPath;
            result.Library = DefaultInstrumentsFolder(root);
            if (string.IsNullOrEmpty(folderPath))
            {
                result.Error = "Choose the GHWTDE DATA\\MODS folder first.";
                return result;
            }
            var run = RunScript(root, new[] { "--scan-instruments", folderPath, "--library", result.Library, "--json" }, progress);
            if (run.error != null)
            {
                result.Error = run.error;
                return result;
            }
            var jsonLine = run.lines.LastOrDefault(l => l != null && l.TrimStart().StartsWith("{", StringComparison.Ordinal));
            if (jsonLine == null)
            {
                var tail = Tail(run.lines, 4);
                result.Error = string.IsNullOrWhiteSpace(tail) ? "no scan data from the converter (exit " + run.code + ")." : tail;
                return result;
            }

            string Text(JsonElement element, string name)
            {
                return element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
                    ? value.GetString() ?? ""
                    : "";
            }

            int Number(JsonElement element, string name)
            {
                return element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out var number)
                    ? number
                    : 0;
            }

            try
            {
                using var doc = JsonDocument.Parse(jsonLine);
                var rootEl = doc.RootElement;
                result.Ok = rootEl.TryGetProperty("ok", out var ok) && ok.ValueKind == JsonValueKind.True;
                result.Error = Text(rootEl, "error");
                var foundFolder = Text(rootEl, "folder");
                if (foundFolder.Length > 0) result.Folder = foundFolder;
                var foundLibrary = Text(rootEl, "library");
                if (foundLibrary.Length > 0) result.Library = foundLibrary;
                result.Count = Number(rootEl, "count");
                if (rootEl.TryGetProperty("counts", out var counts) && counts.ValueKind == JsonValueKind.Object)
                {
                    result.Ready = Number(counts, "ready");
                    result.Installed = Number(counts, "installed");
                    result.Duplicate = Number(counts, "duplicate");
                    result.Unsupported = Number(counts, "unsupported");
                }
                if (rootEl.TryGetProperty("mods", out var mods) && mods.ValueKind == JsonValueKind.Array)
                {
                    foreach (var item in mods.EnumerateArray())
                    {
                        if (item.ValueKind != JsonValueKind.Object) continue;
                        var mod = new InstrumentModInfo
                        {
                            Rel = Text(item, "rel"),
                            Name = Text(item, "name"),
                            DisplayName = Text(item, "displayName"),
                            Kind = Text(item, "kind"),
                            Status = Text(item, "status"),
                            Existing = Text(item, "existing"),
                            Reason = Text(item, "reason"),
                            PackFolder = Text(item, "packFolder"),
                            PackId = Text(item, "packId")
                        };
                        if (string.IsNullOrEmpty(mod.DisplayName))
                            mod.DisplayName = string.IsNullOrEmpty(mod.Name) ? mod.Rel : mod.Name;
                        result.Mods.Add(mod);
                    }
                }
                if (!result.Ok && string.IsNullOrEmpty(result.Error)) result.Error = "could not scan the mod folder.";
                return result;
            }
            catch (Exception ex)
            {
                result.Ok = false;
                result.Error = ex.Message;
                return result;
            }
        }

        public static string RunInstruments(string root, string folder, bool replace, Action<string> progress)
        {
            if (Program.IsGameRunning()) return "Close Stage Tour first.";
            var folderPath = ResolveInstrumentFolder(root, folder);
            if (string.IsNullOrEmpty(folderPath) || !Directory.Exists(folderPath))
                return "GHWTDE mod folder not found: " + (string.IsNullOrEmpty(folderPath) ? "(none)" : folderPath);
            var library = DefaultInstrumentsFolder(root);
            var args = new List<string> { "--convert-instruments", folderPath, "--library", library };
            if (replace) args.Add("--replace");
            var run = RunScript(root, args, progress);
            if (run.error != null) return "Instrument conversion failed: " + run.error;

            var created = -1;
            var updated = 0;
            var skipped = 0;
            var failed = 0;
            foreach (var line in run.lines)
            {
                if (line == null) continue;
                var match = Regex.Match(line, @"^converted (\d+) new pack\(s\), updated (\d+), skipped (\d+), failed (\d+)\.$");
                if (!match.Success) continue;
                int.TryParse(match.Groups[1].Value, out created);
                int.TryParse(match.Groups[2].Value, out updated);
                int.TryParse(match.Groups[3].Value, out skipped);
                int.TryParse(match.Groups[4].Value, out failed);
            }
            if (run.code == 0 && created >= 0)
            {
                if (created == 0 && updated == 0)
                {
                    return "No new GHWTDE instrument packs to convert." + Environment.NewLine +
                           (skipped > 0
                               ? "All scanned mods are already installed, duplicate or unsupported."
                               : "No GHWTDE instrument mods were found in this folder.");
                }
                var said = new List<string>();
                if (created > 0) said.Add("Converted " + created + " new GHWTDE instrument pack" + (created == 1 ? "" : "s"));
                if (updated > 0) said.Add((said.Count == 0 ? "Rebuilt " : "rebuilt ") + updated + " installed pack" + (updated == 1 ? "" : "s"));
                var message = string.Join(" and ", said) + " in Mods\\Instruments.";
                if (skipped > 0)
                    message += Environment.NewLine + skipped + " mod(s) skipped (already installed, duplicate or unsupported).";
                message += Environment.NewLine + "Start Stage Tour with mods to use the instruments.";
                return message;
            }
            var tail = Tail(run.lines, 8);
            if (created >= 0)
                return "Instrument conversion failed: " + failed + " pack(s) failed, exit " + run.code + "." +
                       (tail.Length > 0 ? Environment.NewLine + tail : "");
            return "Instrument conversion failed (exit " + run.code + ")." +
                   (tail.Length > 0 ? Environment.NewLine + tail : "");
        }
    }

    /// <summary>Installs BepInEx and the Mod Kit plugin into the game folder.</summary>
    public static class Installer
    {
        public const string BepInExUrl =
            "https://builds.bepinex.dev/projects/bepinex_be/793/BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.793%2Bdbc82f0.zip";

        public const string PluginName = "StageTourModKit.dll";

        public static string Install(string root, Action<string> progress)
        {
            if (Program.IsGameRunning()) return "Close Stage Tour first.";

            try
            {
                var zip = Path.Combine(Path.GetTempPath(), "stagetour_bepinex.zip");
                if (!File.Exists(zip) || new FileInfo(zip).Length < 1_000_000)
                {
                    progress("Downloading the mod loader (about 34 MB)...");
                    using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(5) };
                    var bytes = http.GetByteArrayAsync(BepInExUrl).GetAwaiter().GetResult();
                    File.WriteAllBytes(zip, bytes);
                }

                progress("Unpacking the mod loader...");
                ZipFile.ExtractToDirectory(zip, root, true);

                if (!Program.ModLoaderInstalled(root))
                {
                    return "Install failed: BepInEx files are missing after unpacking.";
                }

                progress("Installing the Mod Kit plugin...");
                var plugins = Path.Combine(root, "BepInEx", "plugins");
                Directory.CreateDirectory(plugins);
                var payload = Path.Combine(AppContext.BaseDirectory, PluginName);
                if (File.Exists(payload))
                {
                    File.Copy(payload, Path.Combine(plugins, PluginName), true);
                }
                else
                {
                    progress($"Warning: {PluginName} is not next to the launcher, so no plugin was copied.");
                }

                progress("Creating mod folders...");
                foreach (var kind in new[] { "Songs", "Characters", "Instruments", "Venues", "controls" })
                {
                    Directory.CreateDirectory(Path.Combine(root, "Mods", kind));
                }

                return "Mod support installed. Start the game with mods once to build the input list.\n" +
                       "If the first start shows no mods, start it again: Windows checks the new files on first use.";
            }
            catch (Exception ex)
            {
                return "Install failed: " + ex.Message;
            }
        }
    }

    /// <summary>Checks the website for a newer installer and downloads it.</summary>
    public static class Updater
    {
        public const string DefaultBaseUrl = "https://stde.freebuff.site";
        public const string InstallerName = "StageTourDefinitiveEdition-Setup.exe";

        public sealed class UpdateInfo
        {
            public string Version = "";
            public string Sha256 = "";
            public long Bytes;
            public string Url = "/download";
            public string Filename = InstallerName;
        }

        public sealed class CheckResult
        {
            public bool Ok;
            public string Error = "";
            public UpdateInfo Info;
            public bool Newer;
        }

        public sealed class DownloadResult
        {
            public bool Ok;
            public string Error = "";
            public string Path = "";
        }

        public static string BaseUrl
        {
            get
            {
                var value = Environment.GetEnvironmentVariable("STAGE_TOUR_UPDATE_URL");
                return string.IsNullOrWhiteSpace(value) ? DefaultBaseUrl : value.Trim();
            }
        }

        public static int CompareVersions(string left, string right)
        {
            var a = (left ?? "").Split('.');
            var b = (right ?? "").Split('.');
            var count = Math.Max(a.Length, b.Length);
            for (var i = 0; i < count; i++)
            {
                int x = 0, y = 0;
                if (i < a.Length) int.TryParse(a[i], out x);
                if (i < b.Length) int.TryParse(b[i], out y);
                if (x != y) return x.CompareTo(y);
            }
            return 0;
        }

        public static CheckResult Check()
        {
            var result = new CheckResult();
            try
            {
                using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
                http.DefaultRequestHeaders.TryAddWithoutValidation("User-Agent", "StageTourModLauncher/" + Program.Version);
                http.DefaultRequestHeaders.TryAddWithoutValidation("Cache-Control", "no-cache");
                var baseUrl = BaseUrl.TrimEnd('/');
                var json = http.GetStringAsync(baseUrl + "/version.json").GetAwaiter().GetResult();
                using var doc = JsonDocument.Parse(json);
                var root = doc.RootElement;
                var info = new UpdateInfo();
                if (root.TryGetProperty("version", out var version) && version.ValueKind == JsonValueKind.String)
                    info.Version = (version.GetString() ?? "").Trim();
                if (root.TryGetProperty("sha256", out var sha) && sha.ValueKind == JsonValueKind.String)
                    info.Sha256 = (sha.GetString() ?? "").Trim().ToLowerInvariant();
                if (root.TryGetProperty("bytes", out var bytes) && bytes.ValueKind == JsonValueKind.Number && bytes.TryGetInt64(out var size))
                    info.Bytes = size;
                if (root.TryGetProperty("url", out var url) && url.ValueKind == JsonValueKind.String)
                    info.Url = (url.GetString() ?? "/download").Trim();
                if (root.TryGetProperty("filename", out var filename) && filename.ValueKind == JsonValueKind.String)
                    info.Filename = Path.GetFileName((filename.GetString() ?? InstallerName).Trim());
                if (string.IsNullOrEmpty(info.Version))
                {
                    result.Error = "The update file has no version.";
                    return result;
                }
                if (info.Sha256.Length != 64)
                {
                    result.Error = "The update file has no valid SHA-256.";
                    return result;
                }
                if (string.IsNullOrEmpty(info.Url)) info.Url = "/download";
                if (string.IsNullOrEmpty(info.Filename)) info.Filename = InstallerName;
                result.Info = info;
                result.Newer = CompareVersions(info.Version, Program.Version) > 0;
                result.Ok = true;
                return result;
            }
            catch (Exception ex)
            {
                result.Error = ex.Message;
                return result;
            }
        }

        public static DownloadResult Download(UpdateInfo info, Action<long, long> progress)
        {
            var result = new DownloadResult();
            var filename = Path.GetFileName(info.Filename);
            if (string.IsNullOrEmpty(filename)) filename = InstallerName;
            var path = Path.Combine(Path.GetTempPath(), "StageTourUpdate", filename);
            var temp = path + ".part";
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                var baseUrl = BaseUrl.TrimEnd('/') + "/";
                var url = info.Url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) ||
                          info.Url.StartsWith("https://", StringComparison.OrdinalIgnoreCase)
                    ? info.Url
                    : new Uri(new Uri(baseUrl), info.Url.TrimStart('/')).ToString();
                url += (url.Contains("?") ? "&" : "?") + "v=" + Uri.EscapeDataString(info.Version);
                using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(10) };
                http.DefaultRequestHeaders.TryAddWithoutValidation("User-Agent", "StageTourModLauncher/" + Program.Version);
                http.DefaultRequestHeaders.TryAddWithoutValidation("Cache-Control", "no-cache");
                using var response = http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead).GetAwaiter().GetResult();
                response.EnsureSuccessStatusCode();
                var total = response.Content.Headers.ContentLength ?? info.Bytes;
                if (info.Bytes > 0 && total > 0 && total != info.Bytes)
                {
                    result.Error = "The update file size does not match the website.";
                    return result;
                }
                if (File.Exists(temp)) File.Delete(temp);
                using (var input = response.Content.ReadAsStreamAsync().GetAwaiter().GetResult())
                using (var output = new FileStream(temp, FileMode.Create, FileAccess.Write, FileShare.None))
                using (var hash = SHA256.Create())
                {
                    var buffer = new byte[81920];
                    long done = 0;
                    long lastReport = 0;
                    int read;
                    while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                    {
                        output.Write(buffer, 0, read);
                        hash.TransformBlock(buffer, 0, read, null, 0);
                        done += read;
                        if (done - lastReport >= 1024 * 1024 || done == total)
                        {
                            lastReport = done;
                            progress?.Invoke(done, total);
                        }
                    }
                    hash.TransformFinalBlock(Array.Empty<byte>(), 0, 0);
                    output.Flush();
                    var actual = BitConverter.ToString(hash.Hash).Replace("-", "").ToLowerInvariant();
                    if (info.Bytes > 0 && done != info.Bytes)
                    {
                        result.Error = "The update download is incomplete.";
                        return result;
                    }
                    if (!string.Equals(actual, info.Sha256, StringComparison.OrdinalIgnoreCase))
                    {
                        result.Error = "The update file failed the SHA-256 check.";
                        return result;
                    }
                }
                if (File.Exists(path)) File.Delete(path);
                File.Move(temp, path);
                result.Path = path;
                result.Ok = true;
                return result;
            }
            catch (Exception ex)
            {
                result.Error = ex.Message;
                return result;
            }
            finally
            {
                if (!result.Ok)
                {
                    try { if (File.Exists(temp)) File.Delete(temp); } catch { }
                }
            }
        }

        public static string StartInstaller(string installerPath, string root, int waitPid)
        {
            try
            {
                var info = new ProcessStartInfo
                {
                    FileName = installerPath,
                    WorkingDirectory = root,
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                info.ArgumentList.Add("--silent");
                info.ArgumentList.Add("--target");
                info.ArgumentList.Add(root);
                info.ArgumentList.Add("--wait-pid");
                info.ArgumentList.Add(waitPid.ToString());
                info.ArgumentList.Add("--launch");
                info.ArgumentList.Add("1");
                info.ArgumentList.Add("--notify");
                Process.Start(info);
                return null;
            }
            catch (Exception ex)
            {
                return ex.Message;
            }
        }

        public static string FormatBytes(long bytes)
        {
            if (bytes >= 1024L * 1024L * 1024L) return (bytes / (1024.0 * 1024.0 * 1024.0)).ToString("0.0") + " GB";
            if (bytes >= 1024L * 1024L) return (bytes / (1024.0 * 1024.0)).ToString("0.0") + " MB";
            if (bytes >= 1024L) return (bytes / 1024.0).ToString("0.0") + " KB";
            return bytes + " B";
        }
    }

    /// <summary>Reads the game's input dump and writes Mods\controls\bindings.json.</summary>
    public static class ControlsData
    {
        public class Binding
        {
            public string Map { get; set; }
            public string Action { get; set; }
            public string Path { get; set; }
        }

        public static string ControlsFile(string root) => Path.Combine(root, "Mods", "controls", "bindings.json");

        public static string DumpFile(string root) => Path.Combine(root, "Mods", "controls", "PlayerActions.json");

        /// <summary>Keyboard action per map, taken from the game's dump. Null when the dump is missing.</summary>
        public static List<Binding> Load(string root)
        {
            var dump = DumpFile(root);
            if (!File.Exists(dump)) return null;

            var overrides = LoadOverrides(root);
            var result = new List<Binding>();
            using var doc = JsonDocument.Parse(File.ReadAllText(dump));
            if (!doc.RootElement.TryGetProperty("maps", out var maps)) return result;

            foreach (var map in maps.EnumerateArray())
            {
                if (!map.TryGetProperty("name", out var mapName)) continue;
                if (!map.TryGetProperty("bindings", out var bindings)) continue;

                var seen = new HashSet<string>();
                foreach (var binding in bindings.EnumerateArray())
                {
                    if (!binding.TryGetProperty("action", out var action)) continue;
                    if (!binding.TryGetProperty("path", out var path)) continue;

                    var actionName = action.GetString();
                    var keyPath = path.GetString();
                    if (actionName == null || keyPath == null) continue;
                    if (!keyPath.StartsWith("<Keyboard>", StringComparison.Ordinal)) continue;
                    if (!seen.Add(actionName)) continue;

                    var mapKey = mapName.GetString();
                    if (overrides.TryGetValue(mapKey + "/" + actionName, out var custom)) keyPath = custom;
                    result.Add(new Binding { Map = mapKey, Action = actionName, Path = keyPath });
                }
            }

            return result;
        }

        public static Dictionary<string, string> LoadOverrides(string root)
        {
            var file = ControlsFile(root);
            var result = new Dictionary<string, string>();
            if (!File.Exists(file)) return result;

            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(file));
                foreach (var map in doc.RootElement.EnumerateObject())
                {
                    foreach (var action in map.Value.EnumerateObject())
                    {
                        var value = action.Value.GetString();
                        if (!string.IsNullOrEmpty(value)) result[map.Name + "/" + action.Name] = value;
                    }
                }
            }
            catch
            {
                // A broken file must not stop the launcher.
            }
            return result;
        }

        public static string SaveKey(string root, string mapAction, string keyPath)
        {
            var parts = mapAction.Split('/');
            if (parts.Length != 2) return "Use Map/Action, for example FourLaneGamepad/Lane1";

            var overrides = LoadOverrides(root);
            if (string.IsNullOrEmpty(keyPath) || keyPath == "-") overrides.Remove(mapAction);
            else overrides[mapAction] = keyPath;

            Write(root, overrides);
            return $"Saved {mapAction} = {(string.IsNullOrEmpty(keyPath) ? "default" : keyPath)}";
        }

        public static void Write(string root, Dictionary<string, string> overrides)
        {
            var file = ControlsFile(root);
            Directory.CreateDirectory(Path.GetDirectoryName(file));

            var tree = new SortedDictionary<string, SortedDictionary<string, string>>(StringComparer.Ordinal);
            foreach (var pair in overrides)
            {
                var parts = pair.Key.Split('/');
                if (parts.Length != 2) continue;
                if (!tree.TryGetValue(parts[0], out var actions))
                {
                    actions = new SortedDictionary<string, string>(StringComparer.Ordinal);
                    tree[parts[0]] = actions;
                }
                actions[parts[1]] = pair.Value;
            }

            var options = new JsonSerializerOptions
            {
                WriteIndented = true,
                Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping
            };
            File.WriteAllText(file, JsonSerializer.Serialize(tree, options));
        }

        public static string Describe(string root, string map)
        {
            var bindings = Load(root);
            if (bindings == null) return $"No input dump yet. Start the game with mods once. Missing: {DumpFile(root)}";

            var sb = new StringBuilder();
            foreach (var binding in bindings.Where(b => map == null || b.Map == map))
            {
                sb.AppendLine($"{binding.Map}/{binding.Action} = {binding.Path}");
            }
            return sb.ToString().TrimEnd();
        }

        /// <summary>Windows key to Unity Input System path, or null when the key cannot be mapped.</summary>
        public static string ToKeyPath(Keys key)
        {
            if (key >= Keys.A && key <= Keys.Z) return "<Keyboard>/" + char.ToLowerInvariant((char)('A' + (key - Keys.A)));
            if (key >= Keys.D0 && key <= Keys.D9) return "<Keyboard>/" + (char)('0' + (key - Keys.D0));
            if (key >= Keys.NumPad0 && key <= Keys.NumPad9) return "<Keyboard>/numpad" + (char)('0' + (key - Keys.NumPad0));
            if (key >= Keys.F1 && key <= Keys.F12) return "<Keyboard>/f" + (key - Keys.F1 + 1);

            switch (key)
            {
                case Keys.Space: return "<Keyboard>/space";
                case Keys.Enter: return "<Keyboard>/enter";
                case Keys.Tab: return "<Keyboard>/tab";
                case Keys.Back: return "<Keyboard>/backspace";
                case Keys.CapsLock: return "<Keyboard>/capsLock";
                case Keys.Insert: return "<Keyboard>/insert";
                case Keys.Delete: return "<Keyboard>/delete";
                case Keys.Home: return "<Keyboard>/home";
                case Keys.End: return "<Keyboard>/end";
                case Keys.PageUp: return "<Keyboard>/pageUp";
                case Keys.PageDown: return "<Keyboard>/pageDown";
                case Keys.Left: return "<Keyboard>/leftArrow";
                case Keys.Right: return "<Keyboard>/rightArrow";
                case Keys.Up: return "<Keyboard>/upArrow";
                case Keys.Down: return "<Keyboard>/downArrow";
                case Keys.OemMinus: return "<Keyboard>/minus";
                case Keys.Oemplus: return "<Keyboard>/equals";
                case Keys.OemOpenBrackets: return "<Keyboard>/leftBracket";
                case Keys.OemCloseBrackets: return "<Keyboard>/rightBracket";
                case Keys.OemSemicolon: return "<Keyboard>/semicolon";
                case Keys.OemQuotes: return "<Keyboard>/quote";
                case Keys.Oemcomma: return "<Keyboard>/comma";
                case Keys.OemPeriod: return "<Keyboard>/period";
                case Keys.OemQuestion: return "<Keyboard>/slash";
                case Keys.OemPipe: return "<Keyboard>/backslash";
                case Keys.Oemtilde: return "<Keyboard>/backquote";
                case Keys.ShiftKey: return "<Keyboard>/leftShift";
                case Keys.ControlKey: return "<Keyboard>/leftCtrl";
                case Keys.Menu: return "<Keyboard>/leftAlt";
                case Keys.Multiply: return "<Keyboard>/numpadMultiply";
                case Keys.Add: return "<Keyboard>/numpadPlus";
                case Keys.Subtract: return "<Keyboard>/numpadMinus";
                case Keys.Divide: return "<Keyboard>/numpadDivide";
                case Keys.Decimal: return "<Keyboard>/numpadPeriod";
                default: return null;
            }
        }

        public static string Pretty(string path)
        {
            if (string.IsNullOrEmpty(path)) return "";
            return path.Replace("<Keyboard>/", "").Replace("numpad", "num");
        }
    }

    public class LauncherForm : Form
    {
        private static readonly string[] PageNames = { "Play", "Convert track", "Convert instruments", "Mod folders", "Controls" };
        private readonly string _root;
        private readonly Panel _content = new Panel { Dock = DockStyle.Fill, BackColor = Program.Bg, Padding = new Padding(22) };
        private readonly List<Button> _navButtons = new List<Button>();
        private readonly List<Panel> _pages = new List<Panel>();

        private bool _capturing;
        private Action<Keys> _captureHandler;

        public LauncherForm(string root)
        {
            _root = root;
            Text = "Stage Tour Definitive Edition";
            ClientSize = new Size(980, 700);
            MinimumSize = new Size(880, 620);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Program.Bg;
            ForeColor = Program.Text;
            Font = new Font("Segoe UI", 9.5f);
            AutoScaleMode = AutoScaleMode.Font;
            DoubleBuffered = true;

            _pages.Add(BuildPlayPage());
            _pages.Add(BuildConvertPage());
            _pages.Add(BuildInstrumentsPage());
            _pages.Add(BuildFoldersPage());
            _pages.Add(BuildControlsPage());
            foreach (var page in _pages)
            {
                page.Dock = DockStyle.Fill;
                page.Visible = false;
                _content.Controls.Add(page);
            }

            Controls.Add(_content);
            Controls.Add(BuildSidebar());
            Controls.Add(BuildHeader());
            ShowPage(0);
        }

        protected override bool IsInputKey(Keys keyData) => _capturing || base.IsInputKey(keyData);

        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            if (_capturing)
            {
                var handler = _captureHandler;
                _capturing = false;
                _captureHandler = null;
                handler?.Invoke(keyData & Keys.KeyCode);
                return true;
            }
            return base.ProcessCmdKey(ref msg, keyData);
        }

        private Control BuildHeader()
        {
            var header = new TableLayoutPanel
            {
                Dock = DockStyle.Top,
                Height = 92,
                BackColor = Program.Panel,
                ColumnCount = 2,
                RowCount = 2,
                Padding = new Padding(22, 14, 22, 10)
            };
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 54));
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            header.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
            header.RowStyles.Add(new RowStyle(SizeType.Absolute, 24));

            var mark = Program.LoadLogoMark();
            if (mark != null)
            {
                var logo = new PictureBox
                {
                    Image = mark,
                    SizeMode = PictureBoxSizeMode.Zoom,
                    Dock = DockStyle.Fill,
                    Margin = new Padding(0, 2, 10, 4)
                };
                header.Controls.Add(logo, 0, 0);
                header.SetRowSpan(logo, 2);
            }

            var titleRow = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = false, WrapContents = false, Margin = new Padding(0) };
            titleRow.Controls.Add(new Label
            {
                Text = "STAGE TOUR",
                Font = new Font("Segoe UI Semibold", 19f, FontStyle.Bold),
                ForeColor = Program.Text,
                AutoSize = true,
                Margin = new Padding(0, 0, 12, 0)
            });
            titleRow.Controls.Add(new Label
            {
                Text = "DEFINITIVE EDITION",
                Font = new Font("Segoe UI", 10f, FontStyle.Bold),
                ForeColor = Program.Accent,
                AutoSize = true,
                Margin = new Padding(0, 12, 0, 0)
            });

            var subtitle = new Label
            {
                Text = "Songs, characters, instruments, venues and keys - all from one place.",
                Font = new Font("Segoe UI", 9f),
                ForeColor = Program.Muted,
                Dock = DockStyle.Fill,
                AutoEllipsis = true,
                Margin = new Padding(0)
            };

            header.Controls.Add(titleRow, 1, 0);
            header.Controls.Add(subtitle, 1, 1);
            return header;
        }

        private Control BuildSidebar()
        {
            var bar = new FlowLayoutPanel
            {
                Dock = DockStyle.Left,
                Width = 180,
                BackColor = Program.PanelAlt,
                FlowDirection = FlowDirection.TopDown,
                WrapContents = false,
                Padding = new Padding(12, 18, 12, 12)
            };

            var labels = PageNames;
            for (var i = 0; i < labels.Length; i++)
            {
                var index = i;
                var button = new Button
                {
                    Text = labels[i],
                    Size = new Size(150, 42),
                    TextAlign = ContentAlignment.MiddleLeft,
                    Padding = new Padding(12, 0, 0, 0),
                    FlatStyle = FlatStyle.Flat,
                    BackColor = Program.PanelAlt,
                    ForeColor = Program.Text,
                    Font = new Font("Segoe UI Semibold", 10f),
                    Cursor = Cursors.Hand,
                    Margin = new Padding(0, 0, 0, 6)
                };
                button.FlatAppearance.BorderSize = 0;
                button.Click += (_, _) => ShowPage(index);
                _navButtons.Add(button);
                bar.Controls.Add(button);
            }

            bar.Controls.Add(new Label
            {
                Text = "BepInEx 6 + Mod Kit 0.4.0\nLauncher " + Program.Version,
                ForeColor = Program.Muted,
                Font = new Font("Segoe UI", 8f),
                AutoSize = true,
                Margin = new Padding(2, 18, 0, 0)
            });

            return bar;
        }

        private void ShowPage(int index)
        {
            for (var i = 0; i < _pages.Count; i++) _pages[i].Visible = i == index;
            for (var i = 0; i < _navButtons.Count; i++)
            {
                _navButtons[i].BackColor = i == index ? Program.Accent : Program.PanelAlt;
                _navButtons[i].ForeColor = i == index ? Color.White : Program.Text;
            }
        }

        private static Button Primary(string text, int width = 210)
        {
            var button = new Button
            {
                Text = text,
                Width = width,
                Height = 46,
                FlatStyle = FlatStyle.Flat,
                BackColor = Program.Accent,
                ForeColor = Color.White,
                Font = new Font("Segoe UI Semibold", 10.5f),
                Cursor = Cursors.Hand,
                Margin = new Padding(0, 0, 10, 0)
            };
            button.FlatAppearance.BorderSize = 0;
            return button;
        }

        private static Button Secondary(string text, int width = 150)
        {
            var button = Primary(text, width);
            button.BackColor = Program.PanelAlt;
            button.Font = new Font("Segoe UI", 9.5f);
            return button;
        }

        private static Label Heading(string text) => new Label
        {
            Text = text,
            Font = new Font("Segoe UI Semibold", 13f),
            ForeColor = Program.Text,
            AutoSize = true,
            Margin = new Padding(0, 0, 0, 8)
        };

        private Panel BuildPlayPage()
        {
            var page = new Panel { Padding = new Padding(0) };

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 3
            };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, WrapContents = true, Margin = new Padding(0, 4, 0, 12) };

            var play = Primary("PLAY WITH MODS", 230);
            play.Click += (_, _) =>
            {
                var message = Program.Launch(_root, modded: true);
                if (message.StartsWith("Started", StringComparison.Ordinal)) { Close(); return; }
                MessageBox.Show(message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            };

            var vanilla = Secondary("Play without mods", 200);
            vanilla.Click += (_, _) =>
            {
                var message = Program.Launch(_root, modded: false);
                if (message.StartsWith("Started", StringComparison.Ordinal)) { Close(); return; }
                MessageBox.Show(message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            };

            var log = Secondary("Open log", 120);
            log.Click += (_, _) => OpenPath(Path.Combine(_root, "BepInEx", "LogOutput.log"));

            var refresh = Secondary("Refresh", 110);
            var install = Secondary("Install mod support", 180);
            var update = Secondary("Check for updates", 170);
            buttons.Controls.AddRange(new Control[] { play, vanilla, install, update, log, refresh });

            var status = new Label
            {
                Dock = DockStyle.Fill,
                ForeColor = Program.Muted,
                Font = new Font("Consolas", 9.5f),
                Text = Program.Status(_root),
                Margin = new Padding(0),
                AutoEllipsis = true
            };
            refresh.Click += (_, _) => status.Text = Program.Status(_root);

            install.Click += (_, _) =>
            {
                if (Program.IsGameRunning())
                {
                    MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }

                install.Enabled = false;
                status.Text = "Installing mod support...";
                Task.Run(() => Installer.Install(_root, line =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() => status.Text = line));
                })).ContinueWith(task =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() =>
                    {
                        install.Enabled = true;
                        status.Text = task.Result + Environment.NewLine + Environment.NewLine + Program.Status(_root);
                    }));
                });
            };

            update.Click += (_, _) => CheckForUpdates(update, status);

            layout.Controls.Add(Heading("Start the game"), 0, 0);
            layout.Controls.Add(buttons, 0, 1);
            layout.Controls.Add(status, 0, 2);
            page.Controls.Add(layout);
            return page;
        }

        private void CheckForUpdates(Button button, Label status)
        {
            if (Program.IsGameRunning())
            {
                MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            button.Enabled = false;
            status.Text = "Checking for updates...";
            Task.Run(() => Updater.Check()).ContinueWith(task =>
            {
                if (IsDisposed) return;
                BeginInvoke(new Action(() =>
                {
                    var check = task.Result;
                    if (!check.Ok)
                    {
                        button.Enabled = true;
                        status.Text = "Update check failed: " + check.Error;
                        MessageBox.Show("Update check failed: " + check.Error, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        return;
                    }
                    if (!check.Newer)
                    {
                        button.Enabled = true;
                        status.Text = "You have the latest version (" + Program.Version + ").";
                        MessageBox.Show("You have the latest version (" + Program.Version + ").", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                        return;
                    }

                    var info = check.Info;
                    var answer = MessageBox.Show(
                        "Version " + info.Version + " is available (" + Updater.FormatBytes(info.Bytes) + ")." + Environment.NewLine + Environment.NewLine +
                        "Download and install it now? The launcher will close and open again.",
                        Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                    if (answer != DialogResult.Yes)
                    {
                        button.Enabled = true;
                        status.Text = Program.Status(_root);
                        return;
                    }

                    status.Text = "Downloading update " + info.Version + "...";
                    Task.Run(() => Updater.Download(info, (done, total) =>
                    {
                        if (IsDisposed || !IsHandleCreated) return;
                        try
                        {
                            BeginInvoke(new Action(() => status.Text = "Downloading update " + info.Version + "... " +
                                Updater.FormatBytes(done) + (total > 0 ? " / " + Updater.FormatBytes(total) : "")));
                        }
                        catch { }
                    })).ContinueWith(downloadTask =>
                    {
                        if (IsDisposed) return;
                        BeginInvoke(new Action(() =>
                        {
                            var download = downloadTask.Result;
                            if (!download.Ok)
                            {
                                button.Enabled = true;
                                status.Text = "Update failed: " + download.Error;
                                MessageBox.Show("Update failed: " + download.Error, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                                return;
                            }
                            if (Program.IsGameRunning())
                            {
                                button.Enabled = true;
                                status.Text = "Close Stage Tour first.";
                                MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                                return;
                            }
                            var error = Updater.StartInstaller(download.Path, _root, Process.GetCurrentProcess().Id);
                            if (error != null)
                            {
                                button.Enabled = true;
                                status.Text = "Update failed: " + error;
                                MessageBox.Show("Update failed: " + error, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                                return;
                            }
                            Close();
                        }));
                    });
                }));
            });
        }

        private Panel BuildConvertPage()
        {
            var page = new Panel();

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 8
            };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 45));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 55));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

            var header = new Panel { Dock = DockStyle.Fill, AutoSize = true, Margin = new Padding(0) };
            header.Controls.Add(Heading("Custom tracks"));
            header.Controls.Add(new Label
            {
                Text = "Pick a Clone Hero or YARG song folder, or a Rock Band .con package. Each track is added to the package.",
                ForeColor = Program.Muted,
                AutoSize = true,
                Location = new Point(0, 30)
            });
            header.Height = 56;

            TextBox MakeBox(string text) => new TextBox
            {
                Text = text,
                BackColor = Program.PanelAlt,
                ForeColor = Program.Text,
                BorderStyle = BorderStyle.FixedSingle,
                Dock = DockStyle.Fill,
                Font = new Font("Consolas", 9f),
                Margin = new Padding(0, 4, 8, 4)
            };

            var folderRow = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                ColumnCount = 4,
                RowCount = 1,
                Margin = new Padding(0, 0, 0, 6)
            };
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 108));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 92));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 104));
            folderRow.Controls.Add(new Label
            {
                Text = "Song source",
                ForeColor = Program.Muted,
                AutoSize = true,
                Anchor = AnchorStyles.Left,
                Margin = new Padding(0, 5, 8, 0)
            }, 0, 0);
            var folderBox = MakeBox("");
            folderBox.AllowDrop = true;
            var browseFolder = Secondary("Folder...", 88);
            browseFolder.Height = 31;
            browseFolder.Dock = DockStyle.Fill;
            var browseCon = Secondary("CON file...", 100);
            browseCon.Height = 31;
            browseCon.Dock = DockStyle.Fill;
            folderRow.Controls.Add(folderBox, 1, 0);
            folderRow.Controls.Add(browseFolder, 2, 0);
            folderRow.Controls.Add(browseCon, 3, 0);

            var outputRow = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                ColumnCount = 3,
                RowCount = 1,
                Margin = new Padding(0, 0, 0, 6)
            };
            outputRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 108));
            outputRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            outputRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 92));
            outputRow.Controls.Add(new Label
            {
                Text = "Package file",
                ForeColor = Program.Muted,
                AutoSize = true,
                Anchor = AnchorStyles.Left,
                Margin = new Padding(0, 5, 8, 0)
            }, 0, 0);
            var outputBox = MakeBox(Path.Combine("Mods", "songs_custom.pac"));
            var browseOutput = Secondary("Browse...", 88);
            browseOutput.Height = 31;
            browseOutput.Dock = DockStyle.Fill;
            outputRow.Controls.Add(outputBox, 1, 0);
            outputRow.Controls.Add(browseOutput, 2, 0);

            var notice = new Label
            {
                Text = "Close Stage Tour before adding, importing or removing tracks. Pick a Clone Hero or YARG song folder (notes.chart, notes.mid or song.mid plus audio; song.ini and album art are optional) or a Rock Band .con package. YARG stem names work: song, guitar, rhythm, bass, drums or drums_1-4, vocals or vocals_1-2, keys, crowd, count-in; one full-mix audio file also works. A .con package uses Rock Band MOGG audio; encrypted MOGG types 0x0B to 0x10 are decrypted, album art textures are decoded, and every song in it is converted. Converting the same Name and Artist again replaces that track. Up to 29 tracks fit in one package.",
                ForeColor = Program.Muted,
                AutoSize = true,
                MaximumSize = new Size(650, 0),
                Margin = new Padding(0, 0, 0, 8)
            };

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, WrapContents = false, Margin = new Padding(0, 2, 0, 6) };
            var convert = Primary("Convert track", 140);
            convert.Height = 40;
            var removeButton = Secondary("Remove selected", 138);
            removeButton.Height = 40;
            removeButton.Enabled = false;
            var importButton = Secondary("Import package...", 142);
            importButton.Height = 40;
            var openFolder = Secondary("Open Mods folder", 140);
            openFolder.Height = 40;
            buttons.Controls.AddRange(new Control[] { convert, removeButton, importButton, openFolder });

            var log = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                WordWrap = false,
                Dock = DockStyle.Fill,
                BackColor = Program.Panel,
                ForeColor = Program.Text,
                Font = new Font("Consolas", 8.5f),
                BorderStyle = BorderStyle.None,
                Margin = new Padding(0, 0, 0, 6)
            };

            var status = new Label
            {
                Text = "Choose a song folder, then click Convert track.",
                ForeColor = Program.Muted,
                Dock = DockStyle.Fill,
                AutoEllipsis = true,
                Height = 22,
                Margin = new Padding(0)
            };

            var libraryTitle = new Label
            {
                Text = "Custom tracks in the package",
                ForeColor = Program.Muted,
                Dock = DockStyle.Fill,
                AutoEllipsis = true,
                TextAlign = ContentAlignment.MiddleLeft,
                Margin = new Padding(0, 0, 8, 2)
            };
            var refreshButton = Secondary("Refresh", 88);
            refreshButton.Height = 28;
            refreshButton.Dock = DockStyle.Fill;
            refreshButton.Margin = new Padding(0, 0, 0, 2);
            var trackList = new ListBox
            {
                Dock = DockStyle.Fill,
                BackColor = Program.Panel,
                ForeColor = Program.Text,
                Font = new Font("Segoe UI", 9.5f),
                BorderStyle = BorderStyle.None,
                IntegralHeight = false,
                Margin = new Padding(0, 2, 0, 6)
            };
            var library = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 2,
                RowCount = 2,
                Margin = new Padding(0, 0, 0, 6)
            };
            library.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            library.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 88));
            library.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            library.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            library.Controls.Add(libraryTitle, 0, 0);
            library.Controls.Add(refreshButton, 1, 0);
            library.Controls.Add(trackList, 0, 1);
            library.SetColumnSpan(trackList, 2);

            layout.Controls.Add(header, 0, 0);
            layout.Controls.Add(folderRow, 0, 1);
            layout.Controls.Add(outputRow, 0, 2);
            layout.Controls.Add(notice, 0, 3);
            layout.Controls.Add(buttons, 0, 4);
            layout.Controls.Add(library, 0, 5);
            layout.Controls.Add(log, 0, 6);
            layout.Controls.Add(status, 0, 7);
            page.Controls.Add(layout);

            var shownTracks = new List<ConverterData.TrackInfo>();

            void SetBusy(bool busy)
            {
                convert.Enabled = !busy;
                browseFolder.Enabled = !busy;
                browseOutput.Enabled = !busy;
                removeButton.Enabled = !busy && shownTracks.Count > 0;
                importButton.Enabled = !busy;
                refreshButton.Enabled = !busy;
            }

            void AppendLine(string line)
            {
                if (IsDisposed || string.IsNullOrEmpty(line)) return;
                if (InvokeRequired)
                {
                    BeginInvoke(new Action(() => AppendLine(line)));
                    return;
                }
                if (log.IsDisposed) return;
                log.AppendText(line + Environment.NewLine);
                log.SelectionStart = log.TextLength;
                log.ScrollToCaret();
            }

            void LoadLibrary(string outputPath)
            {
                var relative = Path.GetRelativePath(_root, outputPath);
                var display = relative.StartsWith("..", StringComparison.Ordinal) ? outputPath : relative;
                Task.Run(() => ConverterData.ListTracks(_root, outputPath)).ContinueWith(task =>
                {
                    if (IsDisposed || !IsHandleCreated) return;
                    BeginInvoke(new Action(() =>
                    {
                        if (IsDisposed) return;
                        var selectedHost = trackList.SelectedIndex >= 0 && trackList.SelectedIndex < shownTracks.Count
                            ? shownTracks[trackList.SelectedIndex].Host
                            : null;
                        var result = task.IsFaulted
                            ? new ConverterData.TrackListResult
                            {
                                Ok = false,
                                Error = task.Exception?.GetBaseException().Message ?? "Could not read the package."
                            }
                            : task.Result;
                        trackList.BeginUpdate();
                        trackList.Items.Clear();
                        shownTracks.Clear();
                        if (!result.Ok)
                        {
                            libraryTitle.Text = display + ": could not read the package";
                            trackList.Items.Add("Could not read the package: " + result.Error);
                            trackList.EndUpdate();
                            removeButton.Enabled = false;
                            return;
                        }
                        shownTracks.AddRange(result.Tracks);
                        if (shownTracks.Count == 0)
                        {
                            trackList.Items.Add("No custom tracks yet. Convert a song or import a package to add one.");
                        }
                        else
                        {
                            for (var i = 0; i < shownTracks.Count; i++)
                            {
                                var track = shownTracks[i];
                                trackList.Items.Add($"{i + 1}. {track.Name} - {track.Artist}   [{track.Host}]");
                            }
                        }
                        libraryTitle.Text = $"{display}: {result.Tracks.Count} track{(result.Tracks.Count == 1 ? "" : "s")}, {result.Free} of {result.Capacity} slots free";
                        for (var i = 0; i < shownTracks.Count; i++)
                        {
                            if (shownTracks[i].Host == selectedHost)
                            {
                                trackList.SelectedIndex = i;
                                break;
                            }
                        }
                        trackList.EndUpdate();
                        removeButton.Enabled = shownTracks.Count > 0 && convert.Enabled;
                    }));
                });
            }

            browseFolder.Click += (_, _) =>
            {
                using var dialog = new FolderBrowserDialog
                {
                    Description = "Choose a Clone Hero or YARG song folder",
                    UseDescriptionForTitle = true,
                    ShowNewFolderButton = false
                };
                var current = ConverterData.ResolveInput(_root, folderBox.Text);
                if (!string.IsNullOrEmpty(current) && Directory.Exists(current)) dialog.InitialDirectory = current;
                else if (!string.IsNullOrEmpty(current) && File.Exists(current) && Directory.Exists(Path.GetDirectoryName(current))) dialog.InitialDirectory = Path.GetDirectoryName(current);
                else dialog.InitialDirectory = ConverterData.DefaultFolder(_root);
                if (dialog.ShowDialog(this) == DialogResult.OK) folderBox.Text = dialog.SelectedPath;
            };

            browseCon.Click += (_, _) =>
            {
                using var dialog = new OpenFileDialog
                {
                    Title = "Choose a Rock Band .con package",
                    Filter = "Rock Band CON package (*.con)|*.con|All files (*.*)|*.*",
                    CheckFileExists = true,
                    Multiselect = false
                };
                var current = ConverterData.ResolveInput(_root, folderBox.Text);
                if (!string.IsNullOrEmpty(current) && Directory.Exists(current)) dialog.InitialDirectory = current;
                else if (!string.IsNullOrEmpty(current) && File.Exists(current) && Directory.Exists(Path.GetDirectoryName(current))) dialog.InitialDirectory = Path.GetDirectoryName(current);
                else dialog.InitialDirectory = ConverterData.DefaultFolder(_root);
                if (dialog.ShowDialog(this) == DialogResult.OK) folderBox.Text = dialog.FileName;
            };

            folderBox.DragEnter += (_, e) =>
            {
                if (e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy;
            };
            folderBox.DragDrop += (_, e) =>
            {
                if (!e.Data.GetDataPresent(DataFormats.FileDrop)) return;
                var files = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (files != null && files.Length > 0 && ConverterData.IsInputPath(files[0])) folderBox.Text = files[0];
            };

            browseOutput.Click += (_, _) =>
            {
                var mods = Path.Combine(_root, "Mods");
                Directory.CreateDirectory(mods);
                using var dialog = new SaveFileDialog
                {
                    Title = "Choose the STAGE TOUR package file",
                    Filter = "STAGE TOUR package (*.pac)|*.pac",
                    InitialDirectory = mods,
                    FileName = Path.GetFileName(ConverterData.ResolveOutput(_root, outputBox.Text)),
                    OverwritePrompt = true
                };
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                var relative = Path.GetRelativePath(_root, dialog.FileName);
                outputBox.Text = relative.StartsWith("..", StringComparison.Ordinal) ? dialog.FileName : relative;
                LoadLibrary(dialog.FileName);
            };

            openFolder.Click += (_, _) => OpenFolder(Path.Combine(_root, "Mods"));

            convert.Click += (_, _) =>
            {
                if (Program.IsGameRunning())
                {
                    MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                var resolvedFolder = ConverterData.ResolveInput(_root, folderBox.Text);
                if (string.IsNullOrEmpty(resolvedFolder) || !ConverterData.IsInputPath(resolvedFolder))
                {
                    MessageBox.Show("Choose a Clone Hero or YARG song folder or a Rock Band .con file first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                var resolvedOutput = ConverterData.ResolveOutput(_root, outputBox.Text);
                var relativeOutput = Path.GetRelativePath(_root, resolvedOutput);
                folderBox.Text = resolvedFolder;
                outputBox.Text = relativeOutput.StartsWith("..", StringComparison.Ordinal) ? resolvedOutput : relativeOutput;

                SetBusy(true);
                log.Clear();
                status.Text = "Converting... this can take a few minutes.";
                status.ForeColor = Program.Accent;
                var started = DateTime.Now;

                Task.Run(() => ConverterData.Run(_root, resolvedFolder, resolvedOutput, line =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() =>
                    {
                        if (log.IsDisposed) return;
                        log.AppendText(line + Environment.NewLine);
                        log.SelectionStart = log.TextLength;
                        log.ScrollToCaret();
                    }));
                })).ContinueWith(task =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() =>
                    {
                        SetBusy(false);
                        var message = task.IsFaulted
                            ? "Conversion failed: " + task.Exception?.GetBaseException().Message
                            : task.Result;
                        var elapsed = Math.Max(0, (int)(DateTime.Now - started).TotalSeconds);
                        if (!log.IsDisposed)
                        {
                            if (log.TextLength > 0 && !log.Text.EndsWith(Environment.NewLine, StringComparison.Ordinal)) log.AppendText(Environment.NewLine);
                            log.AppendText(message + Environment.NewLine);
                            log.SelectionStart = log.TextLength;
                            log.ScrollToCaret();
                        }
                        var ok = message.StartsWith("Converted", StringComparison.Ordinal);
                        var first = message.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                        status.Text = (first.Length > 0 ? first[0] : message) + (ok ? $" ({elapsed}s)" : "");
                        status.ForeColor = ok ? Program.Accent : Program.Text;
                        LoadLibrary(resolvedOutput);
                    }));
                });
            };

            removeButton.Click += (_, _) =>
            {
                if (Program.IsGameRunning())
                {
                    MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                var index = trackList.SelectedIndex;
                if (index < 0 || index >= shownTracks.Count)
                {
                    MessageBox.Show("Select a track in the list first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                var track = shownTracks[index];
                var answer = MessageBox.Show($"Remove {track.Name} - {track.Artist} from the package?", "Remove custom track",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                if (answer != DialogResult.Yes) return;
                var resolvedOutput = ConverterData.ResolveOutput(_root, outputBox.Text);
                SetBusy(true);
                status.Text = "Removing track...";
                status.ForeColor = Program.Accent;
                Task.Run(() => ConverterData.RemoveTrack(_root, resolvedOutput, track.Host, AppendLine)).ContinueWith(task =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() =>
                    {
                        if (IsDisposed) return;
                        SetBusy(false);
                        var message = task.IsFaulted
                            ? "Remove failed: " + task.Exception?.GetBaseException().Message
                            : task.Result;
                        AppendLine(message);
                        var ok = message.StartsWith("Removed", StringComparison.Ordinal);
                        var first = message.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                        status.Text = first.Length > 0 ? first[0] : message;
                        status.ForeColor = ok ? Program.Accent : Program.Text;
                        LoadLibrary(resolvedOutput);
                    }));
                });
            };

            importButton.Click += (_, _) =>
            {
                if (Program.IsGameRunning())
                {
                    MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                var resolvedOutput = ConverterData.ResolveOutput(_root, outputBox.Text);
                var mods = Path.Combine(_root, "Mods");
                using var dialog = new OpenFileDialog
                {
                    Title = "Import custom tracks from package files",
                    Filter = "STAGE TOUR package (*.pac)|*.pac",
                    InitialDirectory = Directory.Exists(mods) ? mods : _root,
                    Multiselect = true
                };
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                var files = dialog.FileNames
                    .Where(f => !string.Equals(Path.GetFullPath(f), Path.GetFullPath(resolvedOutput), StringComparison.OrdinalIgnoreCase))
                    .ToArray();
                if (files.Length == 0)
                {
                    MessageBox.Show("Choose a package file other than the output package.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                SetBusy(true);
                status.Text = "Importing custom tracks...";
                status.ForeColor = Program.Accent;
                Task.Run(() => ConverterData.ImportPackages(_root, resolvedOutput, files, AppendLine)).ContinueWith(task =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() =>
                    {
                        if (IsDisposed) return;
                        SetBusy(false);
                        var message = task.IsFaulted
                            ? "Import failed: " + task.Exception?.GetBaseException().Message
                            : task.Result;
                        AppendLine(message);
                        var ok = message.StartsWith("Imported", StringComparison.Ordinal) ||
                                 message.StartsWith("No new", StringComparison.Ordinal);
                        var first = message.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                        status.Text = first.Length > 0 ? first[0] : message;
                        status.ForeColor = ok ? Program.Accent : Program.Text;
                        LoadLibrary(resolvedOutput);
                    }));
                });
            };

            refreshButton.Click += (_, _) => LoadLibrary(ConverterData.ResolveOutput(_root, outputBox.Text));
            Shown += (_, _) => LoadLibrary(ConverterData.ResolveOutput(_root, outputBox.Text));

            return page;
        }

        private Panel BuildInstrumentsPage()
        {
            var page = new Panel();

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 8
            };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 55));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 45));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

            var header = new Panel { Dock = DockStyle.Fill, AutoSize = true, Margin = new Padding(0) };
            header.Controls.Add(Heading("Convert instruments"));
            header.Controls.Add(new Label
            {
                Text = "Convert Guitar Hero World Tour Definitive Edition instrument mods into Stage Tour instrument packs. Only GHWTDE mods work.",
                ForeColor = Program.Muted,
                AutoSize = true,
                MaximumSize = new Size(650, 0),
                Location = new Point(0, 30)
            });
            header.Height = 68;

            TextBox MakeBox(string text) => new TextBox
            {
                Text = text,
                BackColor = Program.PanelAlt,
                ForeColor = Program.Text,
                BorderStyle = BorderStyle.FixedSingle,
                Dock = DockStyle.Fill,
                Font = new Font("Consolas", 9f),
                Margin = new Padding(0, 4, 8, 4)
            };

            var folderRow = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                ColumnCount = 4,
                RowCount = 1,
                Margin = new Padding(0, 0, 0, 6)
            };
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 108));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 92));
            folderRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 84));
            folderRow.Controls.Add(new Label
            {
                Text = "GHWTDE mods",
                ForeColor = Program.Muted,
                AutoSize = true,
                Anchor = AnchorStyles.Left,
                Margin = new Padding(0, 5, 8, 0)
            }, 0, 0);
            var folderBox = MakeBox(ConverterData.FindGhwtdeModFolder());
            folderBox.AllowDrop = true;
            var browseFolder = Secondary("Browse...", 88);
            browseFolder.Height = 31;
            browseFolder.Dock = DockStyle.Fill;
            var scanButton = Secondary("Scan", 80);
            scanButton.Height = 31;
            scanButton.Dock = DockStyle.Fill;
            folderRow.Controls.Add(folderBox, 1, 0);
            folderRow.Controls.Add(browseFolder, 2, 0);
            folderRow.Controls.Add(scanButton, 3, 0);

            var optionsRow = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, 4) };
            var replaceBox = new CheckBox
            {
                Text = "Rebuild installed packs (overwrites model and textures; keeps manifest and src)",
                AutoSize = true,
                ForeColor = Program.Text,
                BackColor = Program.Bg,
                FlatStyle = FlatStyle.Flat,
                Margin = new Padding(0, 2, 0, 0)
            };
            optionsRow.Controls.Add(replaceBox);

            var summaryLabel = new Label
            {
                Text = "Looking for the GHWTDE mod folder...",
                ForeColor = Program.Muted,
                Dock = DockStyle.Fill,
                AutoEllipsis = true,
                Height = 24,
                Margin = new Padding(0, 0, 0, 4)
            };

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, WrapContents = false, Margin = new Padding(0, 2, 0, 6) };
            var convertButton = Primary("Convert instruments", 172);
            convertButton.Height = 40;
            convertButton.Enabled = false;
            var refreshButton = Secondary("Refresh", 100);
            refreshButton.Height = 40;
            var openFolder = Secondary("Open Instruments folder", 180);
            openFolder.Height = 40;
            buttons.Controls.AddRange(new Control[] { convertButton, refreshButton, openFolder });

            var modList = new ListView
            {
                Dock = DockStyle.Fill,
                View = View.Details,
                FullRowSelect = true,
                MultiSelect = false,
                HideSelection = false,
                HeaderStyle = ColumnHeaderStyle.Nonclickable,
                BackColor = Program.Panel,
                ForeColor = Program.Text,
                BorderStyle = BorderStyle.None,
                Font = new Font("Segoe UI", 9.5f),
                Margin = new Padding(0, 0, 0, 6)
            };
            modList.Columns.Add("Status", 84);
            modList.Columns.Add("Type", 66);
            modList.Columns.Add("Instrument", 230);
            modList.Columns.Add("Pack / note", 250);

            var log = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                WordWrap = false,
                Dock = DockStyle.Fill,
                BackColor = Program.Panel,
                ForeColor = Program.Text,
                Font = new Font("Consolas", 8.5f),
                BorderStyle = BorderStyle.None,
                Margin = new Padding(0, 0, 0, 6)
            };

            var status = new Label
            {
                Text = "Looking for the GHWTDE mod folder...",
                ForeColor = Program.Muted,
                Dock = DockStyle.Fill,
                AutoEllipsis = true,
                Height = 22,
                Margin = new Padding(0)
            };

            layout.Controls.Add(header, 0, 0);
            layout.Controls.Add(folderRow, 0, 1);
            layout.Controls.Add(optionsRow, 0, 2);
            layout.Controls.Add(summaryLabel, 0, 3);
            layout.Controls.Add(buttons, 0, 4);
            layout.Controls.Add(modList, 0, 5);
            layout.Controls.Add(log, 0, 6);
            layout.Controls.Add(status, 0, 7);
            page.Controls.Add(layout);

            var mods = new List<ConverterData.InstrumentModInfo>();
            var scanResult = new ConverterData.InstrumentScanResult();
            var scannedFolder = "";
            var busy = false;
            var autoScanned = false;

            bool CanConvert()
            {
                if (busy || scanResult == null || !scanResult.Ok) return false;
                var folder = ConverterData.ResolveInstrumentFolder(_root, folderBox.Text).TrimEnd('\\', '/');
                if (string.IsNullOrEmpty(folder) || !Directory.Exists(folder)) return false;
                if (!string.Equals(folder, scannedFolder, StringComparison.OrdinalIgnoreCase)) return false;
                return scanResult.Ready > 0 || (replaceBox.Checked && scanResult.Installed > 0);
            }

            void AppendLine(string line)
            {
                if (IsDisposed || string.IsNullOrEmpty(line)) return;
                if (InvokeRequired)
                {
                    BeginInvoke(new Action(() => AppendLine(line)));
                    return;
                }
                if (log.IsDisposed) return;
                log.AppendText(line + Environment.NewLine);
                log.SelectionStart = log.TextLength;
                log.ScrollToCaret();
            }

            void SetBusy(bool value)
            {
                busy = value;
                browseFolder.Enabled = !value;
                scanButton.Enabled = !value;
                refreshButton.Enabled = !value;
                openFolder.Enabled = !value;
                replaceBox.Enabled = !value;
                modList.Enabled = !value;
                convertButton.Enabled = !value && CanConvert();
            }

            void ShowScan(ConverterData.InstrumentScanResult result)
            {
                scanResult = result ?? new ConverterData.InstrumentScanResult();
                scannedFolder = "";
                mods.Clear();
                modList.BeginUpdate();
                modList.Items.Clear();
                if (!scanResult.Ok)
                {
                    summaryLabel.Text = "Could not scan the mod folder.";
                    summaryLabel.ForeColor = Program.Muted;
                    if (!string.IsNullOrEmpty(scanResult.Error))
                        modList.Items.Add(new ListViewItem(new[] { "Error", "", scanResult.Error, "" }));
                    modList.EndUpdate();
                    convertButton.Enabled = false;
                    return;
                }
                scannedFolder = (scanResult.Folder ?? "").TrimEnd('\\', '/');
                mods.AddRange(scanResult.Mods);
                foreach (var mod in mods)
                {
                    var statusText = mod.Status == "ready" ? "Ready"
                        : mod.Status == "installed" ? "Installed"
                        : mod.Status == "duplicate" ? "Duplicate" : "Unsupported";
                    var typeText = mod.Kind == "guitar" ? "Guitar"
                        : mod.Kind == "bass" ? "Bass"
                        : mod.Kind == "drum" ? "Drum set" : mod.Kind;
                    var note = "";
                    if (mod.Status == "installed")
                        note = "-> " + (string.IsNullOrEmpty(mod.Existing) ? mod.PackFolder : mod.Existing);
                    else if (mod.Status == "ready")
                        note = "-> " + mod.PackFolder;
                    else if (!string.IsNullOrEmpty(mod.Reason))
                        note = mod.Reason;
                    else if (!string.IsNullOrEmpty(mod.PackFolder))
                        note = "-> " + mod.PackFolder;
                    var item = new ListViewItem(new[] { statusText, typeText, mod.DisplayName, note });
                    if (mod.Status == "ready") item.ForeColor = Program.Accent;
                    else if (mod.Status == "installed") item.ForeColor = Program.Text;
                    else item.ForeColor = Program.Muted;
                    modList.Items.Add(item);
                }
                modList.EndUpdate();
                var library = string.IsNullOrEmpty(scanResult.Library) ? ConverterData.DefaultInstrumentsFolder(_root) : scanResult.Library;
                var libraryRelative = Path.GetRelativePath(_root, library);
                var libraryDisplay = libraryRelative.StartsWith("..", StringComparison.Ordinal) ? library : libraryRelative;
                if (scanResult.Count == 0)
                    summaryLabel.Text = "No instrument.ini files found in this folder. Choose the GHWTDE DATA\\MODS folder.";
                else
                    summaryLabel.Text = $"{scanResult.Count} mod(s): {scanResult.Ready} ready, {scanResult.Installed} installed, {scanResult.Duplicate} duplicate, {scanResult.Unsupported} unsupported.  Library: {libraryDisplay}";
                summaryLabel.ForeColor = Program.Muted;
                convertButton.Enabled = !busy && CanConvert();
            }

            void RunScan(bool updateStatus)
            {
                if (busy) return;
                var folder = ConverterData.ResolveInstrumentFolder(_root, folderBox.Text);
                if (string.IsNullOrEmpty(folder) || !Directory.Exists(folder))
                {
                    ShowScan(new ConverterData.InstrumentScanResult
                    {
                        Ok = false,
                        Folder = folder,
                        Error = string.IsNullOrEmpty(folder) ? "Choose the GHWTDE DATA\\MODS folder." : "GHWTDE mod folder not found: " + folder
                    });
                    if (updateStatus)
                    {
                        status.Text = "GHWTDE mod folder not found. Browse to the DATA\\MODS folder inside your Documents folder.";
                        status.ForeColor = Program.Muted;
                    }
                    return;
                }
                folderBox.Text = folder;
                SetBusy(true);
                summaryLabel.Text = "Scanning for GHWTDE instruments...";
                summaryLabel.ForeColor = Program.Muted;
                if (updateStatus)
                {
                    status.Text = "Scanning for GHWTDE instruments...";
                    status.ForeColor = Program.Accent;
                }
                Task.Run(() => ConverterData.ScanInstruments(_root, folder, null)).ContinueWith(task =>
                {
                    if (IsDisposed || !IsHandleCreated) return;
                    BeginInvoke(new Action(() =>
                    {
                        if (IsDisposed) return;
                        var result = task.IsFaulted
                            ? new ConverterData.InstrumentScanResult
                            {
                                Ok = false,
                                Error = task.Exception?.GetBaseException().Message ?? "Could not scan the mod folder."
                            }
                            : task.Result;
                        SetBusy(false);
                        ShowScan(result);
                        if (!updateStatus) return;
                        if (!result.Ok)
                        {
                            status.Text = "Scan failed: " + result.Error;
                            status.ForeColor = Program.Text;
                        }
                        else if (result.Count == 0)
                        {
                            status.Text = "No GHWTDE instrument mods found.";
                            status.ForeColor = Program.Muted;
                        }
                        else if (result.Ready > 0)
                        {
                            status.Text = result.Ready + (result.Ready == 1 ? " mod is ready to convert." : " mods are ready to convert.");
                            status.ForeColor = Program.Accent;
                        }
                        else if (replaceBox.Checked && result.Installed > 0)
                        {
                            status.Text = result.Installed + (result.Installed == 1 ? " installed mod can be rebuilt." : " installed mods can be rebuilt.");
                            status.ForeColor = Program.Accent;
                        }
                        else
                        {
                            status.Text = "All scanned mods are already installed.";
                            status.ForeColor = Program.Muted;
                        }
                    }));
                });
            }

            folderBox.TextChanged += (_, _) =>
            {
                if (!busy) convertButton.Enabled = CanConvert();
            };
            folderBox.KeyDown += (_, e) =>
            {
                if (e.KeyCode != Keys.Enter) return;
                e.SuppressKeyPress = true;
                RunScan(true);
            };
            folderBox.DragEnter += (_, e) =>
            {
                if (e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy;
            };
            folderBox.DragDrop += (_, e) =>
            {
                if (!e.Data.GetDataPresent(DataFormats.FileDrop)) return;
                var files = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (files == null || files.Length == 0 || !Directory.Exists(files[0])) return;
                folderBox.Text = files[0];
                RunScan(true);
            };

            browseFolder.Click += (_, _) =>
            {
                if (busy) return;
                using var dialog = new FolderBrowserDialog
                {
                    Description = "Choose the Guitar Hero World Tour Definitive Edition DATA\\MODS folder",
                    UseDescriptionForTitle = true,
                    ShowNewFolderButton = false
                };
                var current = ConverterData.ResolveInstrumentFolder(_root, folderBox.Text);
                if (!string.IsNullOrEmpty(current) && Directory.Exists(current)) dialog.InitialDirectory = current;
                else
                {
                    var docs = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
                    if (Directory.Exists(docs)) dialog.InitialDirectory = docs;
                }
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                folderBox.Text = dialog.SelectedPath;
                RunScan(true);
            };

            scanButton.Click += (_, _) => RunScan(true);
            refreshButton.Click += (_, _) => RunScan(true);
            openFolder.Click += (_, _) => OpenFolder(ConverterData.DefaultInstrumentsFolder(_root));

            replaceBox.CheckedChanged += (_, _) =>
            {
                if (busy) return;
                convertButton.Enabled = CanConvert();
                if (!scanResult.Ok) return;
                if (scanResult.Ready > 0)
                {
                    status.Text = scanResult.Ready + (scanResult.Ready == 1 ? " mod is ready to convert." : " mods are ready to convert.");
                    status.ForeColor = Program.Accent;
                }
                else if (replaceBox.Checked && scanResult.Installed > 0)
                {
                    status.Text = scanResult.Installed + (scanResult.Installed == 1 ? " installed mod can be rebuilt." : " installed mods can be rebuilt.");
                    status.ForeColor = Program.Accent;
                }
                else
                {
                    status.Text = "All scanned mods are already installed.";
                    status.ForeColor = Program.Muted;
                }
            };

            convertButton.Click += (_, _) =>
            {
                if (busy) return;
                if (Program.IsGameRunning())
                {
                    MessageBox.Show("Close Stage Tour first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                var folder = ConverterData.ResolveInstrumentFolder(_root, folderBox.Text);
                if (string.IsNullOrEmpty(folder) || !Directory.Exists(folder))
                {
                    MessageBox.Show("Choose the GHWTDE DATA\\MODS folder first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                var replace = replaceBox.Checked;
                if (scanResult == null || !scanResult.Ok ||
                    !string.Equals(folder.TrimEnd('\\', '/'), scannedFolder, StringComparison.OrdinalIgnoreCase))
                {
                    MessageBox.Show("Scan the mod folder first.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                if (replace)
                {
                    if (scanResult.Installed == 0)
                    {
                        MessageBox.Show("No installed packs match this mod folder. Clear the rebuild option to convert new mods.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                        return;
                    }
                    var extra = scanResult.Ready > 0 ? $"\n\n{scanResult.Ready} new mod(s) will also be converted." : "";
                    var answer = MessageBox.Show(
                        $"{scanResult.Installed} installed mod(s) match packs in Mods\\Instruments. Rebuild these packs with the current GHWTDE models and textures?{extra}\n\nThe pack manifest.json and src folder stay.",
                        "Rebuild installed packs", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                    if (answer != DialogResult.Yes) return;
                }
                else if (scanResult.Ready == 0)
                {
                    MessageBox.Show("No new GHWTDE instruments to convert. All scanned mods are already installed, duplicate or unsupported.\n\nTick 'Rebuild installed packs' to refresh matched packs.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }

                folderBox.Text = folder;
                SetBusy(true);
                log.Clear();
                status.Text = replace ? "Rebuilding installed GHWTDE instruments..." : "Converting GHWTDE instruments...";
                status.ForeColor = Program.Accent;
                var started = DateTime.Now;
                Task.Run(() => ConverterData.RunInstruments(_root, folder, replace, line =>
                {
                    if (IsDisposed) return;
                    BeginInvoke(new Action(() => AppendLine(line)));
                })).ContinueWith(task =>
                {
                    if (IsDisposed || !IsHandleCreated) return;
                    BeginInvoke(new Action(() =>
                    {
                        if (IsDisposed) return;
                        var message = task.IsFaulted
                            ? "Instrument conversion failed: " + (task.Exception?.GetBaseException().Message ?? "unknown error")
                            : task.Result;
                        var elapsed = Math.Max(0, (int)(DateTime.Now - started).TotalSeconds);
                        AppendLine(message);
                        var ok = message.StartsWith("Converted", StringComparison.Ordinal) ||
                                 message.StartsWith("Rebuilt", StringComparison.Ordinal) ||
                                 message.StartsWith("No new", StringComparison.Ordinal);
                        var first = message.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                        status.Text = (first.Length > 0 ? first[0] : message) + (ok ? $" ({elapsed}s)" : "");
                        status.ForeColor = ok ? Program.Accent : Program.Text;
                        SetBusy(false);
                        RunScan(false);
                    }));
                });
            };

            page.VisibleChanged += (_, _) =>
            {
                if (!page.Visible || autoScanned) return;
                autoScanned = true;
                RunScan(true);
            };

            return page;
        }

        private Panel BuildFoldersPage()
        {
            var page = new Panel();

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 7
            };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.Controls.Add(Heading("Where each mod goes"), 0, 0);

            var rows = new[]
            {
                ("Songs", Path.Combine(_root, "Mods", "Songs"), "manifest.json"),
                ("Characters", Path.Combine(_root, "Mods", "Characters"), "manifest.json"),
                ("Instruments", Path.Combine(_root, "Mods", "Instruments"), "manifest.json"),
                ("Venues", Path.Combine(_root, "Mods", "Venues"), "manifest.json"),
                ("Controls", Path.Combine(_root, "Mods", "controls"), "bindings.json"),
                ("Plugins", Path.Combine(_root, "BepInEx", "plugins"), "*.dll")
            };

            var index = 1;
            foreach (var (name, path, pattern) in rows)
            {
                layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 64));

                var row = new Panel { Dock = DockStyle.Fill, BackColor = Program.Panel, Margin = new Padding(0, 0, 0, 6) };

                var count = Directory.Exists(path) ? Program.CountFiles(path, pattern) : 0;
                var title = new Label
                {
                    Text = name + (count > 0 ? $"   ({count} found)" : ""),
                    Font = new Font("Segoe UI Semibold", 10f),
                    ForeColor = Program.Text,
                    Dock = DockStyle.Top,
                    Height = 26,
                    Padding = new Padding(14, 6, 14, 0)
                };

                var open = Secondary("Open", 84);
                open.Dock = DockStyle.Right;
                open.Height = 34;
                open.Margin = new Padding(0, 14, 14, 0);
                open.Click += (_, _) => OpenFolder(path);

                var pathLabel = new Label
                {
                    Text = path,
                    Font = new Font("Consolas", 8.5f),
                    ForeColor = Program.Muted,
                    Dock = DockStyle.Fill,
                    AutoEllipsis = true,
                    Padding = new Padding(14, 0, 110, 0),
                    TextAlign = ContentAlignment.MiddleLeft
                };

                row.Controls.Add(pathLabel);
                row.Controls.Add(title);
                row.Controls.Add(open);
                layout.Controls.Add(row, 0, index++);
            }

            page.Controls.Add(layout);
            return page;
        }

        private Panel BuildControlsPage()
        {
            var page = new Panel();

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 5
            };
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

            var header = new Panel { Dock = DockStyle.Fill, AutoSize = true, Margin = new Padding(0) };
            var heading = Heading("Change your keys");
            var hint = new Label
            {
                Text = "Pick an action, click Change key, then press a key. Save writes Mods\\controls\\bindings.json.",
                ForeColor = Program.Muted,
                AutoSize = true,
                Location = new Point(0, 30)
            };
            header.Controls.Add(heading);
            header.Controls.Add(hint);
            header.Height = 56;

            var mapRow = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, 8) };
            mapRow.Controls.Add(new Label
            {
                Text = "Instrument",
                ForeColor = Program.Muted,
                AutoSize = true,
                Margin = new Padding(0, 10, 10, 0)
            });
            var mapBox = new ComboBox
            {
                DropDownStyle = ComboBoxStyle.DropDownList,
                BackColor = Program.PanelAlt,
                ForeColor = Program.Text,
                FlatStyle = FlatStyle.Flat,
                Width = 260,
                Margin = new Padding(0, 4, 0, 0)
            };
            mapRow.Controls.Add(mapBox);

            var list = new ListView
            {
                View = View.Details,
                FullRowSelect = true,
                MultiSelect = false,
                HeaderStyle = ColumnHeaderStyle.Nonclickable,
                BackColor = Program.Panel,
                ForeColor = Program.Text,
                BorderStyle = BorderStyle.None,
                Dock = DockStyle.Fill,
                Margin = new Padding(0, 0, 0, 8)
            };
            list.Columns.Add("Action", 300);
            list.Columns.Add("Key", 220);

            var stateLabel = new Label
            {
                Text = "No action selected.",
                ForeColor = Program.Muted,
                Dock = DockStyle.Fill,
                AutoEllipsis = true,
                Height = 24,
                Margin = new Padding(0)
            };

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, WrapContents = true, Margin = new Padding(0, 4, 0, 0) };
            var change = Primary("Change key", 140);
            change.Height = 38;
            var clear = Secondary("Back to default", 150);
            clear.Height = 38;
            var save = Secondary("Save", 100);
            save.Height = 38;
            var reload = Secondary("Reload", 100);
            reload.Height = 38;
            var openFolder = Secondary("Open folder", 120);
            openFolder.Height = 38;
            buttons.Controls.AddRange(new Control[] { change, clear, save, reload, openFolder });

            layout.Controls.Add(header, 0, 0);
            layout.Controls.Add(mapRow, 0, 1);
            layout.Controls.Add(list, 0, 2);
            layout.Controls.Add(stateLabel, 0, 3);
            layout.Controls.Add(buttons, 0, 4);
            page.Controls.Add(layout);

            var all = ControlsData.Load(_root);
            if (all == null)
            {
                stateLabel.Text = "No input dump yet. Start the game with mods once, then press Reload.";
                stateLabel.ForeColor = Program.Accent;
                change.Enabled = clear.Enabled = save.Enabled = false;
                openFolder.Click += (_, _) => OpenFolder(Path.Combine(_root, "Mods", "controls"));
                return page;
            }

            foreach (var map in all.Select(b => b.Map).Distinct()) mapBox.Items.Add(map);
            if (mapBox.Items.Count > 0) mapBox.SelectedIndex = 0;

            var dirty = new HashSet<string>();

            void Fill()
            {
                list.Items.Clear();
                var map = mapBox.SelectedItem as string;
                foreach (var binding in all.Where(b => b.Map == map))
                {
                    list.Items.Add(new ListViewItem(new[] { binding.Action, ControlsData.Pretty(binding.Path) })
                    {
                        Tag = binding,
                        BackColor = Program.Panel,
                        ForeColor = Program.Text
                    });
                }
                stateLabel.Text = $"{list.Items.Count} action(s).";
                stateLabel.ForeColor = Program.Muted;
            }

            mapBox.SelectedIndexChanged += (_, _) => Fill();
            Fill();

            change.Click += (_, _) =>
            {
                if (list.SelectedItems.Count == 0)
                {
                    stateLabel.Text = "Select an action in the list first.";
                    stateLabel.ForeColor = Program.Accent;
                    return;
                }

                var item = list.SelectedItems[0];
                var binding = (ControlsData.Binding)item.Tag;
                stateLabel.Text = $"Press a key for {binding.Action}... (Esc cancels)";
                stateLabel.ForeColor = Program.Accent;

                _capturing = true;
                _captureHandler = key =>
                {
                    if (key == Keys.Escape)
                    {
                        stateLabel.Text = "Canceled.";
                        stateLabel.ForeColor = Program.Muted;
                        return;
                    }

                    var path = ControlsData.ToKeyPath(key);
                    if (path == null)
                    {
                        stateLabel.Text = $"Key {key} cannot be mapped. Try a letter, number, arrow or F key.";
                        stateLabel.ForeColor = Program.Accent;
                        return;
                    }

                    binding.Path = path;
                    dirty.Add(binding.Map + "/" + binding.Action);
                    item.SubItems[1].Text = ControlsData.Pretty(path);
                    stateLabel.Text = $"{binding.Action} set to {ControlsData.Pretty(path)}. Press Save to keep it.";
                    stateLabel.ForeColor = Program.Accent;
                };
            };

            clear.Click += (_, _) =>
            {
                if (list.SelectedItems.Count == 0) return;
                var item = list.SelectedItems[0];
                var binding = (ControlsData.Binding)item.Tag;
                binding.Path = "<Keyboard>/none";
                dirty.Add(binding.Map + "/" + binding.Action);
                item.SubItems[1].Text = "(default)";
                stateLabel.Text = $"{binding.Action} back to default. Press Save to keep it.";
                stateLabel.ForeColor = Program.Accent;
            };

            save.Click += (_, _) =>
            {
                var overrides = ControlsData.LoadOverrides(_root);
                foreach (var binding in all)
                {
                    var key = binding.Map + "/" + binding.Action;
                    if (!dirty.Contains(key)) continue;
                    if (binding.Path == "<Keyboard>/none") overrides.Remove(key);
                    else overrides[key] = binding.Path;
                }

                ControlsData.Write(_root, overrides);
                var saved = dirty.Count;
                dirty.Clear();
                stateLabel.Text = $"Saved {saved} change(s) to Mods\\controls\\bindings.json";
                stateLabel.ForeColor = Program.Accent;
            };

            reload.Click += (_, _) =>
            {
                var fresh = ControlsData.Load(_root);
                if (fresh == null) return;
                all.Clear();
                all.AddRange(fresh);
                dirty.Clear();
                Fill();
                stateLabel.Text = "Reloaded from disk.";
                stateLabel.ForeColor = Program.Muted;
            };

            openFolder.Click += (_, _) => OpenFolder(Path.Combine(_root, "Mods", "controls"));
            return page;
        }

        private static void OpenFolder(string path)
        {
            Directory.CreateDirectory(path);
            Process.Start(new ProcessStartInfo("explorer.exe", $"\"{path}\"") { UseShellExecute = true });
        }

        private static void OpenPath(string path)
        {
            if (!File.Exists(path))
            {
                MessageBox.Show("That file does not exist yet.", "Stage Tour Mod Launcher", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }
    }
}
