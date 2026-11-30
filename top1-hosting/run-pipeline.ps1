[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $PythonPath,
    [Parameter(Mandatory)] [string] $PipelinePath,
    [Parameter(Mandatory)] [string] $DatabasePath,
    [Parameter(Mandatory)] [string] $MetadataPath,
    [Parameter(Mandatory)] [string] $LogPath
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUNBUFFERED = '1'
$previousPreference = $ErrorActionPreference
try {
    $ErrorActionPreference = 'Continue'
    & $PythonPath $PipelinePath --db $DatabasePath --metadata $MetadataPath --interval 30 2>&1 | ForEach-Object {
        "$(Get-Date -Format o) $_" | Out-File -LiteralPath $LogPath -Encoding utf8 -Append -ErrorAction Stop
    }
    $result = $LASTEXITCODE
} finally { $ErrorActionPreference = $previousPreference }
if ($null -eq $result) { $result = 1 }
exit $result
