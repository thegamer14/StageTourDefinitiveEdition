$p = Get-Process StageTour -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p -eq $null) { "no game"; exit 1 }
$w = New-Object -ComObject WScript.Shell
$w.AppActivate($p.Id) | Out-Null
Start-Sleep -Milliseconds 700
$w.SendKeys('1')
Start-Sleep -Seconds 6
$w.SendKeys('1')
Start-Sleep -Seconds 6
$w.SendKeys('1')
"pressed"
