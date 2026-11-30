[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Register', 'Status', 'Unregister')]
    [string] $Action,
    [string] $TaskName = 'TOP1-Kolektor',
    [string] $PythonPath,
    [string] $CollectorDirectory,
    [string] $DatabasePath,
    [string] $LogPath,
    [string] $CredentialPath
)

$ErrorActionPreference = 'Stop'
if ($TaskName -match '[\\/]' -or [string]::IsNullOrWhiteSpace($TaskName)) {
    throw 'TaskName musi być nazwą zadania bez ścieżki.'
}

if ($Action -eq 'Status') {
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
    $info = $task | Get-ScheduledTaskInfo
    [pscustomobject]@{
        Name = $task.TaskName
        State = $task.State
        LastRunTime = $info.LastRunTime
        LastTaskResult = $info.LastTaskResult
        NextRunTime = $info.NextRunTime
    }
    return
}

if ($Action -eq 'Unregister') {
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
    if ($PSCmdlet.ShouldProcess($task.TaskName, 'Usunięcie zadania Harmonogramu')) {
        Unregister-ScheduledTask -TaskName $TaskName -TaskPath '\' -Confirm:$false
    }
    return
}

foreach ($item in @($PythonPath, $CollectorDirectory, $DatabasePath, $LogPath)) {
    if ([string]::IsNullOrWhiteSpace($item) -or -not [System.IO.Path]::IsPathRooted($item)) {
        throw 'PythonPath, CollectorDirectory, DatabasePath i LogPath muszą być ścieżkami bezwzględnymi.'
    }
    if ($item.Contains('"')) { throw 'Ścieżki nie mogą zawierać cudzysłowu.' }
}
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw 'Nie znaleziono programu Python.' }
if (-not (Test-Path -LiteralPath (Join-Path $CollectorDirectory 'top1_collector\__main__.py') -PathType Leaf)) {
    throw 'Nie znaleziono pakietu kolektora.'
}
if (-not (Test-Path -LiteralPath (Split-Path -Parent $DatabasePath) -PathType Container)) {
    throw 'Katalog bazy nie istnieje.'
}
if (-not (Test-Path -LiteralPath (Split-Path -Parent $LogPath) -PathType Container)) {
    throw 'Katalog logu nie istnieje.'
}
if (Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction SilentlyContinue) {
    throw "Zadanie $TaskName już istnieje. Wybierz inną nazwę lub najpierw usuń właściwe zadanie."
}

$runner = Join-Path $PSScriptRoot 'run-collector.ps1'
$shell = Join-Path $PSHOME 'powershell.exe'
if (-not (Test-Path -LiteralPath $shell -PathType Leaf)) {
    $shell = (Get-Process -Id $PID).Path
}
$arguments = '-NoProfile -NonInteractive -File "{0}" -PythonPath "{1}" -CollectorDirectory "{2}" -DatabasePath "{3}" -LogPath "{4}"' -f $runner, $PythonPath, $CollectorDirectory, $DatabasePath, $LogPath
if ($CredentialPath) {
    if (-not [System.IO.Path]::IsPathRooted($CredentialPath) -or $CredentialPath.Contains('"') -or -not (Test-Path -LiteralPath $CredentialPath -PathType Leaf)) { throw 'CredentialPath musi wskazywać istniejący plik poświadczeń.' }
    $arguments += ' -CredentialPath "{0}"' -f $CredentialPath
}
$taskAction = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $CollectorDirectory
$taskTrigger = New-ScheduledTaskTrigger -AtLogOn -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
$taskSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
if ($PSCmdlet.ShouldProcess($TaskName, 'Utworzenie zadania uruchamiającego kolektor po zalogowaniu')) {
    Register-ScheduledTask -TaskName $TaskName -TaskPath '\' -Action $taskAction -Trigger $taskTrigger -Settings $taskSettings -Principal $principal | Out-Null
    Write-Output "Utworzono zadanie $TaskName dla $identity."
}
