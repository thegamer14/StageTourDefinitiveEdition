using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using BepInEx;
using Il2CppInterop.Runtime;
using RebirthClient.Common.Cosmetics;
using RebirthClient.Gym;
using RebirthClient.Menu.BandSetupScreen;
using RebirthClient.Menu.CollectionMenu;
using RebirthClient.Menu.MainMenu;
using RebirthClient.Menu.SplashScreen;
using RebirthClient.Common.Menu;
using RebirthClient.Common.Menu.Pages;
using TMPro;
using UnityEngine;
using MainMenu = RebirthClient.Menu.MainMenu.MainMenu;
using OverviewMenu = RebirthClient.Campaign.OverviewMenu.OverviewMenu;

namespace StageTourModKit
{
    /// <summary>Temporary diagnostic host. Remove before release.</summary>
    public class InstrumentDiag : MonoBehaviour
    {
        public InstrumentDiag(IntPtr ptr) : base(ptr) { }

        private static readonly string Root = Paths.GameRootPath;
        private static readonly string CmdPath = Path.Combine(Root, "Mods", "diag_cmd.txt");
        private static string _lastCmd;
        private float _next;

        private void Update()
        {
            if (Time.unscaledTime < _next) return;
            _next = Time.unscaledTime + 0.5f;
            try
            {
                if (!File.Exists(CmdPath)) return;
                string cmd = File.ReadAllText(CmdPath).Trim();
                if (cmd.Length == 0 || cmd == _lastCmd) return;
                _lastCmd = cmd;
                if (cmd == "rva") DumpRva();
                else if (cmd == "drum") DumpDrums();
                else if (cmd == "texts") DumpTexts();
                else if (cmd == "mainsub") CallMainSub();
                else if (cmd == "menu") DumpMainMenu();
                else if (cmd == "lists") DumpLists();
                else if (cmd == "splash") SkipSplash();
                else if (cmd.StartsWith("page:")) OpenPage(cmd.Substring(5));
                else if (cmd == "kit") DumpKit();
                else if (cmd == "sorttest") DumpSortTest();
                else if (cmd.StartsWith("visual:")) ShowVisual(cmd.Substring(7));
                else if (cmd.StartsWith("preview:")) PreviewPage(cmd.Substring(8));
                else if (cmd == "shred") EnterShred();
                else if (cmd == "bandsetup") OpenBandSetupDiag();
                else if (cmd.StartsWith("click:")) ClickNamed(cmd.Substring(6));
            }
            catch (Exception ex)
            {
                try { File.AppendAllText(Path.Combine(Root, "Mods", "diag_err.txt"), ex + "\n"); } catch { }
            }
        }

        private static long ModuleBase()
        {
            foreach (System.Diagnostics.ProcessModule m in System.Diagnostics.Process.GetCurrentProcess().Modules)
                if (m.ModuleName.Equals("GameAssembly.dll", StringComparison.OrdinalIgnoreCase)) return m.BaseAddress.ToInt64();
            return 0;
        }

        private static Type FindType(string fullName)
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                try { var t = asm.GetType(fullName, false); if (t != null) return t; } catch { }
            }
            return null;
        }

        private static void DumpRva()
        {
            var sb = new StringBuilder();
            long b = ModuleBase();
            sb.AppendLine("base=0x" + b.ToString("X"));
            string[] names =
            {
                "RebirthClient.Menu.BandSetupScreen.CosmeticPanel",
                "RebirthClient.Menu.CollectionMenu.CosmeticsMenu",
                "RebirthClient.Menu.CollectionMenu.CosmeticsMenu+<>c",
                "RebirthClient.Menu.BandSetupScreen.BandMemberTab+<>c",
                "RebirthClient.Menu.CollectionMenu.CollectionMenu",
                "RebirthClient.Menu.MainMenu.MainMenu",
                "RebirthClient.Menu.BandSetupScreen.BandMemberTab",
                "RebirthClient.Gym.IKDrummerController",
            };
            foreach (var name in names)
            {
                var t = FindType(name);
                sb.AppendLine("== " + name + (t == null ? " NOT FOUND" : ""));
                if (t == null) continue;
                var fields = t.GetFields(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly);
                foreach (var f in fields)
                {
                    if (!f.Name.StartsWith("NativeMethodInfoPtr_")) continue;
                    try
                    {
                        object v = f.GetValue(null);
                        if (!(v is IntPtr)) continue;
                        IntPtr mi = (IntPtr)v;
                        if (mi == IntPtr.Zero) continue;
                        IntPtr p0 = Marshal.ReadIntPtr(mi);
                        IntPtr p1 = Marshal.ReadIntPtr(mi, IntPtr.Size);
                        sb.AppendLine(" M " + f.Name.Substring("NativeMethodInfoPtr_".Length) +
                                      " rva0=0x" + (p0.ToInt64() - b).ToString("X") +
                                      " rva1=0x" + (p1.ToInt64() - b).ToString("X"));
                    }
                    catch (Exception ex) { sb.AppendLine(" M " + f.Name + " ERR " + ex.GetType().Name + " " + ex.Message); }
                }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_rva.txt"), sb.ToString());
        }

        private static void DumpTexts()
        {
            var sb = new StringBuilder();
            var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<TextMeshProUGUI>());
            if (arr != null)
            {
                foreach (var raw in arr)
                {
                    var t = raw?.TryCast<TextMeshProUGUI>();
                    if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                    string s = "";
                    try { s = t.text ?? ""; } catch { }
                    if (string.IsNullOrWhiteSpace(s)) continue;
                    Vector3 p = Vector3.zero;
                    try { p = t.transform.position; } catch { }
                    sb.AppendLine(p.x.ToString("0") + "," + p.y.ToString("0") + " [" + InstrumentPort.PathOf(t.transform) + "] = " + s.Replace("\n", " | "));
                }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_texts.txt"), sb.ToString());
        }

        private static void CallMainSub()
        {
            var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MainMenu>());
            var sb = new StringBuilder();
            if (arr != null) foreach (var raw in arr)
            {
                var m = raw?.TryCast<MainMenu>();
                if (m == null || m.gameObject == null || !m.gameObject.activeInHierarchy) continue;
                sb.AppendLine("calling ShowMainSubMenu on " + InstrumentPort.PathOf(m.transform));
                try { m.ShowMainSubMenu(); } catch (Exception ex) { sb.AppendLine("ERR " + ex.Message); }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_mainsub.txt"), sb.ToString());
        }

        private static void DumpMainMenu()
        {
            var sb = new StringBuilder();
            var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MainMenu>());
            if (arr != null) foreach (var raw in arr)
            {
                var m = raw?.TryCast<MainMenu>();
                if (m == null || m.gameObject == null || !m.gameObject.activeInHierarchy) continue;
                sb.AppendLine("MainMenu on " + InstrumentPort.PathOf(m.transform));
                DumpTree(m.transform, 0, 4, sb, 0, 250);
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_menu.txt"), sb.ToString());
        }

        private static void DumpLists()
        {
            var sb = new StringBuilder();
            try
            {
                var cfg = RebirthClient.Common.GlobalVariables.Cosmetics?.Config;
                if (cfg != null)
                {
                    sb.AppendLine("== config _basses");
                    if (cfg._basses != null) for (int i = 0; i < cfg._basses.Count; i++)
                    {
                        var c = cfg._basses[i];
                        try { sb.AppendLine(" " + i + " " + c.Id + " | " + c.ToLocalizedName() + " | " + c.name); } catch { }
                    }
                    sb.AppendLine("== config _guitars count=" + (cfg._guitars == null ? -1 : cfg._guitars.Count));
                    sb.AppendLine("== config _drumSets count=" + (cfg._drumSets == null ? -1 : cfg._drumSets.Count));
                }
                var cmArr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CollectionMenu>());
                if (cmArr != null) foreach (var raw in cmArr)
                {
                    var cm = raw?.TryCast<CollectionMenu>();
                    if (cm == null || cm.gameObject == null || !cm.gameObject.activeInHierarchy) continue;
                    sb.AppendLine("== CollectionMenu page=" + cm._cosmeticsPage + " nav=" + cm._currentNavigation);
                    var cmm = cm._cosmeticsMenu;
                    if (cmm != null)
                    {
                        sb.AppendLine(" CosmeticsMenu path=" + InstrumentPort.PathOf(cmm.transform));
                        sb.AppendLine("  showVariants=" + cmm._showVariants);
                        var list = cmm._cosmetics;
                        sb.AppendLine("  _cosmetics null=" + (list == null));
                        if (list != null) for (int i = 0; i < 5000; i++)
                        {
                            Cosmetic c;
                            try { c = list[i]; } catch { break; }
                            try
                            {
                                if (c == null) { sb.AppendLine("   " + i + " null"); continue; }
                                string grp = "";
                                try { grp = c.VariantGroup == null ? "" : c.VariantGroup._FullId_k__BackingField; } catch { }
                                sb.AppendLine("   " + i + " " + c.Id + " | " + c.ToLocalizedName() + " | " + grp);
                            }
                            catch (Exception ex) { sb.AppendLine("   " + i + " ERR " + ex.Message); }
                        }
                        DumpTree(cmm.transform, 0, 4, sb, 0, 120);
                    }
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_lists.txt"), sb.ToString());
        }

        private static void DumpDrums()
        {
            var sb = new StringBuilder();
            var seen = new HashSet<int>();
            var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Transform>());
            if (all != null) foreach (var raw in all)
            {
                var t = raw?.TryCast<Transform>();
                if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                string path = InstrumentPort.PathOf(t);
                if (path.IndexOf("Drummer", StringComparison.OrdinalIgnoreCase) < 0) continue;
                // only roots/templates, not every child
                string n = t.name;
                if (!(n.StartsWith("DrummerPersonaTemplate", StringComparison.OrdinalIgnoreCase) ||
                      n.StartsWith("DrummerPerformerTemplate", StringComparison.OrdinalIgnoreCase) ||
                      n.IndexOf("IKDrummer", StringComparison.OrdinalIgnoreCase) >= 0)) continue;
                if (!seen.Add(t.GetInstanceID())) continue;
                sb.AppendLine("===== " + path + " pos=" + t.position + " scale=" + t.lossyScale);
                DumpTree(t, 0, 14, sb, 0, 2000);
                foreach (var ik in t.GetComponentsInChildren<IKDrummerController>(true))
                {
                    if (ik == null) continue;
                    sb.AppendLine(" -- IKDrummerController on " + InstrumentPort.PathOf(ik.transform));
                    sb.AppendLine("  rightLegTarget=" + WorldInfo(ik._rightLegTarget));
                    sb.AppendLine("  leftLegTarget=" + WorldInfo(ik._leftLegTarget));
                    sb.AppendLine("  rightArmUp=" + ik._rightArmTargetUpPosition + " rightArmDown=" + ik._rightArmTargetDownPosition);
                    sb.AppendLine("  drumAnimator=" + (ik._drumAnimator == null ? "null" : InstrumentPort.PathOf(ik._drumAnimator.transform)));
                }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_drum.txt"), sb.ToString());
        }

        private static void OpenPage(string target)
        {
            var sb = new StringBuilder();
            try
            {
                var pms = Resources.FindObjectsOfTypeAll(Il2CppType.Of<PageManager>());
                if (pms != null) foreach (var raw in pms)
                {
                    var pm = raw?.TryCast<PageManager>();
                    if (pm == null || pm.gameObject == null || !pm.gameObject.activeInHierarchy) continue;
                    sb.AppendLine("PageManager " + InstrumentPort.PathOf(pm.transform) + " current=" + (pm.CurrentPageConfig == null ? "null" : "ok"));
                    var dict = pm._pages;
                    if (dict == null) { sb.AppendLine(" pages=null"); continue; }
                    var iter = dict.GetEnumerator();
                    while (iter.MoveNext())
                    {
                        var kv = iter.Current;
                        var key = kv.Key; var page = kv.Value;
                        if (page == null) continue;
                        string nm = page.gameObject == null ? "?" : page.gameObject.name;
                        string path = page.transform == null ? "" : InstrumentPort.PathOf(page.transform);
                        sb.AppendLine(" page " + nm + " path=" + path);
                        if (nm.IndexOf(target, StringComparison.OrdinalIgnoreCase) >= 0 || path.IndexOf(target, StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            sb.AppendLine(" pushing " + nm);
                            pm.PushPage(key);
                            sb.AppendLine(" pushed");
                        }
                    }
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_page.txt"), sb.ToString());
        }

        private static void SkipSplash()
        {
            var sb = new StringBuilder();
            var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<SplashScreen>());
            if (arr != null) foreach (var raw in arr)
            {
                var s = raw?.TryCast<SplashScreen>();
                if (s == null || s.gameObject == null || !s.gameObject.activeInHierarchy) continue;
                sb.AppendLine("splash " + InstrumentPort.PathOf(s.transform));
                try { s.TryOpenMainMenu(); sb.AppendLine("called TryOpenMainMenu"); } catch (Exception ex) { sb.AppendLine("ERR " + ex.Message); }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_splash.txt"), sb.ToString());
        }

        private static void ShowVisual(string id)
        {
            var sb = new StringBuilder();
            try
            {
                var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CollectionMenu>());
                if (arr != null) foreach (var raw in arr)
                {
                    var cm = raw?.TryCast<CollectionMenu>();
                    if (cm == null || cm.gameObject == null || !cm.gameObject.activeInHierarchy) continue;
                    sb.AppendLine("ShowCosmeticsVisual " + id + " on " + InstrumentPort.PathOf(cm.transform));
                    cm.ShowCosmeticsVisual(id);
                    sb.AppendLine("called");
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_visual.txt"), sb.ToString());
        }

        private static void PreviewPage(string pageStr)
        {
            var sb = new StringBuilder();
            try
            {
                int page = int.Parse(pageStr);
                var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CollectionMenu>());
                if (arr != null) foreach (var raw in arr)
                {
                    var cm = raw?.TryCast<CollectionMenu>();
                    if (cm == null || cm.gameObject == null || !cm.gameObject.activeInHierarchy) continue;
                    sb.AppendLine("PreviewCosmeticPage " + page + " on " + InstrumentPort.PathOf(cm.transform));
                    cm.PreviewCosmeticPage(page);
                    sb.AppendLine("called");
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_preview.txt"), sb.ToString());
        }

        private static void EnterShred()
        {
            var sb = new StringBuilder();
            try
            {
                var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<MainMenu>());
                if (arr != null) foreach (var raw in arr)
                {
                    var mm = raw?.TryCast<MainMenu>();
                    if (mm == null || mm.gameObject == null || !mm.gameObject.activeInHierarchy) continue;
                    sb.AppendLine("EnterShredCampaign on " + InstrumentPort.PathOf(mm.transform));
                    mm.EnterShredCampaign();
                    sb.AppendLine("called");
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_shred.txt"), sb.ToString());
        }

        private static void OpenBandSetupDiag()
        {
            var sb = new StringBuilder();
            try
            {
                var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<OverviewMenu>());
                if (arr != null) foreach (var raw in arr)
                {
                    var om = raw?.TryCast<OverviewMenu>();
                    if (om == null || om.gameObject == null || !om.gameObject.activeInHierarchy) continue;
                    sb.AppendLine("OverviewMenu " + InstrumentPort.PathOf(om.transform));
                    try { om.ShowBandSetupTab(); sb.AppendLine("ShowBandSetupTab ok"); } catch (Exception ex) { sb.AppendLine("ShowBandSetupTab ERR " + ex.Message); }
                    try { om.OpenBandSetup(); sb.AppendLine("OpenBandSetup ok"); } catch (Exception ex) { sb.AppendLine("OpenBandSetup ERR " + ex.Message); }
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_bandsetup.txt"), sb.ToString());
        }

        private static void ClickNamed(string target)
        {
            var sb = new StringBuilder();
            var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Transform>());
            if (all != null) foreach (var raw in all)
            {
                var t = raw?.TryCast<Transform>();
                if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                if (!string.Equals(t.name, target, StringComparison.OrdinalIgnoreCase)) continue;
                string path = InstrumentPort.PathOf(t);
                if (path.IndexOf("Menu", StringComparison.OrdinalIgnoreCase) < 0) continue;
                sb.AppendLine("== click " + path);
                try
                {
                    var btn = t.gameObject.GetComponent<UnityEngine.UI.Button>();
                    if (btn != null)
                    {
                        sb.AppendLine(" Button interactable=" + btn.interactable + " onClick=" + (btn.onClick == null ? "null" : btn.onClick.GetPersistentEventCount().ToString()));
                        btn.onClick.Invoke();
                        sb.AppendLine(" invoked Button.onClick");
                        continue;
                    }
                }
                catch (Exception ex) { sb.AppendLine(" Button ERR " + ex.Message); }
                try
                {
                    var bn = t.gameObject.GetComponent<ButtonNavigatable>();
                    if (bn != null)
                    {
                        sb.AppendLine(" ButtonNavigatable onSubmit=" + (bn._onSubmit == null ? "null" : bn._onSubmit.GetPersistentEventCount().ToString()));
                        if (bn._onSubmit != null) bn._onSubmit.Invoke();
                        sb.AppendLine(" invoked ButtonNavigatable._onSubmit");
                        continue;
                    }
                }
                catch (Exception ex) { sb.AppendLine(" ButtonNavigatable ERR " + ex.Message); }
                try
                {
                    var an = t.gameObject.GetComponent<AsyncButtonNavigatable>();
                    if (an != null)
                    {
                        sb.AppendLine(" AsyncButtonNavigatable onSubmitAsync=" + (an._onSubmitAsync == null ? "null" : an._onSubmitAsync.GetPersistentEventCount().ToString()));
                        if (an._onSubmitAsync != null) an._onSubmitAsync.Invoke(new AsyncButtonNavigatable.Context());
                        sb.AppendLine(" invoked AsyncButtonNavigatable._onSubmitAsync");
                        continue;
                    }
                }
                catch (Exception ex) { sb.AppendLine(" AsyncButtonNavigatable ERR " + ex.Message); }
                try
                {
                    var comps = t.gameObject.GetComponents<Component>();
                    if (comps != null) foreach (var c in comps) sb.AppendLine(" comp " + (c == null ? "null" : c.GetType().FullName));
                }
                catch (Exception ex) { sb.AppendLine(" comps ERR " + ex.Message); }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_click.txt"), sb.ToString());
        }

        private static void DumpSortTest()
        {
            var sb = new StringBuilder();
            try
            {
                var arr = Resources.FindObjectsOfTypeAll(Il2CppType.Of<CollectionMenu>());
                if (arr != null) foreach (var raw in arr)
                {
                    var cm = raw?.TryCast<CollectionMenu>();
                    if (cm == null || cm.gameObject == null) continue;
                    sb.AppendLine("CollectionMenu path=" + InstrumentPort.PathOf(cm.transform) + " active=" + cm.gameObject.activeInHierarchy + " cmm=" + (cm._cosmeticsMenu == null ? "null" : "ok"));
                    var cmm = cm._cosmeticsMenu;
                    if (cmm == null) continue;
                    foreach (var page in new[] { CosmeticPageType.Guitars, CosmeticPageType.Basses, CosmeticPageType.Drums })
                    {
                        try
                        {
                            cm.PreviewCosmeticPage((int)page);
                        }
                        catch (Exception ex) { sb.AppendLine(" Preview " + page + " ERR " + ex.Message); }
                        var list = cmm._cosmetics;
                        sb.AppendLine(" -- page " + page + " list=" + (list == null ? -1 : 0) + " showVariants=" + cmm._showVariants);
                        if (list == null) continue;
                        string prev = ""; int breaks = 0; int count = 0;
                        for (int i = 0; i < 5000; i++)
                        {
                            Cosmetic c;
                            try { c = list[i]; } catch { break; }
                            if (c == null) continue;
                            count++;
                            string loc = "";
                            try { loc = c.ToLocalizedName() ?? ""; } catch { }
                            if (i < 4 || i >= count - 0) { if (i < 3) sb.AppendLine("   " + i + " " + loc); }
                        }
                        // second pass for order check to keep it simple
                        string last = ""; bool first = true; string firstBad = "";
                        for (int i = 0; i < 5000; i++)
                        {
                            Cosmetic c;
                            try { c = list[i]; } catch { break; }
                            if (c == null) continue;
                            string loc = "";
                            try { loc = c.ToLocalizedName() ?? ""; } catch { }
                            if (!first && string.Compare(last, loc, StringComparison.OrdinalIgnoreCase) > 0) { breaks++; if (firstBad.Length == 0) firstBad = last + " > " + loc; }
                            first = false; last = loc;
                        }
                        sb.AppendLine("   count=" + count + " orderBreaks=" + breaks + (firstBad.Length > 0 ? " first=" + firstBad : ""));
                    }
                }
            }
            catch (Exception ex) { sb.AppendLine("ERR " + ex); }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_sorttest.txt"), sb.ToString());
        }

        private static void DumpKit()
        {
            var sb = new StringBuilder();
            var all = Resources.FindObjectsOfTypeAll(Il2CppType.Of<Transform>());
            if (all != null) foreach (var raw in all)
            {
                var t = raw?.TryCast<Transform>();
                if (t == null || t.gameObject == null || !t.gameObject.activeInHierarchy) continue;
                string n = t.name;
                if (!(n.StartsWith("DrummerPerformerTemplate", StringComparison.OrdinalIgnoreCase) ||
                      n.StartsWith("DrummerPersonaTemplate", StringComparison.OrdinalIgnoreCase))) continue;
                string path = InstrumentPort.PathOf(t);
                if (path.IndexOf("Drummer", StringComparison.OrdinalIgnoreCase) < 0) continue;
                sb.AppendLine("===== " + path + " world=" + t.position);
                var kit = InstrumentPort.FindDrumKitGroup(t);
                sb.AppendLine(" kitGroup=" + (kit == null ? "null" : InstrumentPort.PathOf(kit)) + (kit == null ? "" : " world=" + kit.position + " lossyScale=" + kit.lossyScale + " localRot=" + kit.localEulerAngles + " worldRot=" + kit.eulerAngles));
                if (kit != null)
                {
                    var allMr = kit.GetComponentsInChildren<MeshRenderer>(true);
                    var vanilla = new List<Renderer>();
                    var custom = new List<Renderer>();
                    if (allMr != null) foreach (var mr in allMr)
                    {
                        if (mr == null || mr.gameObject == null || !mr.gameObject.activeInHierarchy) continue;
                        if (InstrumentPort.PathOf(mr.transform).IndexOf("Ours", StringComparison.Ordinal) >= 0) custom.Add(mr);
                        else vanilla.Add(mr);
                    }
                    AppendLocalBounds(sb, " vanilla", vanilla, kit);
                    AppendLocalBounds(sb, " custom", custom, kit);
                    if (custom.Count > 0) sb.AppendLine(" holder=" + InstrumentPort.PathOf(custom[0].transform.parent) + " lpos=" + custom[0].transform.parent.localPosition + " lrot=" + custom[0].transform.parent.localEulerAngles + " lscale=" + custom[0].transform.parent.localScale);
                    foreach (var mr in allMr)
                    {
                        if (mr == null || mr.gameObject == null) continue;
                        string rn = mr.name;
                        if (!(rn.StartsWith("bass_drum_LOD0") || rn.StartsWith("snare_drum_LOD0") || rn.StartsWith("hi_hat_cymbal_LOD0") || rn.StartsWith("ride_cymbal_LOD0") || rn.StartsWith("crash_cymbal_LOD0") || rn.StartsWith("tom_1_LOD0") || rn.StartsWith("tom_2_LOD0") || rn.StartsWith("floor_tom_LOD0"))) continue;
                        AppendExactBounds(sb, "  part " + rn + " enabled=" + mr.enabled, new List<Renderer> { mr }, kit);
                    }
                }
                foreach (var tr in t.GetComponentsInChildren<Transform>(true))
                {
                    if (tr == null) continue;
                    string tn = tr.name;
                    if (!(tn == "DrumIK_base_target" || tn == "Drum_HandIK_R_target" || tn == "Drum_HandIK_L_target" || tn == "PropIK_R_target" || tn == "PropIK_L_target" || tn.StartsWith("Drumstick_1_b"))) continue;
                    var p = kit == null ? tr.position : kit.InverseTransformPoint(tr.position);
                    sb.AppendLine(" target " + tn + " local=" + p + " world=" + tr.position);
                }
            }
            File.WriteAllText(Path.Combine(Root, "Mods", "diag_kit.txt"), sb.ToString());
        }

        private static void AppendLocalBounds(StringBuilder sb, string label, List<Renderer> list, Transform space)
        {
            if (list.Count == 0) { sb.AppendLine(label + " count=0"); return; }
            Vector3 min = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue);
            Vector3 max = new Vector3(float.MinValue, float.MinValue, float.MinValue);
            int active = 0;
            foreach (var r in list)
            {
                var mf = r.GetComponent<MeshFilter>();
                if (mf != null && mf.sharedMesh != null)
                {
                    var lb = mf.sharedMesh.bounds;
                    for (int i = 0; i < 8; i++)
                    {
                        var c = new Vector3((i & 1) == 0 ? lb.min.x : lb.max.x, (i & 2) == 0 ? lb.min.y : lb.max.y, (i & 4) == 0 ? lb.min.z : lb.max.z);
                        var p = space.InverseTransformPoint(r.transform.TransformPoint(c));
                        min = Vector3.Min(min, p); max = Vector3.Max(max, p);
                    }
                }
                else
                {
                    var b = r.bounds;
                    for (int i = 0; i < 8; i++)
                    {
                        var c = new Vector3((i & 1) == 0 ? b.min.x : b.max.x, (i & 2) == 0 ? b.min.y : b.max.y, (i & 4) == 0 ? b.min.z : b.max.z);
                        var p = space.InverseTransformPoint(c);
                        min = Vector3.Min(min, p); max = Vector3.Max(max, p);
                    }
                }
                if (r.enabled) active++;
            }
            sb.AppendLine(label + " count=" + list.Count + " enabled=" + active + " localMin=" + min + " localMax=" + max + " size=" + (max - min) + " center=" + ((min + max) * 0.5f));
        }

        private static void AppendExactBounds(StringBuilder sb, string label, List<Renderer> list, Transform space)
        {
            Vector3 min = new Vector3(float.MaxValue, float.MaxValue, float.MaxValue);
            Vector3 max = new Vector3(float.MinValue, float.MinValue, float.MinValue);
            foreach (var r in list)
            {
                if (r == null) continue;
                var mf = r.GetComponent<MeshFilter>();
                if (mf == null || mf.sharedMesh == null) continue;
                var lb = mf.sharedMesh.bounds;
                for (int i = 0; i < 8; i++)
                {
                    var c = new Vector3((i & 1) == 0 ? lb.min.x : lb.max.x, (i & 2) == 0 ? lb.min.y : lb.max.y, (i & 4) == 0 ? lb.min.z : lb.max.z);
                    var p = space.InverseTransformPoint(r.transform.TransformPoint(c));
                    min = Vector3.Min(min, p); max = Vector3.Max(max, p);
                }
            }
            sb.AppendLine(label + " localMin=" + min + " localMax=" + max + " size=" + (max - min));
        }

        private static string WorldInfo(Transform t)
        {
            if (t == null) return "null";
            return InstrumentPort.PathOf(t) + " world=" + t.position + " local=" + t.localPosition;
        }

        private static void DumpTree(Transform t, int depth, int maxDepth, StringBuilder sb, int count, int maxCount)
        {
            if (t == null || depth > maxDepth || count >= maxCount) return;
            string pad = new string(' ', depth * 2);
            string extra = "";
            try
            {
                var mf = t.gameObject.GetComponent<MeshFilter>();
                if (mf != null && mf.sharedMesh != null)
                {
                    var m = mf.sharedMesh;
                    extra += " mesh=" + m.name + " v=" + m.vertexCount + " b=" + m.bounds.size + " c=" + m.bounds.center;
                }
                var mr = t.gameObject.GetComponent<MeshRenderer>();
                if (mr != null) extra += " enabled=" + mr.enabled + " wb=" + mr.bounds.size;
                var smr = t.gameObject.GetComponent<SkinnedMeshRenderer>();
                if (smr != null) extra += " skinned=" + smr.enabled + " bones=" + (smr.bones == null ? 0 : smr.bones.Length);
                var comps = t.gameObject.GetComponents<Component>();
                string cn = "";
                if (comps != null) foreach (var c in comps)
                {
                    if (c == null) continue;
                    string nm = c.GetType().Name;
                    if (nm == "Transform" || nm == "MeshFilter" || nm == "MeshRenderer" || nm == "SkinnedMeshRenderer") continue;
                    cn += (cn.Length > 0 ? "," : "") + nm;
                }
                if (cn.Length > 0) extra += " comps=" + cn;
            }
            catch (Exception ex) { extra += " err=" + ex.Message; }
            sb.AppendLine(pad + t.name + " lpos=" + t.localPosition + " lrot=" + t.localEulerAngles + " lscale=" + t.localScale +
                          " wpos=" + t.position + " wscale=" + t.lossyScale + extra);
            for (int i = 0; i < t.childCount && depth < maxDepth; i++)
            {
                DumpTree(t.GetChild(i), depth + 1, maxDepth, sb, ++count, maxCount);
                if (count >= maxCount) break;
            }
        }
    }
}
