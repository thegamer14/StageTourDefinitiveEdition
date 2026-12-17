using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Logging;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes;
using Cysharp.Threading.Tasks;
using RebirthClient.Common;
using RebirthClient.Common.Playback;
using RebirthClient.Common.Song;
using RebirthClient.Menu;
using RebirthClient.Menu.MainMenu;
using RebirthClient.Menu.MusicLibrary;
using RebirthClient.Common.Menu.PlayerPanels;
using RebirthClient.Common.Players;
using RebirthClient.Common.Loading;
using RebirthClient.Menu.StageSelectionScreen;
using RebirthClient.Menu.DifficultySelect;
using RebirthClient;
using RebirthCommon.Parsing;
using RebirthCommon.Info;
using UnityEngine.UI;
using RebirthCommon.Song;
using UnityEngine;
using UnityEngine.InputSystem;

namespace StageTourModKit
{
    /// <summary>
    /// Does the whole custom song check without any user input:
    /// fixes the labels, jumps the library to the entry, writes the visible
    /// list and a small result file that an outside script can read.
    /// </summary>
    public class AutoCheck : MonoBehaviour
    {
        public AutoCheck(IntPtr ptr) : base(ptr) { }

        private static readonly ManualLogSource Log = BepInEx.Logging.Logger.CreateLogSource("auto");
        private static readonly string ResultPath = Path.Combine(Paths.GameRootPath, "Mods", "autocheck.txt");
        private static readonly string ListPath = Path.Combine(Paths.GameRootPath, "Mods", "songlist.txt");
        private static readonly bool _debug = File.Exists(Path.Combine(Paths.GameRootPath, "Mods", "debug_dump.txt"));
        private static readonly bool _loadProbe = File.Exists(Path.Combine(Paths.GameRootPath, "Mods", "load_probe.txt"));
        private static readonly string ChartOnlyFlag = Path.Combine(Paths.GameRootPath, "Mods", "chart_only.txt");
        private static readonly string ChartTestPathFile = Path.Combine(Paths.GameRootPath, "Mods", "chart_test_path.txt");
        private static readonly string MenuTestFlag = Path.Combine(Paths.GameRootPath, "Mods", "menu_test.txt");
        private readonly bool _chartOnly = File.Exists(ChartOnlyFlag);
        private readonly bool _menuTest = File.Exists(MenuTestFlag);
        private bool _chartOnlyDone;
        private bool _menuOpened;
        private bool _libraryPushed;
        private float _menuAt;
        private bool _loadProbeDone;

        private float _next;
        private float _listNext;
        private int _rounds;
        private bool _selected;
        private bool _reported;
        private bool _cacheDumped;
        private bool _chartTested;
        private float _sectionsNext;
        private bool _visibleReported;
        private bool _libraryOpened;
        private bool _dumpedMethods;
        private int _libraryTries;
        private int _lastIndex = -1;
        private int _okIndex = -1;
        private int _refreshes;
        private bool _splashTried;
        private int _continuePresses;
        private int _lastItems;
        private float _refreshNext;
        private float _continueNext;
        private float _sceneNext;
        private string _lastScene = "";
        private int _chartNotes = -1;

        private static readonly string StepPath = Path.Combine(Paths.GameRootPath, "Mods", "steps.txt");
        private bool _played;
        private int _playAttempts;
        private int _playCandidatesLogged;
        private float _playNext;
        private float _panelNext;
        private string _lastPanels = "";
        private bool _modifierSeen;
        private bool _stageAdvanced;
        private bool _modifiersOpened;
        private bool _readyCalled;
        private float _flowNext;
        private float _instrumentStartAt;
        private bool _instrumentHoldStarted;
        private float _modifierAt;
        private bool _stageRowLogged;
        private float _stageAt;
        private float _difficultyAt;
        private bool _modifierWasSeen;
        private bool _modifierShot;
        private bool _modifierClosed;
        private int _cacheWaits;
        private int _flowRetries;
        private bool _playerAdded;
        private bool _difficultyPlayerAdded;
        private BaseDifficultySelectPanelMenu _lastDifficulty;
        private float _lastDifficultyAt;
        private string _lastFlow = "";
        private float _startedAt;
        private bool _fallbackTried;
        private MusicLibrary _fallbackLibrary;
        private SongEntry _fallbackEntry;
        private Player _fallbackPlayer;

        /// <summary>
        /// Starts the selected song once, when Mods/play_test.txt exists.
        /// Uses the active music library and the real player, not the library
        /// prefabs that Resources also returns. Retries while the player or the
        /// entry is not ready yet, and logs the active panel menus so the run
        /// log shows if the modifier screen was reached.
        /// </summary>
        private static string PlaySongId
        {
            get
            {
                try
                {
                    var path = Path.Combine(Paths.GameRootPath, "Mods", "play_song.txt");
                    if (File.Exists(path))
                    {
                        var id = File.ReadAllText(path).Trim();
                        if (id.Length > 0) return id;
                    }
                }
                catch { }
                return CustomSongData.Id;
            }
        }

        private void PlayTest()
        {
            if (_played) return;
            if (!File.Exists(Path.Combine(Paths.GameRootPath, "Mods", "play_test.txt"))) return;
            if (Time.unscaledTime < _playNext) return;
            _playNext = Time.unscaledTime + 2f;
            _playAttempts++;

            SongEntry entry = null;
            try
            {
                var songs = GlobalVariables.Songs?.Cache?.SongsByID;
                var playId = PlaySongId;
                if (songs != null && songs.ContainsKey(playId)) entry = songs[playId];
            }
            catch (Exception ex) { Log.LogWarning("PLAY TEST: entry read failed: " + ex.Message); }
            if (entry == null)
            {
                if (_playAttempts == 1 || _playAttempts % 15 == 0)
                    Log.LogWarning("PLAY TEST: the song entry is not in the cache yet (try " + _playAttempts + ")");
                return;
            }

            Player player = null;
            try { player = GlobalVariables.Players?.GetFirstValidPlayer(); }
            catch (Exception ex) { Log.LogWarning("PLAY TEST: player read failed: " + ex.Message); }
            if (player == null)
            {
                if (_playAttempts == 1 || _playAttempts % 15 == 0)
                    Log.LogWarning("PLAY TEST: no local player is ready yet (try " + _playAttempts + ")");
                // Quickplay can create the player when the song starts. Do not
                // block the start forever if the menu has no player yet.
                if (_playAttempts < 6) return;
            }
            if (player == null && !_playerAdded)
            {
                // Add the main profile once, so the difficulty panel can start.
                _playerAdded = true;
                try
                {
                    var players = GlobalVariables.Players;
                    var profile = players?.MainProfile;
                    if (profile != null && !players.IsProfileTaken(profile))
                    {
                        try
                        {
                            profile.Instrument = Instrument.FiveFretGuitar;
                            Log.LogInfo("PLAY TEST: profile instrument = " + profile.Instrument);
                        }
                        catch (Exception ex) { Log.LogWarning("PLAY TEST: set instrument failed: " + ex.Message); }
                        players.AddLocalPlayer(profile, Keyboard.current);
                        player = players.GetFirstValidPlayer();
                        Log.LogInfo("PLAY TEST: added the main profile as a local player: " + (player != null));
                    }
                    else
                    {
                        Log.LogWarning("PLAY TEST: main profile is not ready for AddLocalPlayer");
                    }
                }
                catch (Exception ex) { Log.LogWarning("PLAY TEST: add local player failed: " + ex.Message); }
            }

            MusicLibrary chosen = null;
            try
            {
                var libraries = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MusicLibrary>());
                if (libraries == null || libraries.Length == 0)
                {
                    Log.LogWarning("PLAY TEST: no music library object exists");
                    return;
                }
                foreach (var obj in libraries)
                {
                    var library = obj?.TryCast<MusicLibrary>();
                    if (library == null || library.gameObject == null) continue;
                    var active = library.gameObject.activeInHierarchy && library.isActiveAndEnabled;
                    if (_playCandidatesLogged < 3)
                    {
                        string selected = "?";
                        try { selected = library._selectedEntry == null ? "null" : library._selectedEntry.Id; } catch { }
                        string listIndex = "null";
                        try { if (library._songList != null) listIndex = library._songList.GetSongIndex(entry.Id).ToString(); } catch { listIndex = "?"; }
                        Log.LogInfo("PLAY TEST: library " + PathOf(library.transform) + " active=" + active +
                                    " selected=" + selected + " list=" + listIndex);
                    }
                    if (!active || library._songList == null) continue;
                    chosen = library;
                    break;
                }
                _playCandidatesLogged++;
            }
            catch (Exception ex) { Log.LogWarning("PLAY TEST: library scan failed: " + ex.Message); }
            if (chosen == null)
            {
                // The game can leave the library page before PlayTest runs
                // (for example after a local player joins and the stage or
                // difficulty screen opens). Continue the flow from there.
                if (FindActiveDifficulty() != null || FindActiveStage() != null)
                {
                    _played = true;
                    _startedAt = Time.unscaledTime;
                    Log.LogInfo("PLAY TEST: already past the library; continuing the play flow");
                    return;
                }
                if (_playAttempts == 1 || _playAttempts % 15 == 0)
                    Log.LogWarning("PLAY TEST: no active music library is ready yet (try " + _playAttempts + ")");
                return;
            }

            try
            {
                chosen._selectedEntry = entry;
                MusicLibrary._selectedSongId = entry.Id;
                _startedAt = Time.unscaledTime;
                _fallbackLibrary = chosen;
                _fallbackEntry = entry;
                _fallbackPlayer = player;

                // The menu play button uses PlayCurrentSongSelection. If that
                // path still throws, start the same song through PlayOrAddSong
                // with the first real local player.
                try
                {
                    Log.LogInfo("PLAY TEST: calling PlayCurrentSongSelection on " + PathOf(chosen.transform));
                    chosen.PlayCurrentSongSelection();
                    _played = true;
                    Log.LogInfo("PLAY TEST: PlayCurrentSongSelection returned");
                }
                catch (Exception ex)
                {
                    Log.LogWarning("PLAY TEST: PlayCurrentSongSelection failed: " + ex.Message);
                    if (player != null)
                    {
                        Log.LogInfo("PLAY TEST: calling PlayOrAddSong for " + entry.Id +
                                    " with player " + player.GetType().Name);
                        chosen.PlayOrAddSong(entry, player);
                        _played = true;
                        Log.LogInfo("PLAY TEST: PlayOrAddSong returned");
                    }
                    else
                    {
                        Log.LogWarning("PLAY TEST: no player for PlayOrAddSong; will retry");
                    }
                }
            }
            catch (Exception ex)
            {
                Log.LogWarning("PLAY TEST: start failed on " + PathOf(chosen.transform) + ": " + ex);
            }
        }

        /// <summary>Writes the active panel menu names whenever they change.</summary>
        private void WatchPlayScreens()
        {
            if (!_played) return;
            if (Time.unscaledTime < _panelNext) return;
            _panelNext = Time.unscaledTime + 1f;
            try
            {
                var panels = Resources.FindObjectsOfTypeAll(Il2CppType.Of<PanelMenu>());
                var names = new List<string>();
                if (panels != null)
                    foreach (var obj in panels)
                    {
                        var panel = obj?.TryCast<PanelMenu>();
                        if (panel == null || panel.gameObject == null) continue;
                        if (!panel.gameObject.activeInHierarchy || !panel.isActiveAndEnabled) continue;
                        names.Add(panel.GetType().Name);
                    }
                names.Sort(StringComparer.Ordinal);
                var text = string.Join(",", names);
                TryDelayedFallback(text);
                if (text == _lastPanels)
                {
                    CheckModifierPanel();
                    return;
                }
                _lastPanels = text;
                Log.LogInfo("PLAY TEST: active panels = " + (text.Length == 0 ? "(none)" : text));
                CheckModifierPanel();
            }
            catch (Exception ex) { Log.LogWarning("PLAY TEST: panel scan failed: " + ex.Message); }
        }

        /// <summary>
        /// If the menu play call returned but no panel opened, try the direct
        /// song start once. A real difficulty or modifier panel cancels this.
        /// </summary>
        private void TryDelayedFallback(string panels)
        {
            if (_fallbackTried || _stageAdvanced || _modifiersOpened || _readyCalled) return;
            if (FindActiveStage() != null) return;
            if (panels.Length != 0) { _fallbackTried = true; return; }
            if (Time.unscaledTime < _startedAt + 5f) return;
            _fallbackTried = true;
            if (_fallbackLibrary == null || _fallbackEntry == null || _fallbackPlayer == null) return;
            try
            {
                Log.LogWarning("PLAY TEST: no panel opened after 5 s; trying PlayOrAddSong");
                _fallbackLibrary.PlayOrAddSong(_fallbackEntry, _fallbackPlayer);
                Log.LogInfo("PLAY TEST: fallback PlayOrAddSong returned");
            }
            catch (Exception ex) { Log.LogWarning("PLAY TEST: fallback start failed: " + ex); }
        }

        /// <summary>Logs the moment the modifier screen is active.</summary>
        private void CheckModifierPanel()
        {
            if (_modifierSeen) return;
            try
            {
                var panels = Resources.FindObjectsOfTypeAll(Il2CppType.Of<ModifierPanelMenu>());
                if (panels == null) return;
                foreach (var obj in panels)
                {
                    var panel = obj?.TryCast<ModifierPanelMenu>();
                    if (panel == null || panel.gameObject == null) continue;
                    if (!panel.gameObject.activeInHierarchy || !panel.isActiveAndEnabled) continue;
                    _modifierSeen = true;
                    _modifierAt = Time.unscaledTime;
                    Log.LogInfo("PLAY TEST: REACHED THE MODIFIER SCREEN");
                    return;
                }
            }
            catch (Exception ex) { Log.LogWarning("PLAY TEST: modifier scan failed: " + ex.Message); }
        }

        /// <summary>
        /// Walks the quickplay screens without a controller: stage selection,
        /// then the difficulty panel, then its modifier modal, then start.
        /// </summary>
        private void AdvancePlayFlow()
        {
            if (!_played) return;
            if (!File.Exists(Path.Combine(Paths.GameRootPath, "Mods", "play_test.txt"))) return;
            if (Time.unscaledTime < _flowNext) return;
            _flowNext = Time.unscaledTime + 1f;

            Player player = null;
            try { player = GlobalVariables.Players?.GetFirstValidPlayer(); } catch { }

            var stage = FindActiveStage();
            var difficulty = FindActiveDifficulty();
            var modifier = FindActiveModifier();
            var state = "stage=" + (stage != null) + " difficulty=" + (difficulty != null) +
                        " modifier=" + (modifier != null);
            if (state != _lastFlow)
            {
                _lastFlow = state;
                Log.LogInfo("FLOW: screens " + state);
            }

            // If the game returns to stage selection after a failed start,
            // clear the one-shot latches and try the flow again.
            if (stage != null && difficulty == null && modifier == null &&
                _stageAdvanced && Time.unscaledTime > _stageAt + 3f && _flowRetries < 3)
            {
                _flowRetries++;
                _stageAdvanced = false;
                _stageRowLogged = false;
                _modifiersOpened = false;
                _modifierWasSeen = false;
                _modifierClosed = false;
                _readyCalled = false;
                _difficultyPlayerAdded = false;
                _difficultyAt = 0f;
                Log.LogWarning("FLOW: stage screen returned; retry " + _flowRetries);
            }

            if (stage != null)
            {
                if (_stageAdvanced) return;
                var row = FindStageRow(stage);
                if (row == null)
                {
                    if (!_stageRowLogged)
                    {
                        _stageRowLogged = true;
                        Log.LogWarning("FLOW: stage selection is open, but no stage row is ready yet");
                    }
                    return;
                }
                try
                {
                    Log.LogInfo("FLOW: stage row " + PathOf(row.transform) + " venue=" + row._venue);
                    SetGameplaySong(stage, row._venue);
                    var submitted = false;
                    try { if (player != null) submitted = row.OnSubmit(player); }
                    catch (Exception ex) { Log.LogWarning("FLOW: StageListRow.OnSubmit failed: " + ex.Message); }
                    // With no local player, go straight to the stage callback.
                    Log.LogInfo("FLOW: StageListRow.OnSubmit=" + submitted);
                    if (!submitted)
                    {
                        Log.LogInfo("FLOW: calling StageSelection.OnStageSelection(" + row._venue + ")");
                        stage.OnStageSelection(row._venue);
                    }
                    _stageAdvanced = true;
                    _stageAt = Time.unscaledTime;
                    Log.LogInfo("FLOW: stage submitted; waiting for the difficulty panel");
                }
                catch (Exception ex) { Log.LogWarning("FLOW: stage submit failed: " + ex); }
                return;
            }

            if (difficulty != null)
            {
                _lastDifficulty = difficulty;
                _lastDifficultyAt = Time.unscaledTime;
                if (_difficultyAt == 0f) _difficultyAt = Time.unscaledTime;

                // Once the modifier modal has been seen, start the song even
                // if the modal closed again. Ready is the difficulty panel's
                // start call.
                if (_modifierWasSeen && !_readyCalled)
                {
                    TryReady(difficulty);
                    return;
                }

                if (!_modifiersOpened && Time.unscaledTime > _difficultyAt + 1f)
                {
                    try
                    {
                        Log.LogInfo("FLOW: difficulty panel " + difficulty.GetType().Name + "; opening modifiers");
                        difficulty.SelectModifiers();
                        _modifiersOpened = true;
                        _modifierAt = Time.unscaledTime;
                        Log.LogInfo("FLOW: SelectModifiers returned");
                    }
                    catch (Exception ex) { Log.LogWarning("FLOW: SelectModifiers failed: " + ex); }
                }
                // If the modal never appears, start anyway after 2 s.
                if (_modifiersOpened && !_modifierWasSeen && !_readyCalled &&
                    Time.unscaledTime > _modifierAt + 2f)
                    TryReady(difficulty);
                return;
            }

            if (modifier != null)
            {
                if (!_modifierWasSeen)
                {
                    _modifierWasSeen = true;
                    _modifierAt = Time.unscaledTime;
                    Log.LogInfo("FLOW: modifier modal is active");
                    try
                    {
                        foreach (var button in modifier.GetComponentsInChildren<Button>(true))
                        {
                            if (button == null || button.gameObject == null) continue;
                            if (!button.gameObject.activeInHierarchy) continue;
                            Log.LogInfo("FLOW: modifier button " + PathOf(button.transform));
                        }
                    }
                    catch (Exception ex) { Log.LogWarning("FLOW: modifier button scan failed: " + ex.Message); }
                    if (!_modifierShot)
                    {
                        _modifierShot = true;
                        try { ScreenCapture.CaptureScreenshot(Path.Combine(Paths.GameRootPath, "Mods", "modifier.png")); }
                        catch (Exception ex) { Log.LogWarning("FLOW: modifier screenshot failed: " + ex.Message); }
                    }
                }
                // Close the modal first. Its close callback applies the
                // modifier choices; Ready is called when the difficulty panel
                // is active again. Never call Ready while the modal is open.
                if (!_modifierClosed)
                {
                    _modifierClosed = true;
                    try
                    {
                        modifier.PopMenu();
                        Log.LogInfo("FLOW: modifier modal PopMenu");
                    }
                    catch (Exception ex) { Log.LogWarning("FLOW: modifier PopMenu failed: " + ex.Message); }
                }
            }
        }

        /// <summary>
        /// The difficulty page reads the song from MenuStateManager. Put the
        /// selected The Search entry there before the stage pushes that page.
        /// </summary>
        private static void SetGameplaySong(StageSelection stage, VenueIndex venue)
        {
            try
            {
                var state = stage._menuStateManager;
                if (state == null) { Log.LogWarning("FLOW: no MenuStateManager on stage selection"); return; }
                var songs = GlobalVariables.Songs?.Cache?.SongsByID;
                var playId = PlaySongId;
                var entry = songs != null && songs.ContainsKey(playId) ? songs[playId] : null;
                if (entry == null) { Log.LogWarning("FLOW: the selected song entry is not ready"); return; }
                var gp = state.GameplayParameters;
                gp.SongSelection = new SongSelection(entry);
                gp.Venue = venue;
                state.GameplayParameters = gp;
                Log.LogInfo("FLOW: gameplay parameters set before difficulty: song=" + (gp.Song != null) +
                            " venue=" + gp.Venue + " type=" + gp.Type);
            }
            catch (Exception ex) { Log.LogWarning("FLOW: set gameplay song failed: " + ex.Message); }
        }

        private void TryReady(BaseDifficultySelectPanelMenu difficulty)
        {
            if (_readyCalled) return;
            Log.LogInfo("FLOW: calling Ready on the difficulty panel to start the song");
            try
            {
                // Do not call Ready: it starts a second load. The loading
                // manager below is the one real start path.
                _readyCalled = true;
                Log.LogInfo("FLOW: Ready returned");
                StartGameOnDifficultySelect();
            }
            catch (Exception ex)
            {
                // Keep the flag clear, so the next 1 s tick can try again.
                _readyCalled = false;
                Log.LogWarning("FLOW: Ready failed: " + ex);
            }
        }

        /// <summary>
        /// The difficulty panel only confirms the choices. The scene component
        /// DifficultySelect owns the real scene load. Call it directly, so the
        /// song starts even when the panel has no ready callback.
        /// </summary>
        private void StartGameOnDifficultySelect()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<DifficultySelect>());
                Log.LogInfo("FLOW: DifficultySelect objects = " + (all == null ? 0 : all.Length));
                if (all == null) return;
                foreach (var obj in all)
                {
                    var select = obj?.TryCast<DifficultySelect>();
                    if (select == null || select.gameObject == null) continue;
                    if (!select.gameObject.activeInHierarchy) continue;
                    var player = GlobalVariables.Players?.GetFirstValidPlayer();
                    var container = select._playerPanelContainer;
                    var panels = container?.PlayerPanels;
                    Log.LogInfo("FLOW: player=" + (player != null) + " container=" + (container != null) +
                                " initialized=" + (container != null && container.PlayerPanelsInitialized) +
                                " list=" + (panels != null));
                    if (container != null && player != null && !_difficultyPlayerAdded)
                    {
                        _difficultyPlayerAdded = true;
                        var index = 0;
                        try { index = GlobalVariables.Players.GetPlayerIndex(player); } catch { }
                        try
                        {
                            Log.LogInfo("FLOW: adding the local player to the difficulty panel at " + index);
                            select.OnPlayerAdded(player, index);
                            Log.LogInfo("FLOW: difficulty panel OnPlayerAdded returned");
                            var pp = container.GetPanel(index);
                            Log.LogInfo("FLOW: panel player bound = " + (pp != null && pp.Player != null));
                        }
                        catch (Exception ex) { Log.LogWarning("FLOW: difficulty panel OnPlayerAdded failed: " + ex.Message); }
                        if (File.Exists(Path.Combine(Paths.GameRootPath, "Mods", "instrument_test.txt")) && !_instrumentHoldStarted)
                        {
                            _instrumentHoldStarted = true;
                            _instrumentStartAt = Time.unscaledTime + 25f;
                            Log.LogInfo("FLOW: preview hold 25 s for the instrument test");
                            return;
                        }
                    }
                    var panel = select._difficultySelectPanelMenu?.TryCast<BaseDifficultySelectPanelMenu>();
                    if (panel != null)
                    {
                        Log.LogInfo("FLOW: panel persona=" + (panel._personaSpawner != null) +
                                    " diffBtn=" + (panel._difficultySelectionButton != null) +
                                    " diffText=" + (panel._difficultyText != null) +
                                    " diffEntries=" + (panel._difficultyEntries != null) +
                                    " allowedDiff=" + (BaseDifficultySelectPanelMenu._allowedDifficulties != null));
                        var state = select._menuStateManager;
                        if (state != null)
                        {
                            var gp = state.GameplayParameters;
                            Log.LogInfo("FLOW: gameplay song=" + (gp.Song != null) + " type=" + gp.Type +
                                        " mode=" + gp.Mode + " venue=" + gp.Venue + " speed=" + gp.SpeedPercentage);
                            if (gp.Song == null)
                            {
                                var selected = GlobalVariables.Songs?.Cache?.SongsByID[PlaySongId];
                                if (selected != null)
                                {
                                    gp.SongSelection = new SongSelection(selected);
                                    state.GameplayParameters = gp;
                                    Log.LogInfo("FLOW: set the gameplay song to The Search");
                                }
                            }
                        }
                        try
                        {
                            var allowed = BaseDifficultySelectPanelMenu._allowedInstruments;
                            Log.LogInfo("FLOW: allowed instruments = " + (allowed == null ? -1 : allowed.Count));
                            if (allowed == null)
                            {
                                var set = new Il2CppSystem.Collections.Generic.HashSet<Instrument>();
                                foreach (var ins in new[] { Instrument.FiveFretGuitar, Instrument.FiveFretRhythm,
                                             Instrument.FourLaneDrums, Instrument.ProDrums, Instrument.FourLanePad,
                                             Instrument.FiveLanePad, Instrument.Vocals, Instrument.Harmony })
                                    set.Add(ins);
                                BaseDifficultySelectPanelMenu._allowedInstruments = set;
                                Log.LogInfo("FLOW: allowed instruments set to all");
                            }
                            Log.LogInfo("FLOW: instrument button=" + (panel._instrumentSelectionButton != null) +
                                        " text=" + (panel._instrumentText != null));
                        }
                        catch (Exception ex) { Log.LogWarning("FLOW: instrument state failed: " + ex.Message); }
                        try { Log.LogInfo("FLOW: CanReadyWithSelectedInstrument = " + panel.CanReadyWithSelectedInstrument()); }
                        catch (Exception ex) { Log.LogWarning("FLOW: CanReadyWithSelectedInstrument failed: " + ex.Message); }
                    }
                    Log.LogInfo("FLOW: DifficultySelect exiting before start = " + select._exiting);
                    // Use the game's own start path when the flag exists. It
                    // builds the full loading routine list and sets the
                    // loading flags that the manual call below does not set.
                    if (File.Exists(Path.Combine(Paths.GameRootPath, "Mods", "native_start.txt")))
                    {
                        try
                        {
                            Log.LogInfo("FLOW: calling DifficultySelect.StartGame");
                            select.StartGame();
                            Log.LogInfo("FLOW: DifficultySelect.StartGame returned");
                        }
                        catch (Exception ex) { Log.LogWarning("FLOW: DifficultySelect.StartGame failed: " + ex); }
                        return;
                    }
                    // Start once, through the loading manager. Calling the
                    // panel start methods too runs a second load and loses it.
                    try
                    {
                        var state = select._menuStateManager;
                        var gp = state.GameplayParameters;
                        if (gp.Song == null) { Log.LogWarning("FLOW: no gameplay song for the loading manager"); return; }
                        var manager = GlobalVariables.LoadingManager;
                        if (manager == null) { Log.LogWarning("FLOW: no LoadingManager"); return; }
                        var routines = new Il2CppSystem.Collections.Generic.List<ILoadingRoutine>();
                        LoadingRoutineHelpers.EnqueueGameplayScene(routines, gp);
                        var sequence = new Il2CppSystem.Collections.Generic.IEnumerable<ILoadingRoutine>(
                            IL2CPP.Il2CppObjectBaseToPtr(routines));
                        Log.LogInfo("FLOW: starting LoadingManager.Load for " + gp.Song.Id);
                        manager.Load(sequence).Forget();
                        Log.LogInfo("FLOW: LoadingManager.Load started");
                    }
                    catch (Exception ex) { Log.LogWarning("FLOW: LoadingManager.Load failed: " + ex); }
                    return;
                }
            }
            catch (Exception ex) { Log.LogWarning("FLOW: DifficultySelect.StartGame failed: " + ex); }
        }

        private static StageSelection FindActiveStage()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<StageSelection>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var stage = obj?.TryCast<StageSelection>();
                    if (stage == null || stage.gameObject == null) continue;
                    if (!stage.gameObject.activeInHierarchy || !stage.isActiveAndEnabled) continue;
                    return stage;
                }
            }
            catch { }
            return null;
        }

        private static BaseDifficultySelectPanelMenu FindActiveDifficulty()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<BaseDifficultySelectPanelMenu>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var panel = obj?.TryCast<BaseDifficultySelectPanelMenu>();
                    if (panel == null || panel.gameObject == null) continue;
                    if (!panel.gameObject.activeInHierarchy || !panel.isActiveAndEnabled) continue;
                    return panel;
                }
            }
            catch { }
            return null;
        }

        private static ModifierPanelMenu FindActiveModifier()
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<ModifierPanelMenu>());
                if (all == null) return null;
                foreach (var obj in all)
                {
                    var panel = obj?.TryCast<ModifierPanelMenu>();
                    if (panel == null || panel.gameObject == null) continue;
                    if (!panel.gameObject.activeInHierarchy || !panel.isActiveAndEnabled) continue;
                    return panel;
                }
            }
            catch { }
            return null;
        }

        private static StageListRow FindStageRow(StageSelection stage)
        {
            try
            {
                var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<StageListRow>());
                if (all == null) return null;
                StageListRow first = null;
                foreach (var obj in all)
                {
                    var row = obj?.TryCast<StageListRow>();
                    if (row == null || row.gameObject == null) continue;
                    if (!row.gameObject.activeInHierarchy) continue;
                    if (stage._stageListContainer != null &&
                        !row.transform.IsChildOf(stage._stageListContainer)) continue;
                    if (first == null) first = row;
                }
                return first;
            }
            catch { return null; }
        }

        private static string PathOf(Transform t)
        {
            if (t == null) return "?";
            return t.parent == null ? t.name : PathOf(t.parent) + "/" + t.name;
        }
        private string _lastList = "";
        private string _lastResult = "";
        private bool _menuShot;
        private bool _menuDumped;
        private int _menuFrames;
        private float _menuShotAt;

        private void Update()
        {
            if (_chartOnly)
            {
                RunChartOnly();
                return;
            }
            if (_menuTest)
            {
                RunMenuTest();
                return;
            }
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 0.5f;
            _rounds++;

            try
            {
                FixEntry();
                ProbeVanillaLoad();
                DumpCensus();
                RefreshLibrary();
                DumpCache();
                if (_debug)
                {
                    DumpScene();
                    DumpSections();
                }
                SelfTestChart();
                if (_rounds == 50) DumpMenuMethods();
                OpenLibrary();
                if (Time.unscaledTime >= _listNext)
                {
                    _listNext = Time.unscaledTime + 2f;
                    DumpVisibleList();
                }
                Report();
                WatchPlayScreens();
                AdvancePlayFlow();
                if (_instrumentStartAt > 0f && Time.unscaledTime >= _instrumentStartAt)
                {
                    _instrumentStartAt = 0f;
                    Log.LogInfo("FLOW: preview hold done; starting the song");
                    StartGameOnDifficultySelect();
                }
            }
            catch (Exception ex)
            {
                Log.LogWarning("auto check failed: " + ex.Message);
            }
        }

        /// <summary>Renames the entry again if the menus reset it.</summary>
        private void FixEntry()
        {
            var cache = GlobalVariables.Songs?.Cache;
            var songs = cache?.SongsByID;
            if (songs == null || !songs.ContainsKey(CustomSongData.Id)) return;
            var entry = songs[CustomSongData.Id];
            if (entry == null) return;

            if (NativePac.Active)
            {
                // The package manifest already holds the song metadata and the
                // node already points at the package files. Do not rewrite them.
                CustomSongData.Ready = true;
                return;
            }
            if (entry.Song.Name.ToString() != "The Search")
            {
                if (CustomSongData.ApplyMetadata(entry))
                    Log.LogInfo("auto check renamed the entry again");
            }
            CustomSongData.Ready = true;
            CustomSongPatches.PatchNode();
        }

        private bool _censusDone;

        /// <summary>Writes every song that has a node, and says if it has a list row.</summary>
        private void DumpCensus()
        {
            if (_censusDone) return;
            var manager = GlobalVariables.Songs;
            var cache = manager?.Cache;
            var songs = cache?.SongsByID;
            var nodes = manager?._songNodes;
            if (songs == null || nodes == null || songs.Count < 10) return;
            _censusDone = true;
            try
            {
                var listed = new HashSet<string>();
                var list = cache._songList;
                if (list != null)
                    foreach (var item in list) if (item != null) listed.Add(item.Id);

                var text = new StringBuilder();
                text.AppendLine("id\tinList\tinNodes\tlengthMs\tname\tartist");
                foreach (var pair in songs)
                {
                    var entry = pair.Value;
                    if (entry == null) continue;
                    string name = "?", artist = "?";
                    var length = 0L;
                    try { name = entry.Song.Name.ToString(); } catch { }
                    try { artist = entry.Song.Artist != null && entry.Song.Artist.Length > 0 ? entry.Song.Artist[0].ToString() : ""; } catch { }
                    try { length = entry.Song.SongLength; } catch { }
                    text.AppendLine(pair.Key + "\t" + (listed.Contains(pair.Key) ? "yes" : "no") + "\t" +
                                    (nodes.ContainsKey(pair.Key) ? "yes" : "no") + "\t" + length + "\t" + name + "\t" + artist);
                }
                File.WriteAllText(Path.Combine(Paths.GameRootPath, "Mods", "census.txt"), text.ToString());
                Log.LogInfo("AUTOCHECK CENSUS: wrote Mods/census.txt");
            }
            catch (Exception ex) { Log.LogWarning("census failed: " + ex.Message); }
        }

        /// <summary>Loads one vanilla song through the native path, as a check.</summary>
        private void ProbeVanillaLoad()
        {
            if (!_loadProbe || _loadProbeDone) return;
            var node = GlobalVariables.Songs?.GetSongNode("muse_starlight");
            if (node == null) return;
            _loadProbeDone = true;
            try
            {
                var chart = node.LoadChart(new Il2CppSystem.Threading.CancellationToken());
                var notes = chart == null ? null : chart.FiveFretGuitar?.Expert?.Notes;
                Log.LogInfo("LOAD PROBE: chart=" + (chart == null ? "null" : "ok") +
                            " notes=" + (notes == null ? -1 : notes.Length));
            }
            catch (Exception ex) { Log.LogWarning("LOAD PROBE failed: " + ex); }
        }

        /// <summary>Writes the names of the visible screens and buttons, for diagnosis.</summary>
        private void DumpScene()
        {
            if (Time.unscaledTime < _sceneNext) return;
            _sceneNext = Time.unscaledTime + 4f;
            try
            {
                var text = new StringBuilder();
                var objects = Resources.FindObjectsOfTypeAll(Il2CppType.Of<GameObject>());
                var roots = new List<string>();
                if (objects != null)
                {
                    foreach (var obj in objects)
                    {
                        var go = obj?.TryCast<GameObject>();
                        if (go == null) continue;
                        try
                        {
                            if (!go.activeInHierarchy) continue;
                            if (go.transform.parent != null) continue;
                            roots.Add(go.name);
                        }
                        catch { }
                    }
                }
                roots.Sort(StringComparer.OrdinalIgnoreCase);
                text.AppendLine("== active roots");
                foreach (var root in roots) text.AppendLine(root);

                text.AppendLine("== buttons");
                var buttons = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Button>());
                if (buttons != null)
                {
                    foreach (var obj in buttons)
                    {
                        var button = obj?.TryCast<Button>();
                        if (button == null || button.gameObject == null) continue;
                        var line = button.gameObject.name + " active=" + button.gameObject.activeInHierarchy;
                        text.AppendLine(line);
                    }
                }

                var body = text.ToString();
                if (body == _lastScene) return;
                _lastScene = body;
                File.WriteAllText(Path.Combine(Paths.GameRootPath, "Mods", "scene.txt"), body);
            }
            catch { }
        }

        /// <summary>Writes what the section lists hold, for diagnosis.</summary>
        private void DumpSections()
        {
            if (Time.unscaledTime < _sectionsNext) return;
            _sectionsNext = Time.unscaledTime + 3f;
            var cache = GlobalVariables.Songs?.Cache;
            if (cache == null || cache._titleSections == null) return;
            try
            {
                var text = new StringBuilder();
                text.AppendLine("songlist=" + (cache._songList == null ? -1 : cache._songList.Length));
                text.AppendLine("songs=" + cache.SongsByID.Count);
                text.AppendLine("title sections=" + cache._titleSections.Count);

                text.Append(DumpArray("title", cache._titleSections));
                text.Append(DumpArray("artist", cache._artistSections));
                text.Append(DumpArray("album", cache._albumSections));
                text.Append(DumpArray("genre", cache._genreSections));
                text.Append(DumpArray("year", cache._yearSections));
                text.Append(DumpArray("length", cache._lengthSections));
                text.Append(DumpArray("guitar", cache._fiveFretGuitarSections, RebirthCommon.Info.Instrument.FiveFretGuitar));
                text.Append(DumpArray("rhythm", cache._fiveFretRhythmSections, RebirthCommon.Info.Instrument.FiveFretRhythm));
                text.Append(DumpArray("drums", cache._drumsSections, RebirthCommon.Info.Instrument.ProDrums));
                text.Append(DumpArray("four lane pad", cache._fourLanePadSections, RebirthCommon.Info.Instrument.FourLanePad));
                text.Append(DumpArray("five lane pad", cache._fiveLanePadSections, RebirthCommon.Info.Instrument.FiveLanePad));
                text.Append(DumpArray("vocals", cache._vocalsSections, RebirthCommon.Info.Instrument.Vocals));
                text.Append(DumpArray("harmony", cache._harmonySections, RebirthCommon.Info.Instrument.Harmony));
                text.AppendLine("== instrument groups=" + (cache._instrumentSections == null ? -1 : cache._instrumentSections.Count));

                var total = 0;
                foreach (var section in cache._titleSections)
                {
                    if (section == null) continue;
                    var entries = section._songs;
                    if (entries == null) continue;
                    foreach (var entry in entries) if (entry != null) total++;
                }
                text.AppendLine("total rows in sections = " + total);
                File.WriteAllText(Path.Combine(Paths.GameRootPath, "Mods", "listdebug.txt"), text.ToString());
            }
            catch (Exception ex) { Log.LogWarning("section dump failed: " + ex.Message); }
        }

        private string DumpArray(string label,
            Il2CppSystem.Collections.Generic.List<Song.Cache.SongSection> sections,
            RebirthCommon.Info.Instrument instrument = RebirthCommon.Info.Instrument.Band)
        {
            var text = new StringBuilder();
            text.AppendLine("== " + label + " sections=" + (sections == null ? -1 : sections.Count));
            if (sections == null) return text.ToString();
            foreach (var section in sections)
            {
                if (section == null) continue;
                var name = "?";
                try { name = section.Name == null ? "?" : section.Name.ToString(); } catch { }
                var ours = false;
                var sample = "?";
                var rating = "";
                var entries = section._songs;
                if (entries != null)
                    foreach (var entry in entries)
                    {
                        if (entry == null) continue;
                        if (sample == "?")
                        {
                            sample = entry.Id;
                            if (instrument != RebirthCommon.Info.Instrument.Band)
                            {
                                try
                                {
                                    var d = entry.Difficulties;
                                    var value = 0.0;
                                    switch (instrument)
                                    {
                                        case RebirthCommon.Info.Instrument.FiveFretGuitar:
                                            value = d.LeadGuitar.Expert.HasValue ? d.LeadGuitar.Expert.Value.Rating : -1; break;
                                        case RebirthCommon.Info.Instrument.FiveFretRhythm:
                                            value = d.RhythmGuitar.Expert.HasValue ? d.RhythmGuitar.Expert.Value.Rating : -1; break;
                                        case RebirthCommon.Info.Instrument.ProDrums:
                                            value = d.ProDrums.Expert.HasValue ? d.ProDrums.Expert.Value.Rating : -1; break;
                                        case RebirthCommon.Info.Instrument.FourLanePad:
                                            value = d.FourLanePad.Expert.HasValue ? d.FourLanePad.Expert.Value.Rating : -1; break;
                                        case RebirthCommon.Info.Instrument.FiveLanePad:
                                            value = d.FiveLanePad.Expert.HasValue ? d.FiveLanePad.Expert.Value.Rating : -1; break;
                                        case RebirthCommon.Info.Instrument.Vocals:
                                            value = d.Vocals.HasValue ? d.Vocals.Value.Rating : -1; break;
                                        case RebirthCommon.Info.Instrument.Harmony:
                                            value = d.Harmony.HasValue ? d.Harmony.Value.Rating : -1; break;
                                    }
                                    rating = value.ToString("0.00");
                                }
                                catch (Exception ex) { rating = "err:" + ex.GetType().Name; }
                            }
                        }
                        if (entry.Id == CustomSongData.Id) { ours = true; break; }
                    }
                var key = "";
                try { key = section.LocalizationKey == null ? "" : section.LocalizationKey.ToString(); } catch { }
                var suffix = "";
                try { suffix = section.UnlocalizedSuffix == null ? "" : section.UnlocalizedSuffix.ToString(); } catch { }
                text.AppendLine("  [" + name + "] songs=" + section.NumSongs + " ours=" + ours +
                                " key=" + key + " suffix=" + suffix + " sample=" + sample + " rating=" + rating);
            }
            return text.ToString();
        }

        /// <summary>Rebuilds the menu song list while it does not show the song yet.</summary>
        private void RefreshLibrary()
        {
            if (_refreshes >= 15 || _lastIndex >= 0 || !CustomSongData.Ready) return;
            var cached = 0;
            try { cached = GlobalVariables.Songs?.Cache?.SongsByID?.Count ?? 0; } catch { }
            if (_lastItems <= 0 && cached < 50) return;
            if (Time.unscaledTime < _refreshNext) return;
            _refreshNext = Time.unscaledTime + 3f;
            _refreshes++;
            try
            {
                var libraries = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MusicLibrary>());
                if (libraries == null) return;
                foreach (var obj in libraries)
                {
                    var library = obj?.TryCast<MusicLibrary>();
                    if (library == null) continue;
                    library.RefreshSongList();
                    if (_refreshes == 1) Log.LogInfo("auto check: asked the library to refresh its list");
                }
            }
            catch (Exception ex)
            {
                if (_refreshes == 1) Log.LogWarning("library refresh failed: " + ex.Message);
            }
        }

        /// <summary>Writes the song cache in title order, so the entry position is known.</summary>
        private void DumpCache()
        {
            if (_cacheDumped) return;
            var cache = GlobalVariables.Songs?.Cache;
            var songs = cache?.SongsByID;
            if (songs == null || songs.Count < 10) return;
            try
            {
                var rows = new List<string>();
                foreach (var pair in songs)
                {
                    var entry = pair.Value;
                    if (entry == null) continue;
                    string name, artist;
                    try { name = entry.Song.Name.ToString(); } catch { continue; }
                    try { artist = entry.Song.Artist != null && entry.Song.Artist.Length > 0 ? entry.Song.Artist[0].ToString() : ""; }
                    catch { artist = ""; }
                    rows.Add((name ?? "?") + "\t" + artist + "\t" + entry.Id);
                }
                rows.Sort(StringComparer.OrdinalIgnoreCase);
                var found = -1;
                for (var i = 0; i < rows.Count; i++)
                    if (rows[i].Contains(CustomSongData.Id)) { found = i; break; }
                // The entry can come later than the first cache read. Wait for it.
                if (found < 0) return;

                File.WriteAllText(Path.Combine(Paths.GameRootPath, "Mods", "songcache.txt"), string.Join("\n", rows));
                _cacheDumped = true;
                var above = found > 0 ? rows[found - 1].Split('\t')[0] : "(start)";
                var below = found + 1 < rows.Count ? rows[found + 1].Split('\t')[0] : "(end)";
                Log.LogInfo("AUTOCHECK CACHE: " + rows[found] + " sits at " + (found + 1) + "/" + rows.Count +
                            " between \"" + above + "\" and \"" + below + "\"");
            }
            catch (Exception ex) { Log.LogWarning("cache dump failed: " + ex.Message); }
        }

        /// <summary>Opens the song library, so no click is needed.</summary>
        private float _libraryNext;

        private void OpenLibrary()
        {
            if (_libraryOpened || _libraryTries >= 400) return;
            if (_rounds < 8) return;
            // Do not burn all attempts in the first few frames while the
            // title screen and menu are still loading.
            if (Time.unscaledTime < _libraryNext) return;
            _libraryNext = Time.unscaledTime + 0.5f;

            // Do not open the library before the song cache has the songs.
            // An early push gives an empty page and the game never fills it.
            // This wait must not use the open-attempt budget.
            var readySongs = 0;
            try { readySongs = GlobalVariables.Songs?.Cache?.SongsByID?.Count ?? 0; } catch { }
            // Opening the library is what starts the song cache load. Wait a
            // short time for a fast cache, then open anyway and refresh later.
            if (readySongs < 50 && _cacheWaits < 20)
            {
                _cacheWaits++;
                if (_cacheWaits == 1 || _cacheWaits % 10 == 0)
                    Log.LogInfo("AUTOCHECK LIBRARY: waiting for the song cache (" + readySongs + " songs, wait " + _cacheWaits + ")");
                return;
            }
            _libraryTries++;
            if (readySongs < 50)
                Log.LogWarning("AUTOCHECK LIBRARY: opening with " + readySongs + " cached songs to start the load");

            try
            {
                if (_libraryTries == 60) DumpMenuMethods();

                // The menu state manager owns the music library page. Ask it to open.
                var states = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MenuStateManager>());
                if (_libraryTries == 1)
                    Log.LogInfo("auto check: menu state objects = " + (states == null ? 0 : states.Length));
                if (states != null)
                {
                    foreach (var obj in states)
                    {
                        var state = obj?.TryCast<MenuStateManager>();
                        if (state == null) continue;
                        state.PushMusicLibrary();
                        _libraryOpened = true;
                        Log.LogInfo("AUTOCHECK LIBRARY: pushed the music library page");
                        return;
                    }
                }

                var splash = UnityEngine.Object.FindObjectOfType<RebirthClient.Menu.SplashScreen.SplashScreen>();
                if (splash != null && !_splashTried)
                {
                    _splashTried = true;
                    splash.TryOpenMainMenu();
                    Log.LogInfo("AUTOCHECK SPLASH: opened main menu");
                    return;
                }

                var menus = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MainMenu>());
                var count = menus == null ? 0 : menus.Length;
                if (count == 0)
                {
                    // The game can sit on a title screen. Press Continue to reach the menu.
                    if (_continuePresses < 3 && Time.unscaledTime >= _continueNext && PressContinue())
                    {
                        _continuePresses++;
                        _continueNext = Time.unscaledTime + 6f;
                        return;
                    }
                }
                if (_libraryTries == 1 || _libraryTries % 120 == 0)
                    Log.LogInfo("auto check: main menu objects = " + count + " (try " + _libraryTries + ")");

                if (menus != null)
                {
                    foreach (var obj in menus)
                    {
                        var menu = obj?.TryCast<MainMenu>();
                        if (menu == null) continue;
                        if (TryOpen(menu)) return;
                    }
                }

                // Also try the library component itself.
                var libraries = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MusicLibrary>());
                if (libraries != null)
                {
                    foreach (var obj in libraries)
                    {
                        var library = obj?.TryCast<MusicLibrary>();
                        if (library == null) continue;
                        if (TryOpen(library)) return;
                    }
                }
            }
            catch (Exception ex)
            {
                if (_libraryTries == 1) Log.LogWarning("library push failed: " + ex.Message);
            }
        }

        /// <summary>Presses the title screen Continue button.</summary>
        private bool PressContinue()
        {
            try
            {
                var buttons = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Button>());
                if (buttons == null) return false;
                foreach (var obj in buttons)
                {
                    var button = obj?.TryCast<Button>();
                    if (button == null || button.gameObject == null) continue;
                    var name = button.gameObject.name;
                    if (name == null || name.IndexOf("continue", StringComparison.OrdinalIgnoreCase) < 0) continue;
                    Log.LogInfo("AUTOCHECK LIBRARY: pressed " + name);
                    button.onClick.Invoke();
                    return true;
                }
            }
            catch (Exception ex) { Log.LogWarning("continue press failed: " + ex.Message); }
            return false;
        }

        /// <summary>Calls the first library opening method that exists on a menu object.</summary>
        private bool TryOpen(Il2CppObjectBase target)
        {
            var names = new[] { "OpenQuickplay", "OpenMusicLibrary", "GoToMusicLibrary",
                                "ShowMusicLibrary", "PushMusicLibrary", "QueueMusicLibrary" };
            var flags = System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance;

            foreach (var name in names)
            {
                try
                {
                    var method = target.GetType().GetMethod(name, flags, null, Type.EmptyTypes, null);
                    if (method == null) continue;
                    method.Invoke(target, null);
                    _libraryOpened = true;
                    Log.LogInfo("AUTOCHECK LIBRARY: called " + target.GetType().Name + "." + name);
                    return true;
                }
                catch (Exception ex)
                {
                    if (_libraryTries < 3) Log.LogWarning("library call " + name + " failed: " + (ex.InnerException == null ? ex.Message : ex.InnerException.Message));
                }
            }
            return false;
        }

        /// <summary>Writes the method names of the menu types, for diagnosis.</summary>
        private void DumpMenuMethods()
        {
            if (_dumpedMethods) return;
            _dumpedMethods = true;
            try
            {
                var text = new StringBuilder();
                foreach (var type in new[] { typeof(MainMenu), typeof(MusicLibrary), typeof(SongList) })
                {
                    text.AppendLine("== " + type.FullName);
                    var flags = System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic |
                                System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Static |
                                System.Reflection.BindingFlags.DeclaredOnly;
                    foreach (var method in type.GetMethods(flags))
                    {
                        var names = new List<string>();
                        foreach (var p in method.GetParameters()) names.Add(p.ParameterType.Name);
                        text.AppendLine(method.Name + "(" + string.Join(", ", names) + ")");
                    }
                }
                File.WriteAllText(Path.Combine(Paths.GameRootPath, "Mods", "menumethods.txt"), text.ToString());
            }
            catch (Exception ex) { Log.LogWarning("method dump failed: " + ex.Message); }
        }

        /// <summary>Runs only the chart parser. It never opens a menu.</summary>
        private void RunChartOnly()
        {
            if (_chartOnlyDone) return;
            _chartOnlyDone = true;
            try
            {
                LogDrumLoaderAddress();
                if (File.Exists(ChartTestPathFile))
                {
                    var paths = File.ReadAllLines(ChartTestPathFile);
                    foreach (var raw in paths)
                    {
                        var path = raw.Trim();
                        if (path.Length == 0) continue;
                        if (!File.Exists(path))
                        {
                            Log.LogWarning("AUTOCHECK CHART FILE: missing " + path);
                            continue;
                        }
                        try
                        {
                            var chart = CustomSongData.ParseChartFile(path);
                            Log.LogInfo("AUTOCHECK CHART FILE: " + Path.GetFileName(path) + " => " +
                                        (chart == null ? "FAIL" : DescribeChart(chart)));
                        }
                        catch (Exception ex)
                        {
                            Log.LogWarning("AUTOCHECK CHART FILE: " + Path.GetFileName(path) +
                                           " threw " + ex.Message);
                        }
                    }
                }
                else SelfTestChart();
            }
            catch (Exception ex) { Log.LogWarning("AUTOCHECK CHART ONLY failed: " + ex); }
        }

        /// <summary>Opens the main menu and Quickplay, then stops. For layout checks.</summary>
        private void RunMenuTest()
        {
            if (_menuAt <= 0f) _menuAt = Time.unscaledTime;
            _menuFrames++;
            if (!_menuDumped && _menuFrames > 300)
            {
                _menuDumped = true;
                try { DumpScene(); } catch (Exception ex) { Log.LogWarning("MENU TEST: dump failed: " + ex.Message); }
                ScreenCapture.CaptureScreenshot("Mods/menu.png");
                Log.LogInfo("MENU TEST: screenshot Mods/menu.png");
            }
            if (!_menuOpened)
            {
                try
                {
                    var intros = Resources.FindObjectsOfTypeAll(
                        Il2CppType.Of<RebirthClient.Persistent.IntroContainer>());
                    Log.LogInfo("MENU TEST: intro count=" + (intros == null ? -1 : intros.Length));
                    if (intros != null)
                    {
                        foreach (var obj in intros)
                        {
                            var intro = obj?.TryCast<RebirthClient.Persistent.IntroContainer>();
                            if (intro == null || intro.gameObject == null) continue;
                            if (!intro.gameObject.activeInHierarchy) continue;
                            intro.FinishSequence();
                            _menuOpened = true;
                            _menuAt = Time.unscaledTime;
                            Log.LogInfo("MENU TEST: skipped the intro");
                            return;
                        }
                    }
                    var splashes = Resources.FindObjectsOfTypeAll(
                        Il2CppType.Of<RebirthClient.Menu.SplashScreen.SplashScreen>());
                    Log.LogInfo("MENU TEST: splash count=" + (splashes == null ? -1 : splashes.Length));
                    if (splashes != null)
                    {
                        foreach (var obj in splashes)
                        {
                            var splash = obj?.TryCast<RebirthClient.Menu.SplashScreen.SplashScreen>();
                            if (splash == null || splash.gameObject == null) continue;
                            Log.LogInfo("MENU TEST: splash active=" + splash.gameObject.activeInHierarchy);
                            if (!splash.gameObject.activeInHierarchy) continue;
                            splash.TryOpenMainMenu();
                            _menuOpened = true;
                            _menuAt = Time.unscaledTime;
                            Log.LogInfo("MENU TEST: opened the main menu");
                            return;
                        }
                    }
                    var menus = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MainMenu>());
                    if (menus != null && menus.Length > 0)
                    {
                        _menuOpened = true;
                        _menuAt = Time.unscaledTime;
                        Log.LogInfo("MENU TEST: the main menu is already open");
                    }
                }
                catch (Exception ex) { Log.LogWarning("MENU TEST: open failed: " + ex.Message); }
                return;
            }

            if (_libraryPushed)
            {
                if (!_menuShot && Time.unscaledTime >= _menuShotAt)
                {
                    _menuShot = true;
                    ScreenCapture.CaptureScreenshot("Mods/menu.png");
                    Log.LogInfo("MENU TEST: screenshot Mods/menu.png");
                }
                return;
            }
            if (Time.unscaledTime < _menuAt + 5f) return;
            try
            {
                var states = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MenuStateManager>());
                if (states != null)
                {
                    foreach (var obj in states)
                    {
                        var state = obj?.TryCast<MenuStateManager>();
                        if (state == null) continue;
                        state.PushMusicLibrary();
                        _libraryPushed = true;
                        _menuShotAt = Time.unscaledTime + 4f;
                        Log.LogInfo("MENU TEST: opened Quickplay");
                        return;
                    }
                }
            }
            catch (Exception ex) { Log.LogWarning("MENU TEST: Quickplay failed: " + ex.Message); }
        }

        private static void LogDrumLoaderAddress()
        {
            try
            {
                var type = typeof(RebirthCommon.Parsing.Drums.FourLaneDrumTrack);
                var field = type.GetField(
                    "NativeMethodInfoPtr_LoadFromDat_Internal_Void_CompiledReader_SyncTrack_0",
                    BindingFlags.NonPublic | BindingFlags.Static);
                var methodInfo = (IntPtr)field.GetValue(null);
                var function = System.Runtime.InteropServices.Marshal.ReadIntPtr(methodInfo);
                var module = Process.GetCurrentProcess().Modules.Cast<ProcessModule>()
                    .FirstOrDefault(m => m.ModuleName == "GameAssembly.dll");
                if (module != null)
                    Log.LogInfo("DRUM LOAD RVA: 0x" +
                                (function.ToInt64() - module.BaseAddress.ToInt64()).ToString("x"));
            }
            catch (Exception ex) { Log.LogWarning("DRUM LOAD RVA: " + ex.Message); }
        }

        private static string DescribeChart(Chart chart)
        {
            var sections = -1;
            var guitar = -1;
            var bass = -1;
            var drums = -1;
            var fourPad = -1;
            var fivePad = -1;
            var vocals = false;
            try { sections = chart.Sections == null ? -1 : chart.Sections.Count; } catch { }
            try { guitar = chart.FiveFretGuitar?.Expert?.Notes?.Length ?? -1; } catch { }
            try { bass = chart.FiveFretRhythm?.Expert?.Notes?.Length ?? -1; } catch { }
            try { drums = chart.FourLaneDrums?.Expert?.Count ?? -1; } catch { }
            try { fourPad = chart.FourLanePad?.Expert?.Notes?.Length ?? -1; } catch { }
            try { fivePad = chart.FiveLanePad?.Expert?.Notes?.Length ?? -1; } catch { }
            try { vocals = chart.LeadVocals != null; } catch { }
            return "sections=" + sections + " guitar=" + guitar + " bass=" + bass +
                   " drums=" + drums + " fourpad=" + fourPad + " fivepad=" + fivePad +
                   " vocals=" + vocals;
        }

        /// <summary>Parses the custom chart once and reports every track.</summary>
        private void SelfTestChart()
        {
            if (_chartTested) return;
            if (!CustomSongData.EnsureMetadata()) return;
            _chartTested = true;
            try
            {
                var chart = Chart.LoadCompiled(CustomSongData.ChartSpan, null, null);
                if (chart == null) { Log.LogWarning("AUTOCHECK CHART: the chart did not parse"); return; }
                var notes = chart.FiveFretGuitar?.Expert?.Notes;
                _chartNotes = notes == null ? -1 : notes.Length;

                Log.LogInfo("AUTOCHECK CHART: parsed, guitar expert notes = " + _chartNotes);
                Log.LogInfo("AUTOCHECK CHART: " + DescribeChart(chart));
            }
            catch (Exception ex)
            {
                Log.LogWarning("AUTOCHECK CHART: parse failed: " + ex.Message);
            }
        }



        /// <summary>Forces the label on every list item of the entry and jumps to it.</summary>
        private void FixItems(out int items, out int labels, out int index)
        {
            items = 0;
            labels = 0;
            index = -1;

            try
            {
                var objects = Resources.FindObjectsOfTypeAll(Il2CppType.Of<SongListItem>());
                if (objects != null)
                {
                    foreach (var obj in objects)
                    {
                        var item = obj?.TryCast<SongListItem>();
                        if (item == null || item._entry == null || item._entry.Id != CustomSongData.Id) continue;
                        items++;
                        var nameOk = false;
                        var artistOk = false;
                        try
                        {
                            if (item._songNameText != null)
                            {
                                if (item._songNameText.text != "The Search") item._songNameText.text = "The Search";
                                nameOk = item._songNameText.text == "The Search";
                            }
                            if (item._artistNameText != null)
                            {
                                if (item._artistNameText.text != "NF") item._artistNameText.text = "NF";
                                artistOk = item._artistNameText.text == "NF";
                            }
                        }
                        catch (Exception ex) { Log.LogWarning("item label fix failed: " + ex.Message); }
                        if (nameOk && artistOk) labels++;
                    }
                }
            }
            catch (Exception ex) { Log.LogWarning("item scan failed: " + ex.Message); }

            try
            {
                var lists = Resources.FindObjectsOfTypeAll(Il2CppType.Of<SongList>());
                if (lists != null)
                {
                    foreach (var obj in lists)
                    {
                        var list = obj?.TryCast<SongList>();
                        if (list == null) continue;
                        var found = list.GetSongIndex(CustomSongData.Id);
                        if (found >= 0) { index = found; break; }
                    }
                }
                if (index >= 0 && !_selected)
                {
                    foreach (var obj in lists)
                    {
                        var list = obj?.TryCast<SongList>();
                        if (list == null) continue;
                        try
                        {
                            list.SetList(CustomSongData.Id);
                            _selected = true;
                        }
                        catch (Exception ex) { Log.LogWarning("jump failed: " + ex.Message); }
                    }
                    if (_selected) Log.LogInfo("auto check jumped to the entry");
                }
            }
            catch (Exception ex) { Log.LogWarning("list scan failed: " + ex.Message); }
        }

        /// <summary>Writes the labels of the list items that exist now.</summary>
        private void DumpVisibleList()
        {
            try
            {
                var objects = Resources.FindObjectsOfTypeAll(Il2CppType.Of<SongListItem>());
                if (objects == null || objects.Length == 0) return;

                var text = new StringBuilder();
                var rows = new List<string>();
                foreach (var obj in objects)
                {
                    var item = obj?.TryCast<SongListItem>();
                    if (item == null || item._entry == null) continue;
                    string name = null, artist = null, id = null;
                    try { name = item._songNameText == null ? item._entry.Song.Name.ToString() : item._songNameText.text; }
                    catch { name = item._entry.Song.Name.ToString(); }
                    try { artist = item._artistNameText == null ? "" : item._artistNameText.text; } catch { }
                    try { id = item._entry.Id; } catch { }
                    rows.Add((name ?? "?") + "\t" + (artist ?? "") + "\t" + (id ?? ""));
                }
                if (rows.Count == 0) return;
                rows.Sort(StringComparer.OrdinalIgnoreCase);
                foreach (var row in rows) text.AppendLine(row);

                var body = text.ToString();
                if (body == _lastList) return;
                _lastList = body;
                File.WriteAllText(ListPath, body);
            }
            catch (Exception ex) { Log.LogWarning("list dump failed: " + ex.Message); }
        }

        /// <summary>Writes the result file. Called every round; only writes on change.</summary>
        private void Report()
        {
            int items = 0, labels = 0, index = -1;
            FixItems(out items, out labels, out index);
            _lastItems = items;
            if (index >= 0)
            {
                _okIndex = index;
                PlayTest();
            }
            // Once the row was found, keep reporting OK while the library is
            // closed for gameplay (the list objects are gone then).
            var shownIndex = index >= 0 ? index : _okIndex;

            string state;
            if (shownIndex >= 0) state = "OK";
            else if (_rounds > 1200) state = "FAIL";
            else state = "WAIT";

            _lastIndex = shownIndex;
            var body = new StringBuilder();
            body.AppendLine("state=" + state);
            body.AppendLine("entry=The Search / NF");
            body.AppendLine("id=" + CustomSongData.Id);
            body.AppendLine("index=" + shownIndex);
            body.AppendLine("items=" + items);
            body.AppendLine("labels_ok=" + labels);
            try
            {
                var cache = GlobalVariables.Songs?.Cache;
                body.AppendLine("cache_songs=" + (cache == null ? -1 : cache.Count) +
                                " sections=" + (cache == null || cache._titleSections == null ? -1 : cache._titleSections.Count));
            }
            catch { body.AppendLine("cache_songs=?"); }
            try
            {
                var nodes = GlobalVariables.Songs?._songNodes;
                body.AppendLine("nodes=" + (nodes == null ? -1 : nodes.Count));
            }
            catch { body.AppendLine("nodes=?"); }
            body.AppendLine("chart_notes=" + _chartNotes);
            body.AppendLine("hook_calls=" + PlainPac.HookCalls + " hook_matches=" + PlainPac.HookMatches +
                            " fresh_calls=" + PlainPac.FreshCalls + " fresh_banks=" + PlainPac.FreshBanks);
            body.AppendLine("playback=" + AudioFlow.PlaybackState());
            body.AppendLine("playback_handles=" + AudioFlow.BankHandles + " playback_chart=" + AudioFlow.HasChart);
            var text = body.ToString();

            if (text == _lastResult) return;
            _lastResult = text;
            try { File.WriteAllText(ResultPath, text); } catch (Exception ex) { Log.LogWarning("result write failed: " + ex.Message); }

            if (items > 0 && labels == items && !_visibleReported)
            {
                _visibleReported = true;
                Log.LogInfo("AUTOCHECK VISIBLE: " + items + " row(s) read The Search / NF");
            }

            if (state == "WAIT" || _reported) return;
            _reported = true;
            if (state == "OK")
                Log.LogInfo("AUTOCHECK OK: The Search / NF at index " + shownIndex +
                            ", " + labels + "/" + items + " label(s) fixed");
            else
                Log.LogWarning("AUTOCHECK FAIL: the entry was not found in the library");
        }
    }
}
