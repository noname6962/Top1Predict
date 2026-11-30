[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $PythonPath,
    [Parameter(Mandatory)] [string] $DatabasePath,
    [Parameter(Mandatory)] [string] $BackupDirectory,
    [Parameter(Mandatory)] [string] $LogPath
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw "Nie znaleziono programu Python: $PythonPath" }
if (-not (Test-Path -LiteralPath $DatabasePath -PathType Leaf)) { throw "Nie znaleziono bazy: $DatabasePath" }
if (-not (Test-Path -LiteralPath $BackupDirectory -PathType Container)) { throw "Nie znaleziono katalogu kopii: $BackupDirectory" }
if (-not (Test-Path -LiteralPath (Split-Path -Parent $LogPath) -PathType Container)) { throw 'Nie znaleziono katalogu logu.' }

$backupScript = Join-Path $PSScriptRoot 'backup_sqlite.py'
if (-not (Test-Path -LiteralPath $backupScript -PathType Leaf)) { throw 'Nie znaleziono backup_sqlite.py.' }
$suffix = [guid]::NewGuid().ToString('N')
$backupName = 'top1-{0}-{1}.sqlite' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $suffix
$target = Join-Path $BackupDirectory $backupName

$previousPreference = $ErrorActionPreference
try {
    # Python may write diagnostics to stderr even when processing continues.
    $ErrorActionPreference = 'Continue'
    & $PythonPath $backupScript --source $DatabasePath --output $target 2>&1 | ForEach-Object {
        "$(Get-Date -Format o) $_" | Out-File -LiteralPath $LogPath -Encoding utf8 -Append -ErrorAction Stop
    }
    $result = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $previousPreference
}
if ($null -eq $result) { $result = 1 }
exit $result
