$since = (Get-Date).AddMinutes(-30)
Get-WinEvent -FilterHashtable @{LogName='Application'; ProviderName='Application Error'; StartTime=$since} -ErrorAction SilentlyContinue |
  Where-Object { $_.Message -like '*StageTour*' } |
  Select-Object -First 4 |
  ForEach-Object { "TIME: " + $_.TimeCreated; $_.Message; "----" }
