Add-Type @"
using System;
using System.Runtime.InteropServices;
public class AltTab {
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
}
"@
[AltTab]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 100
[AltTab]::keybd_event(0x09, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 100
[AltTab]::keybd_event(0x09, 0, 2, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 100
[AltTab]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
"alt-tabbed"
