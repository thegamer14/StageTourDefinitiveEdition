Add-Type @"
using System;
using System.Runtime.InteropServices;
public class FocusGame {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
  [DllImport("user32.dll")] public static extern void SwitchToThisWindow(IntPtr h, bool alt);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint a, uint b, bool attach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
}
"@
$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
$h = $p.MainWindowHandle
$fg = [FocusGame]::GetForegroundWindow()
$fgpid = 0
$fgthread = [FocusGame]::GetWindowThreadProcessId($fg, [ref]$fgpid)
$mythread = [FocusGame]::GetCurrentThreadId()
[FocusGame]::AttachThreadInput($mythread, $fgthread, $true) | Out-Null
[FocusGame]::ShowWindow($h, 9) | Out-Null
[FocusGame]::SwitchToThisWindow($h, $true)
[FocusGame]::SetForegroundWindow($h) | Out-Null
Start-Sleep -Milliseconds 500
[FocusGame]::AttachThreadInput($mythread, $fgthread, $false) | Out-Null
"focused=$([FocusGame]::GetForegroundWindow() -eq $h)"
