[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $PythonPath,
    [Parameter(Mandatory)] [string] $CollectorDirectory,
    [Parameter(Mandatory)] [string] $DatabasePath,
    [Parameter(Mandatory)] [string] $LogPath,
    [string] $CredentialPath
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "Nie znaleziono programu Python: $PythonPath"
}
if (-not (Test-Path -LiteralPath (Join-Path $CollectorDirectory 'top1_collector\__main__.py') -PathType Leaf)) {
    throw "Nie znaleziono pakietu kolektora w: $CollectorDirectory"
}
$logDirectory = Split-Path -Parent $LogPath
if (-not (Test-Path -LiteralPath $logDirectory -PathType Container)) {
    throw "Nie istnieje katalog logu: $logDirectory"
}

Push-Location -LiteralPath $CollectorDirectory
try {
    $env:PYTHONUNBUFFERED = '1'
    if ($CredentialPath) {
        $credential = Import-Clixml -LiteralPath $CredentialPath
        if ($credential -isnot [System.Management.Automation.PSCredential]) { throw 'Nieprawidłowy plik poświadczeń.' }
        $env:TOP1_AUTH_EMAIL = $credential.UserName
        $env:TOP1_AUTH_PASSWORD = $credential.GetNetworkCredential().Password
    }
    # Windows PowerShell 5.1 wraps native stderr as NativeCommandError.
    # Python logging normally writes to stderr, even when no error occurred.
    # Restore the caller's preference after the native pipeline finishes.
    $previousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $PythonPath -m top1_collector --db $DatabasePath run 2>&1 | ForEach-Object {
            "$(Get-Date -Format o) $_" | Out-File -LiteralPath $LogPath -Encoding utf8 -Append -ErrorAction Stop
        }
        $result = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($null -eq $result) { $result = 1 }
    exit $result
} finally {
    Remove-Item Env:TOP1_AUTH_PASSWORD -ErrorAction SilentlyContinue
    Pop-Location
}
