Add-Type @"
using System;
using System.Runtime.InteropServices;
public class PostKey {
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
}
"@
$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
$h = $p.MainWindowHandle
[PostKey]::PostMessage($h, 0x0100, [IntPtr]0x31, [IntPtr]0x00000001) | Out-Null
Start-Sleep -Milliseconds 100
[PostKey]::PostMessage($h, 0x0101, [IntPtr]0x31, [IntPtr]0xC0000001) | Out-Null
"posted"
