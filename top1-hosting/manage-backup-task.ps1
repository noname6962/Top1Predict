[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)] [ValidateSet('Register', 'Status', 'Unregister')] [string] $Action,
    [string] $TaskName = 'TOP1-Kopia',
    [string] $PythonPath,
    [string] $DatabasePath,
    [string] $BackupDirectory,
    [string] $LogPath,
    [string] $At = '03:00'
)

$ErrorActionPreference = 'Stop'
if ($TaskName -match '[\\/]' -or [string]::IsNullOrWhiteSpace($TaskName)) {
    throw 'TaskName musi być nazwą zadania bez ścieżki.'
}
if ($Action -eq 'Status') {
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
    $info = $task | Get-ScheduledTaskInfo
    [pscustomobject]@{ Name = $task.TaskName; State = $task.State; LastRunTime = $info.LastRunTime;
        LastTaskResult = $info.LastTaskResult; NextRunTime = $info.NextRunTime }
    return
}
if ($Action -eq 'Unregister') {
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
    if ($PSCmdlet.ShouldProcess($task.TaskName, 'Usunięcie zadania tworzenia kopii')) {
        Unregister-ScheduledTask -TaskName $TaskName -TaskPath '\' -Confirm:$false
    }
    return
}
foreach ($item in @($PythonPath, $DatabasePath, $BackupDirectory, $LogPath)) {
    if ([string]::IsNullOrWhiteSpace($item) -or -not [System.IO.Path]::IsPathRooted($item)) {
        throw 'PythonPath, DatabasePath, BackupDirectory i LogPath muszą być ścieżkami bezwzględnymi.'
    }
    if ($item.Contains('"')) { throw 'Ścieżki nie mogą zawierać cudzysłowu.' }
}
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw 'Nie znaleziono programu Python.' }
if (-not (Test-Path -LiteralPath (Split-Path -Parent $DatabasePath) -PathType Container)) { throw 'Katalog bazy nie istnieje.' }
if (-not (Test-Path -LiteralPath $BackupDirectory -PathType Container)) { throw 'Katalog kopii nie istnieje.' }
if (-not (Test-Path -LiteralPath (Split-Path -Parent $LogPath) -PathType Container)) { throw 'Katalog logu nie istnieje.' }
$clock = [datetime]::MinValue
if (-not [datetime]::TryParseExact($At, 'HH:mm', [System.Globalization.CultureInfo]::InvariantCulture,
        [System.Globalization.DateTimeStyles]::None, [ref]$clock)) {
    throw 'At musi mieć format HH:mm, np. 03:00.'
}
if (Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction SilentlyContinue) {
    throw "Zadanie $TaskName już istnieje. Wybierz inną nazwę lub najpierw usuń właściwe zadanie."
}
$runner = Join-Path $PSScriptRoot 'run-backup.ps1'
$shell = Join-Path $PSHOME 'powershell.exe'
if (-not (Test-Path -LiteralPath $shell -PathType Leaf)) { $shell = (Get-Process -Id $PID).Path }
$arguments = '-NoProfile -NonInteractive -File "{0}" -PythonPath "{1}" -DatabasePath "{2}" -BackupDirectory "{3}" -LogPath "{4}"' -f $runner, $PythonPath, $DatabasePath, $BackupDirectory, $LogPath
$taskAction = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $PSScriptRoot
$taskTrigger = New-ScheduledTaskTrigger -Daily -At $clock
$taskSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Hours 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
if ($PSCmdlet.ShouldProcess($TaskName, "Utworzenie codziennego zadania kopii o $At")) {
    Register-ScheduledTask -TaskName $TaskName -TaskPath '\' -Action $taskAction -Trigger $taskTrigger -Settings $taskSettings -Principal $principal | Out-Null
    Write-Output "Utworzono zadanie $TaskName dla $identity."
}
