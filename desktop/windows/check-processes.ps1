# Run under the Windows account that installed WatchRoom. Opens and closes a fresh, idle client.
$ErrorActionPreference = 'Stop'
$exe = Join-Path $env:LOCALAPPDATA 'Programs\WatchRoom\WatchRoom.exe'
if (Get-Process WatchRoom -ErrorAction SilentlyContinue) { throw 'Close WatchRoom before the idle resource check.' }
$lockFile = Join-Path $env:LOCALAPPDATA 'WatchRoom\installation.lock'
function Test-SetupCanOpen {
    try {
        $handle = [IO.File]::Open($lockFile, 'Open', 'ReadWrite', 'None')
        $handle.Dispose()
        return $true
    } catch [IO.IOException] {
        if (($_.Exception.HResult -band 0xffff) -ne 32) { throw }
        return $false
    }
}
$app = Start-Process -FilePath $exe -PassThru
function Get-ClientTree {
    $snapshot = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe' OR Name='WatchRoom.exe'")
    $ids = @($app.Id)
    do {
        $next = @($snapshot | Where-Object { $_.ParentProcessId -in $ids -and $_.ProcessId -notin $ids })
        $ids += @($next | ForEach-Object { $_.ProcessId })
    } while ($next.Count)
    @($snapshot | Where-Object { $_.ProcessId -in $ids })
}
try {
    $until = (Get-Date).AddSeconds(40)
    do {
        Start-Sleep -Milliseconds 500
        $tree = @(Get-ClientTree)
        $renderer = @($tree | Where-Object { $_.CommandLine -match '--type=renderer' })
    } until ($renderer.Count -or $app.HasExited -or (Get-Date) -ge $until)
    if (!$renderer.Count) { throw 'No renderer appeared during startup.' }
    if (Test-SetupCanOpen) { throw 'Setup could overwrite files during playback.' }
    $again = Start-Process -FilePath $exe -PassThru
    if (!$again.WaitForExit(10000) -or $app.HasExited) { throw 'Second launch did not reuse the first client.' }
    $tree = @(Get-ClientTree)
    $private = ($tree | Measure-Object -Property PrivatePageCount -Sum).Sum
    Write-Output ("Idle sample: {0} processes, {1:N1} MiB private memory" -f $tree.Count, ($private / 1MB))
} finally {
    $app.Refresh()
    if (!$app.HasExited) { [void]$app.CloseMainWindow() }
}
if (!$app.WaitForExit(15000)) { throw 'Window closed but host did not exit.' }
$until = (Get-Date).AddSeconds(15)
do {
    $remaining = @($tree | Where-Object {
        $current = Get-CimInstance Win32_Process -Filter "ProcessId=$($_.ProcessId)"
        $current -and $current.CreationDate -eq $_.CreationDate
    })
    if ($remaining.Count) { Start-Sleep -Milliseconds 500 }
} while ($remaining.Count -and (Get-Date) -lt $until)
if ($remaining.Count) { throw ("Surviving client PIDs: " + ($remaining.ProcessId -join ', ')) }
if (!(Test-SetupCanOpen)) { throw 'Setup lock did not release after exit.' }
Write-Output 'Single instance, installation lease, and exit of sampled processes verified.'
