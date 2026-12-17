# Lists the audio types in the IL2CPP interop assembly, so the audio load
# routine and the song node fields can be read without the game running.
param(
    [string]$Assembly = "BepInEx/interop/*.dll",
    [string]$Out = "Mods/dump/audio_api.txt"
)

$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path))
Add-Type -Path (Join-Path $root "BepInEx/core/Mono.Cecil.dll")
$asm = $null
$wanted = @("LoadSongAudioRoutine", "LoadSongChartRoutine", "BankSongAudio", "SongAudio",
            "SongStem", "SongNode", "LoadingManager", "SongManager", "SongEntry", "Song",
            "SongInfo", "ChartInfo", "SongChart", "AudioInfo")

$lines = New-Object System.Collections.Generic.List[string]
$files = Get-ChildItem -Path (Join-Path $root $Assembly) | Where-Object { $_.Name -like "Rebirth*" -or $_.Name -eq "Assembly-CSharp.dll" }
foreach ($file in $files) {
$asm = [Mono.Cecil.AssemblyDefinition]::ReadAssembly($file.FullName)
foreach ($type in $asm.MainModule.Types) {
    $all = @($type)
    if ($type.NestedTypes.Count -gt 0) { $all += @($type.NestedTypes) }
    foreach ($t in $all) {
        $hit = $false
        foreach ($name in $wanted) { if ($t.Name -like "*$name*") { $hit = $true; break } }
        if (-not $hit) { continue }
        $lines.Add("TYPE " + $t.FullName)
        foreach ($f in $t.Fields) {
            $lines.Add("  field  " + $f.FieldType.FullName + " " + $f.Name)
        }
        foreach ($p in $t.Properties) {
            $lines.Add("  prop   " + $p.PropertyType.FullName + " " + $p.Name)
        }
        foreach ($m in $t.Methods) {
            $parms = ($m.Parameters | ForEach-Object { $_.ParameterType.FullName + " " + $_.Name }) -join ", "
            $lines.Add("  method " + $m.ReturnType.FullName + " " + $m.Name + "(" + $parms + ")")
        }
        $lines.Add("")
    }
}
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent (Join-Path $root $Out)) | Out-Null
Set-Content -Path (Join-Path $root $Out) -Value $lines -Encoding UTF8
Write-Output ("wrote " + $lines.Count + " lines to " + $Out)
