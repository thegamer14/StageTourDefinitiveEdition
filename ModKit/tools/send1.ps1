$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Keys {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
}
"@
[Keys]::ShowWindow($p.MainWindowHandle, 9) | Out-Null
[Keys]::SetForegroundWindow($p.MainWindowHandle) | Out-Null
Start-Sleep -Milliseconds 800
[Keys]::keybd_event(0x31, 0x02, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 80
[Keys]::keybd_event(0x31, 0x02, 2, [UIntPtr]::Zero)
"sent 1"
