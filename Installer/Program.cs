using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace StageTourSetup
{
    internal sealed class SetupOptions
    {
        public bool Silent;
        public bool Auto;
        public bool Elevated;
        public bool CreateShortcut = true;
        public bool StartLauncher = true;
        public bool Where;
        public bool Notify;
        public string Target;
        public int WaitPid;

        public static SetupOptions Parse(string[] args)
        {
            var o = new SetupOptions();
            for (var i = 0; i < args.Length; i++)
            {
                var a = args[i].ToLowerInvariant();
                switch (a)
                {
                    case "--silent": o.Silent = true; break;
                    case "--auto": o.Auto = true; break;
                    case "--elevated": o.Elevated = true; break;
                    case "--no-shortcut": o.CreateShortcut = false; break;
                    case "--no-launch": o.StartLauncher = false; break;
                    case "--where": o.Where = true; break;
                    case "--notify": o.Notify = true; break;
                    case "--shortcut":
                        if (i + 1 < args.Length) o.CreateShortcut = args[++i] != "0";
                        break;
                    case "--launch":
                        if (i + 1 < args.Length) o.StartLauncher = args[++i] != "0";
                        break;
                    case "--target":
                        if (i + 1 < args.Length) o.Target = args[++i];
                        break;
                    case "--wait-pid":
                        if (i + 1 < args.Length && int.TryParse(args[++i], out var waitPid)) o.WaitPid = waitPid;
                        break;
                }
            }
            return o;
        }
    }

    internal sealed class InstallResult
    {
        public bool Success;
        public string Message;
        public int Files;
    }

    internal static class Program
    {
        public const string DisplayName = "Stage Tour Definitive Edition";
        public static readonly string Version = ReadVersion();

        private static string ReadVersion()
        {
            var version = typeof(Program).Assembly.GetName().Version;
            if (version == null) return "2.1";
            return version.Major + "." + version.Minor + (version.Build > 0 ? "." + version.Build : "");
        }
        public const string PayloadResource = "payload.zip";
        public const string LauncherExe = "StageTourModLauncher.exe";
        public const string GameExe = "StageTour.exe";
        public const string ShortcutName = "Stage Tour Definitive Edition.lnk";

        [STAThread]
        private static int Main(string[] args)
        {
            var options = SetupOptions.Parse(args);
            if (Array.IndexOf(args, "--help") >= 0 || Array.IndexOf(args, "-h") >= 0)
            {
                Console.WriteLine(DisplayName + " Setup " + Version);
                Console.WriteLine("Usage: StageTourDefinitiveEdition-Setup.exe [--target <game folder>]");
                Console.WriteLine("       [--silent] [--no-shortcut] [--no-launch] [--where] [--version]");
                Console.WriteLine("       [--wait-pid <pid>] [--notify]");
                return 0;
            }

            if (Array.IndexOf(args, "--version") >= 0)
            {
                Console.WriteLine(DisplayName + " " + Version);
                return 0;
            }

            if (options.Where)
            {
                var found = options.Target != null ? GameLocator.NormalizeTarget(options.Target) : GameLocator.Find();
                Console.WriteLine(found ?? "NOT FOUND");
                return found != null ? 0 : 2;
            }

            if (options.Silent) return RunSilent(options);

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var form = new SetupForm(options))
            {
                Application.Run(form);
                return form.ExitCode;
            }
        }

        private static int SilentFail(SetupOptions options, string message, int code = 1)
        {
            Console.WriteLine("ERROR: " + message);
            if (options.Notify)
            {
                try
                {
                    MessageBox.Show(message, DisplayName + " Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
                catch { }
            }
            return code;
        }

        private static int RunSilent(SetupOptions options)
        {
            if (options.WaitPid > 0)
            {
                try
                {
                    using var process = Process.GetProcessById(options.WaitPid);
                    if (!process.WaitForExit(30000))
                    {
                        return SilentFail(options, "The launcher did not close in time.");
                    }
                    System.Threading.Thread.Sleep(250);
                }
                catch (ArgumentException)
                {
                    // The launcher already closed.
                }
                catch (Exception ex)
                {
                    return SilentFail(options, "Could not wait for the launcher: " + ex.Message);
                }
            }

            var target = options.Target != null
                ? GameLocator.NormalizeTarget(options.Target)
                : GameLocator.Find();
            if (target == null)
            {
                return SilentFail(options, "Stage Tour was not found. Use --target <folder with StageTour.exe>.", 2);
            }

            if (!Access.CanWrite(target) && !options.Elevated)
            {
                var code = Access.RelaunchElevated(target, true, options.CreateShortcut, options.StartLauncher, options.Notify);
                if (code < 0)
                {
                    return SilentFail(options, "Administrator permission is required to write into the game folder.");
                }
                if (code == 0)
                {
                    Console.WriteLine("Installed " + Program.DisplayName + " " + Program.Version + " into " + target + ".");
                    return 0;
                }
                Console.WriteLine("ERROR: The elevated Setup exited with code " + code + ".");
                return code;
            }

            var result = Installer.Run(target, options.CreateShortcut, options.StartLauncher,
                (done, total, text) => { });
            if (result.Success)
            {
                Console.WriteLine(result.Message);
                Console.WriteLine("Files: " + result.Files);
                return 0;
            }
            Console.WriteLine("Files: " + result.Files);
            return SilentFail(options, result.Message, 1);
        }

        public static string Quote(string value)
        {
            return "\"" + (value ?? "").Replace("\"", "\\\"") + "\"";
        }
    }

    internal static class GameLocator
    {
        public static string Find()
        {
            foreach (var key in new[]
            {
                @"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 4452700",
                @"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 4452700",
                @"HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 4452700"
            })
            {
                var location = ReadRegistry(key, "InstallLocation");
                if (!string.IsNullOrEmpty(location))
                {
                    var hit = NormalizeTarget(location);
                    if (hit != null) return hit;
                }
            }

            var steamRoots = new List<string>();
            AddIfExists(steamRoots, ReadRegistryValue(Registry.CurrentUser, @"Software\Valve\Steam", "SteamPath"));
            AddIfExists(steamRoots, ReadRegistryValue(Registry.LocalMachine, @"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"));
            AddIfExists(steamRoots, ReadRegistryValue(Registry.LocalMachine, @"SOFTWARE\Valve\Steam", "InstallPath"));
            AddIfExists(steamRoots, Environment.GetEnvironmentVariable("ProgramFiles(x86)") == null
                ? null
                : Path.Combine(Environment.GetEnvironmentVariable("ProgramFiles(x86)"), "Steam"));
            AddIfExists(steamRoots, Environment.GetEnvironmentVariable("ProgramFiles") == null
                ? null
                : Path.Combine(Environment.GetEnvironmentVariable("ProgramFiles"), "Steam"));

            var libraries = new List<string>();
            foreach (var steam in steamRoots)
            {
                AddIfExists(libraries, steam);
                AddIfExists(libraries, Path.Combine(steam, "steamapps", "common"));
                var vdf = Path.Combine(steam, "steamapps", "libraryfolders.vdf");
                if (!File.Exists(vdf)) continue;
                string text;
                try { text = File.ReadAllText(vdf); }
                catch { continue; }
                foreach (Match match in Regex.Matches(text, "\"path\"\\s+\"([^\"]+)\""))
                {
                    var lib = match.Groups[1].Value.Replace("\\\\", "\\");
                    AddIfExists(libraries, lib);
                    AddIfExists(libraries, Path.Combine(lib, "steamapps", "common"));
                }
            }

            foreach (var lib in libraries)
            {
                var direct = NormalizeTarget(Path.Combine(lib, "steamapps", "common", "STAGE TOUR"));
                if (direct != null) return direct;
                var direct2 = NormalizeTarget(Path.Combine(lib, "STAGE TOUR"));
                if (direct2 != null) return direct2;
            }

            foreach (var common in libraries.Where(p => string.Equals(Path.GetFileName(p.TrimEnd('\\', '/')), "common", StringComparison.OrdinalIgnoreCase)))
            {
                try
                {
                    foreach (var dir in Directory.GetDirectories(common))
                    {
                        if (File.Exists(Path.Combine(dir, Program.GameExe))) return NormalizeTarget(dir);
                    }
                }
                catch { }
            }

            foreach (var local in new[] { Environment.CurrentDirectory, AppDomain.CurrentDomain.BaseDirectory })
            {
                var hit = NormalizeTarget(local);
                if (hit != null) return hit;
            }
            return null;
        }

        public static string NormalizeTarget(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return null;
            path = path.Trim().Trim('"');
            try
            {
                if (File.Exists(path)) path = Path.GetDirectoryName(path);
                if (string.IsNullOrEmpty(path) || !Directory.Exists(path)) return null;
                var full = Path.GetFullPath(path);
                if (full.Length > 3) full = full.TrimEnd('\\', '/');
                if (!IsGameFolder(full)) return null;
                return full;
            }
            catch
            {
                return null;
            }
        }

        public static bool IsGameFolder(string folder)
        {
            try
            {
                return !string.IsNullOrEmpty(folder) && File.Exists(Path.Combine(folder, Program.GameExe));
            }
            catch { return false; }
        }

        private static void AddIfExists(List<string> list, string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return;
            try
            {
                var full = Path.GetFullPath(path.Trim().Trim('"'));
                if (Directory.Exists(full) && !list.Any(p => string.Equals(p, full, StringComparison.OrdinalIgnoreCase)))
                    list.Add(full);
            }
            catch { }
        }

        private static string ReadRegistryValue(RegistryKey root, string subKey, string name)
        {
            try
            {
                using (var key = root.OpenSubKey(subKey))
                {
                    if (key == null) return null;
                    return key.GetValue(name) as string;
                }
            }
            catch { return null; }
        }

        private static string ReadRegistry(string path, string name)
        {
            try
            {
                var slash = path.IndexOf('\\');
                if (slash < 0) return null;
                var hive = path.Substring(0, slash);
                var sub = path.Substring(slash + 1);
                RegistryKey root = hive == "HKCU" ? Registry.CurrentUser
                    : hive == "HKLM" ? Registry.LocalMachine : null;
                if (root == null) return null;
                return ReadRegistryValue(root, sub, name);
            }
            catch { return null; }
        }
    }

    internal static class Access
    {
        public static bool IsAdministrator()
        {
            try
            {
                using (var identity = WindowsIdentity.GetCurrent())
                {
                    return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
                }
            }
            catch { return false; }
        }

        public static bool CanWrite(string folder)
        {
            try
            {
                var probe = Path.Combine(folder, ".stage_tour_setup_" + Process.GetCurrentProcess().Id + ".tmp");
                File.WriteAllText(probe, "test");
                File.Delete(probe);
                return true;
            }
            catch { return false; }
        }

        /// <summary>Start an elevated copy of Setup. Returns the elevated exit code, or -1 when UAC failed.</summary>
        public static int RelaunchElevated(string target, bool silent, bool shortcut, bool launch, bool notify = false)
        {
            var args = new StringBuilder();
            if (silent) args.Append("--silent ");
            if (notify) args.Append("--notify ");
            args.Append("--elevated ");
            args.Append("--auto ");
            args.Append("--target ").Append(Program.Quote(target)).Append(' ');
            args.Append("--shortcut ").Append(shortcut ? "1" : "0").Append(' ');
            args.Append("--launch ").Append(launch ? "1" : "0");
            try
            {
                var info = new ProcessStartInfo
                {
                    FileName = Assembly.GetExecutingAssembly().Location,
                    Verb = "runas",
                    UseShellExecute = true,
                    Arguments = args.ToString()
                };
                using (var child = Process.Start(info))
                {
                    if (child == null) return -1;
                    if (!silent) return 0;
                    child.WaitForExit();
                    return child.ExitCode;
                }
            }
            catch
            {
                return -1;
            }
        }
    }

    internal static class Installer
    {
        public static bool IsRunning(string name)
        {
            try { return Process.GetProcessesByName(name).Length > 0; }
            catch { return false; }
        }

        public static InstallResult Run(string target, bool createShortcut, bool startLauncher,
            Action<int, int, string> progress)
        {
            if (!GameLocator.IsGameFolder(target))
                return Fail(Program.GameExe + " was not found in " + target + ".");
            if (IsRunning("StageTour"))
                return Fail("Stage Tour is running. Close the game, then run Setup again.");
            if (IsRunning("StageTourModLauncher"))
                return Fail("The Stage Tour Mod Launcher is running. Close it, then run Setup again.");

            var installedFiles = 0;
            try
            {
                progress(0, 1, "Reading the installer package...");
                using (var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream(Program.PayloadResource))
                {
                    if (resource == null)
                        return Fail("The installer package is missing from this file.");

                    using (var archive = new ZipArchive(resource, ZipArchiveMode.Read))
                    {
                        var entries = archive.Entries
                            .Where(e => !string.IsNullOrEmpty(e.Name))
                            .ToList();
                        var total = entries.Count;
                        installedFiles = total;
                        var done = 0;
                        var root = Path.GetFullPath(target);
                        var rootWithSlash = root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                                            + Path.DirectorySeparatorChar;

                        foreach (var entry in entries)
                        {
                            var relative = entry.FullName.Replace('\\', '/').TrimStart('/');
                            var destination = Path.GetFullPath(Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar)));
                            if (!destination.StartsWith(rootWithSlash, StringComparison.OrdinalIgnoreCase))
                                return Fail("The installer package contains an unsafe path: " + entry.FullName);

                            var dir = Path.GetDirectoryName(destination);
                            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);

                            if (File.Exists(destination))
                            {
                                try { File.SetAttributes(destination, FileAttributes.Normal); }
                                catch { }
                            }
                            entry.ExtractToFile(destination, true);

                            done++;
                            if (done % 4 == 0 || done == total)
                            {
                                var name = Path.GetFileName(relative);
                                progress(done, total, "Installing " + name + " ...");
                            }
                        }
                    }
                }

                foreach (var dir in new[]
                {
                    Path.Combine("BepInEx", "plugins"),
                    Path.Combine("Mods", "Songs"),
                    Path.Combine("Mods", "Characters"),
                    Path.Combine("Mods", "Instruments"),
                    Path.Combine("Mods", "Venues"),
                    Path.Combine("Mods", "controls"),
                    Path.Combine("Mods", "convert")
                })
                {
                    Directory.CreateDirectory(Path.Combine(target, dir));
                }

                try
                {
                    File.WriteAllText(Path.Combine(target, "Mods", "definitive_edition.txt"),
                        Program.DisplayName + " " + Program.Version + Environment.NewLine +
                        "Installed: " + DateTime.Now.ToString("yyyy-MM-dd HH:mm") + Environment.NewLine +
                        "Launcher: " + Program.LauncherExe + Environment.NewLine,
                        new UTF8Encoding(false));
                }
                catch { }

                progress(1, 1, "Finishing...");

                if (createShortcut) CreateShortcut(target);

                var launcher = Path.Combine(target, Program.LauncherExe);
                if (!File.Exists(launcher) || !File.Exists(Path.Combine(target, "BepInEx", "plugins", "StageTourModKit.dll")))
                    return Fail("Setup finished, but the installed files are incomplete.");

                if (startLauncher)
                {
                    try
                    {
                        Process.Start(new ProcessStartInfo
                        {
                            FileName = launcher,
                            WorkingDirectory = target,
                            UseShellExecute = true
                        });
                    }
                    catch (Exception ex)
                    {
                        return new InstallResult
                        {
                            Success = true,
                            Files = installedFiles,
                            Message = "Installed into " + target + ". Could not start the launcher: " + ex.Message
                        };
                    }
                }

                return new InstallResult
                {
                    Success = true,
                    Files = installedFiles,
                    Message = "Installed " + Program.DisplayName + " " + Program.Version + " into " + target + "."
                };
            }
            catch (UnauthorizedAccessException)
            {
                return Fail("Administrator permission is required to write into the game folder.");
            }
            catch (Exception ex)
            {
                return Fail("Install failed: " + ex.Message);
            }
        }

        private static InstallResult Fail(string message)
        {
            return new InstallResult { Success = false, Message = message, Files = 0 };
        }

        public static void CreateShortcut(string target)
        {
            try
            {
                var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                if (string.IsNullOrEmpty(desktop) || !Directory.Exists(desktop)) return;
                var link = Path.Combine(desktop, Program.ShortcutName);
                var shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return;
                var shell = Activator.CreateInstance(shellType);
                var shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell,
                    new object[] { link });
                var shortcutType = shortcut.GetType();
                shortcutType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut,
                    new object[] { Path.Combine(target, Program.LauncherExe) });
                shortcutType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut,
                    new object[] { target });
                shortcutType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut,
                    new object[] { Program.DisplayName + " - mod launcher, custom tracks and controls" });
                shortcutType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, shortcut,
                    new object[] { Path.Combine(target, Program.LauncherExe) + ",0" });
                shortcutType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            }
            catch
            {
                // A shortcut is optional. Do not stop the install for it.
            }
        }
    }

    internal sealed class SetupForm : Form
    {
        private static readonly Color Bg = Color.FromArgb(16, 18, 23);
        private static readonly Color Panel = Color.FromArgb(27, 30, 38);
        private static readonly Color PanelAlt = Color.FromArgb(36, 40, 50);
        private static readonly Color Accent = Color.FromArgb(255, 98, 42);
        private static readonly Color AccentHi = Color.FromArgb(255, 128, 48);
        private static readonly Color TextColor = Color.FromArgb(236, 238, 244);
        private static readonly Color Muted = Color.FromArgb(150, 158, 175);
        private static readonly Color Good = Color.FromArgb(255, 176, 66);

        private readonly SetupOptions _options;
        private readonly TextBox _targetBox = new TextBox();
        private readonly Label _status = new Label();
        private readonly Panel _track = new Panel();
        private readonly Panel _fill = new Panel();
        private readonly CheckBox _shortcutBox = new CheckBox();
        private readonly CheckBox _launchBox = new CheckBox();
        private readonly Button _install = new Button();
        private readonly Button _close = new Button();
        private readonly Button _browse = new Button();
        private readonly Timer _closeTimer = new Timer();
        private bool _busy;

        public int ExitCode;

        private static Image LoadLogoMark()
        {
            try
            {
                using (var stream = typeof(SetupForm).Assembly.GetManifestResourceStream("logo-mark.png"))
                {
                    if (stream == null) return null;
                    using (var image = Image.FromStream(stream)) return new Bitmap(image);
                }
            }
            catch { return null; }
        }

        public SetupForm(SetupOptions options)
        {
            _options = options;

            Text = Program.DisplayName + " Setup";
            ClientSize = new Size(620, 430);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Bg;
            ForeColor = TextColor;
            Font = new Font("Segoe UI", 9.5f);
            AutoScaleMode = AutoScaleMode.None;
            DoubleBuffered = true;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); }
            catch { }

            BuildUi();

            _shortcutBox.Checked = options.CreateShortcut;
            _launchBox.Checked = options.StartLauncher;

            var found = options.Target != null ? GameLocator.NormalizeTarget(options.Target) : GameLocator.Find();
            if (!string.IsNullOrEmpty(found))
            {
                _targetBox.Text = found;
                SetStatus("Stage Tour found. Click Install to add Definitive Edition.", Good);
            }
            else
            {
                _targetBox.Text = "";
                SetStatus("Stage Tour was not found automatically. Choose the folder that holds StageTour.exe.", AccentHi);
            }

            UpdateInstallState();
            Shown += (s, e) =>
            {
                if (_options.Auto && !string.IsNullOrEmpty(_targetBox.Text)) BeginInvoke(new Action(StartInstall));
            };
            _closeTimer.Interval = 1400;
            _closeTimer.Tick += (s, e) =>
            {
                _closeTimer.Stop();
                if (_launchBox.Checked) Close();
            };
        }

        private void BuildUi()
        {
            var topBar = new Panel { Location = new Point(0, 0), Size = new Size(620, 5), BackColor = Accent };
            Controls.Add(topBar);

            var mark = LoadLogoMark();
            if (mark != null)
            {
                Controls.Add(new PictureBox
                {
                    Image = mark,
                    Location = new Point(34, 22),
                    Size = new Size(48, 48),
                    SizeMode = PictureBoxSizeMode.Zoom,
                    BackColor = Bg
                });
            }

            var brand = new Label
            {
                Text = "STAGE TOUR",
                Font = new Font("Segoe UI", 23f, FontStyle.Bold),
                ForeColor = TextColor,
                AutoSize = true,
                Location = new Point(mark != null ? 94 : 34, 24)
            };
            Controls.Add(brand);

            var edition = new Label
            {
                Text = "DEFINITIVE EDITION  //  SETUP  //  v" + Program.Version,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                ForeColor = Accent,
                AutoSize = true,
                Location = new Point(mark != null ? 96 : 36, 70)
            };
            Controls.Add(edition);

            var blurb = new Label
            {
                Text = "This installs the mod loader, Mod Kit, instrument packs, track converter and Mod Launcher\r\ninto your Stage Tour folder. Your songs.pac and key bindings stay untouched.",
                Font = new Font("Segoe UI", 9f),
                ForeColor = Muted,
                AutoSize = true,
                Location = new Point(36, 96)
            };
            Controls.Add(blurb);

            var pathLabel = new Label
            {
                Text = "STAGE TOUR FOLDER",
                Font = new Font("Segoe UI", 8f, FontStyle.Bold),
                ForeColor = Muted,
                AutoSize = true,
                Location = new Point(36, 148)
            };
            Controls.Add(pathLabel);

            var boxPanel = new Panel
            {
                Location = new Point(34, 170),
                Size = new Size(552, 38),
                BackColor = Panel,
                Padding = new Padding(10, 0, 10, 0)
            };
            _targetBox.BorderStyle = BorderStyle.None;
            _targetBox.BackColor = Panel;
            _targetBox.ForeColor = TextColor;
            _targetBox.Font = new Font("Consolas", 9.5f);
            _targetBox.Location = new Point(10, 9);
            _targetBox.Width = 430;
            _targetBox.TextChanged += (s, e) => UpdateInstallState();
            boxPanel.Controls.Add(_targetBox);
            Controls.Add(boxPanel);

            _browse.Text = "Browse...";
            _browse.Location = new Point(500, 169);
            _browse.Size = new Size(86, 40);
            StyleButton(_browse, false);
            _browse.Click += (s, e) => Browse();
            Controls.Add(_browse);

            _status.AutoSize = false;
            _status.Location = new Point(36, 222);
            _status.Size = new Size(550, 22);
            _status.Font = new Font("Segoe UI", 9f);
            _status.ForeColor = Good;
            _status.Text = "";
            Controls.Add(_status);

            _track.Location = new Point(36, 250);
            _track.Size = new Size(548, 8);
            _track.BackColor = PanelAlt;
            _fill.Location = new Point(0, 0);
            _fill.Size = new Size(0, 8);
            _fill.BackColor = Accent;
            _track.Controls.Add(_fill);
            Controls.Add(_track);

            _shortcutBox.Text = "Create a desktop shortcut";
            _shortcutBox.ForeColor = TextColor;
            _shortcutBox.AutoSize = true;
            _shortcutBox.Location = new Point(36, 278);
            _shortcutBox.FlatStyle = FlatStyle.Flat;
            Controls.Add(_shortcutBox);

            _launchBox.Text = "Start the Mod Launcher when Setup finishes";
            _launchBox.ForeColor = TextColor;
            _launchBox.AutoSize = true;
            _launchBox.Location = new Point(270, 278);
            _launchBox.FlatStyle = FlatStyle.Flat;
            Controls.Add(_launchBox);

            _install.Text = "INSTALL";
            _install.Location = new Point(380, 348);
            _install.Size = new Size(204, 48);
            StyleButton(_install, true);
            _install.Click += (s, e) => StartInstall();
            Controls.Add(_install);

            _close.Text = "Close";
            _close.Location = new Point(36, 348);
            _close.Size = new Size(110, 48);
            StyleButton(_close, false);
            _close.Click += (s, e) => Close();
            Controls.Add(_close);

            var foot = new Label
            {
                Text = "v" + Program.Version + "  |  Windows 10/11  |  Works offline after install  |  StageTour.exe must exist in this folder",
                Font = new Font("Segoe UI", 8f),
                ForeColor = Color.FromArgb(112, 120, 136),
                AutoSize = true,
                Location = new Point(36, 313)
            };
            Controls.Add(foot);
        }

        private void StyleButton(Button button, bool primary)
        {
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderSize = primary ? 0 : 1;
            button.FlatAppearance.BorderColor = PanelAlt;
            button.BackColor = primary ? Accent : PanelAlt;
            button.ForeColor = primary ? Color.White : TextColor;
            button.Font = new Font("Segoe UI", primary ? 10.5f : 9.5f, primary ? FontStyle.Bold : FontStyle.Regular);
            button.Cursor = Cursors.Hand;
            button.TabStop = true;
        }

        private void SetStatus(string text, Color color)
        {
            _status.Text = text;
            _status.ForeColor = color;
        }

        private void UpdateInstallState()
        {
            if (_busy) return;
            var target = GameLocator.NormalizeTarget(_targetBox.Text);
            _install.Enabled = target != null;
            _browse.Enabled = true;
            if (string.IsNullOrWhiteSpace(_targetBox.Text)) return;
            if (target == null)
                SetStatus("StageTour.exe was not found in that folder. Pick the folder that holds the game.", AccentHi);
            else
                SetStatus("Stage Tour found. Click Install to add Definitive Edition.", Good);
        }

        private void Browse()
        {
            using (var dialog = new FolderBrowserDialog())
            {
                dialog.Description = "Choose the Stage Tour folder (the one with StageTour.exe)";
                dialog.ShowNewFolderButton = false;
                var current = GameLocator.NormalizeTarget(_targetBox.Text);
                if (!string.IsNullOrEmpty(current)) dialog.SelectedPath = current;
                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    _targetBox.Text = dialog.SelectedPath;
                    if (GameLocator.NormalizeTarget(dialog.SelectedPath) != null)
                        SetStatus("Stage Tour found. Click Install to add Definitive Edition.", Good);
                }
            }
        }

        private void StartInstall()
        {
            if (_busy) return;
            var target = GameLocator.NormalizeTarget(_targetBox.Text);
            if (target == null)
            {
                MessageBox.Show(this, "StageTour.exe was not found in that folder.\r\nChoose the folder that holds your Stage Tour game.", Text,
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            _targetBox.Text = target;

            if (!Access.CanWrite(target) && !Access.IsAdministrator() && !_options.Elevated)
            {
                var code = Access.RelaunchElevated(target, false, _shortcutBox.Checked, _launchBox.Checked);
                if (code < 0)
                {
                    MessageBox.Show(this, "Administrator permission is required to write into the game folder.\r\n" +
                        "Click Install again and approve the Windows prompt.", Text,
                        MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                Close();
                return;
            }

            _busy = true;
            _install.Enabled = false;
            _browse.Enabled = false;
            _targetBox.Enabled = false;
            _shortcutBox.Enabled = false;
            _launchBox.Enabled = false;
            _close.Enabled = false;
            _fill.Width = 0;
            SetStatus("Checking Stage Tour...", Muted);

            var createShortcut = _shortcutBox.Checked;
            var startLauncher = _launchBox.Checked;

            Task.Run(() => Installer.Run(target, createShortcut, false, (done, total, message) =>
            {
                if (IsDisposed) return;
                try
                {
                    BeginInvoke(new Action(() =>
                    {
                        if (IsDisposed) return;
                        var ratio = total > 0 ? Math.Max(0.0, Math.Min(1.0, (double)done / total)) : 1.0;
                        _fill.Width = (int)Math.Round(_track.Width * ratio);
                        SetStatus(message, Muted);
                    }));
                }
                catch { }
            })).ContinueWith(task =>
            {
                if (IsDisposed) return;
                try
                {
                    BeginInvoke(new Action(() => FinishInstall(task)));
                }
                catch { }
            });
        }

        private void FinishInstall(Task<InstallResult> task)
        {
            if (IsDisposed) return;
            _busy = false;
            if (task.IsFaulted || task.Result == null)
            {
                var error = task.IsFaulted && task.Exception != null
                    ? task.Exception.GetBaseException().Message
                    : "Unknown error.";
                SetStatus("Install failed. " + error, AccentHi);
                _install.Enabled = true;
                _browse.Enabled = true;
                _targetBox.Enabled = true;
                _shortcutBox.Enabled = true;
                _launchBox.Enabled = true;
                _close.Enabled = true;
                MessageBox.Show(this, "Install failed: " + error, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            var result = task.Result;
            if (!result.Success)
            {
                SetStatus(result.Message, AccentHi);
                _fill.Width = 0;
                _install.Enabled = true;
                _browse.Enabled = true;
                _targetBox.Enabled = true;
                _shortcutBox.Enabled = true;
                _launchBox.Enabled = true;
                _close.Enabled = true;
                MessageBox.Show(this, result.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            _fill.Width = _track.Width;
            _install.Text = "INSTALLED";
            _install.Enabled = false;
            _close.Enabled = true;
            _close.Text = "Close";
            ExitCode = 0;

            if (_launchBox.Checked)
            {
                SetStatus("Installed! Opening the Mod Launcher...", Good);
                try
                {
                    var target = GameLocator.NormalizeTarget(_targetBox.Text);
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = Path.Combine(target, Program.LauncherExe),
                        WorkingDirectory = target,
                        UseShellExecute = true
                    });
                    _closeTimer.Start();
                }
                catch (Exception ex)
                {
                    SetStatus("Installed, but the launcher did not start: " + ex.Message, AccentHi);
                }
            }
            else
            {
                SetStatus("Installed! Click Close, then start StageTourModLauncher.exe.", Good);
            }
        }
    }
}
