param([int]$vk = 0x31)
$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
$w = New-Object -ComObject WScript.Shell
$ok = $w.AppActivate($p.Id)
"activated=$ok title=$($p.MainWindowTitle)"
Start-Sleep -Milliseconds 800
$w.SendKeys('1')
Start-Sleep -Milliseconds 500
"sent"
