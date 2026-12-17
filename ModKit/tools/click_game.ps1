Add-Type @"
using System;
using System.Runtime.InteropServices;
public class ClickGame {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, UIntPtr e);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
}
"@
$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
$r = New-Object ClickGame+RECT
[ClickGame]::GetWindowRect($p.MainWindowHandle, [ref]$r) | Out-Null
$old = New-Object ClickGame+POINT
[ClickGame]::GetCursorPos([ref]$old) | Out-Null
[ClickGame]::SetForegroundWindow($p.MainWindowHandle) | Out-Null
Start-Sleep -Milliseconds 500
$x = [int](($r.L + $r.R) / 2); $y = [int](($r.T + $r.B) / 2)
[ClickGame]::SetCursorPos($x, $y) | Out-Null
Start-Sleep -Milliseconds 200
[ClickGame]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero)
[ClickGame]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 300
[ClickGame]::SetCursorPos($old.X, $old.Y) | Out-Null
"clicked $x,$y"
