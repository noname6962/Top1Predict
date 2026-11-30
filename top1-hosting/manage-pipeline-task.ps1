[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)] [ValidateSet('Register', 'Status', 'Unregister')] [string] $Action,
    [string] $TaskName = 'TOP1-Model',
    [string] $PythonPath,
    [string] $PipelinePath,
    [string] $DatabasePath,
    [string] $MetadataPath,
    [string] $LogPath
)
$ErrorActionPreference = 'Stop'
if ($TaskName -match '[\\/]' -or [string]::IsNullOrWhiteSpace($TaskName)) { throw 'Nieprawidłowa nazwa zadania.' }
if ($Action -eq 'Status') {
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
    $info = $task | Get-ScheduledTaskInfo
    [pscustomobject]@{ Name = $task.TaskName; State = $task.State; LastRunTime = $info.LastRunTime; LastTaskResult = $info.LastTaskResult }
    return
}
if ($Action -eq 'Unregister') {
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
    if ($PSCmdlet.ShouldProcess($task.TaskName, 'Usunięcie zadania modelu')) { Unregister-ScheduledTask -TaskName $TaskName -TaskPath '\' -Confirm:$false }
    return
}
foreach ($item in @($PythonPath, $PipelinePath, $DatabasePath, $MetadataPath, $LogPath)) {
    if ([string]::IsNullOrWhiteSpace($item) -or -not [System.IO.Path]::IsPathRooted($item) -or $item.Contains('"')) { throw 'Wymagane są bezwzględne ścieżki bez cudzysłowów.' }
}
foreach ($file in @($PythonPath, $PipelinePath, $MetadataPath)) { if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Nie znaleziono pliku: $file" } }
foreach ($file in @($DatabasePath, $LogPath)) { if (-not (Test-Path -LiteralPath (Split-Path -Parent $file) -PathType Container)) { throw "Nie istnieje katalog: $file" } }
if (Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction SilentlyContinue) { throw "Zadanie $TaskName już istnieje." }
$runner = Join-Path $PSScriptRoot 'run-pipeline.ps1'
$shell = Join-Path $PSHOME 'powershell.exe'
if (-not (Test-Path -LiteralPath $shell -PathType Leaf)) { $shell = (Get-Process -Id $PID).Path }
$arguments = '-NoProfile -NonInteractive -File "{0}" -PythonPath "{1}" -PipelinePath "{2}" -DatabasePath "{3}" -MetadataPath "{4}" -LogPath "{5}"' -f $runner, $PythonPath, $PipelinePath, $DatabasePath, $MetadataPath, $LogPath
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskAction = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory (Split-Path -Parent $PipelinePath)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
if ($PSCmdlet.ShouldProcess($TaskName, 'Utworzenie zadania modelu')) { Register-ScheduledTask -TaskName $TaskName -TaskPath '\' -Action $taskAction -Trigger $trigger -Settings $settings -Principal $principal | Out-Null }
