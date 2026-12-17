param([int]$vk = 0x0D)
$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Key2 {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
}
"@
[Key2]::ShowWindow($p.MainWindowHandle, 9) | Out-Null
[Key2]::SetForegroundWindow($p.MainWindowHandle) | Out-Null
Start-Sleep -Milliseconds 800
[Key2]::keybd_event([byte]$vk, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 80
[Key2]::keybd_event([byte]$vk, 0, 2, [UIntPtr]::Zero)
"sent $vk"
