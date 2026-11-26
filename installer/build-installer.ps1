param(
    [string]$Configuration = "Release",
    [switch]$SkipPublish
)

$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$project = Join-Path $repo "PhotoViewer\PhotoViewer.csproj"
$publish = Join-Path $repo "publish"
$nsi = Join-Path $PSScriptRoot "PhotoViewer.nsi"
$nsiContent = Get-Content -LiteralPath $nsi -Raw
if ($nsiContent -match '!define\s+APP_VERSION\s+"([^"]+)"') {
    $appVersion = $Matches[1]
} else {
    throw "Could not determine APP_VERSION from $nsi"
}
$dist = Join-Path $PSScriptRoot "dist"
$output = Join-Path $dist "PhotoViewerSetup-$appVersion.exe"

$makensisCommand = Get-Command makensis.exe -ErrorAction SilentlyContinue
if ($makensisCommand) {
    $makensis = $makensisCommand.Source
} else {
    $fallback = "C:\Program Files (x86)\NSIS\makensis.exe"
    if (Test-Path $fallback) {
        $makensis = $fallback
    } else {
        throw "makensis.exe was not found. Install NSIS 3.x or add it to PATH."
    }
}

if (-not $SkipPublish) {
    Write-Host "Publishing PhotoViewer ($Configuration)..."
    & dotnet publish $project -c $Configuration -r win-x64 --self-contained true -o $publish
    if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed with exit $LASTEXITCODE" }
}

if (-not (Test-Path (Join-Path $publish "PhotoViewer.exe"))) {
    throw "publish\PhotoViewer.exe is missing. Run without -SkipPublish first."
}

if (-not (Test-Path $dist)) { New-Item -ItemType Directory -Path $dist | Out-Null }

Write-Host "Building NSIS installer..."
& $makensis /V4 $nsi
if ($LASTEXITCODE -ne 0) { throw "makensis failed with exit $LASTEXITCODE" }

$item = Get-Item -LiteralPath $output
$hash = Get-FileHash -LiteralPath $output -Algorithm SHA256
[pscustomobject]@{
    Installer = $output
    SizeMB = [math]::Round($item.Length / 1MB, 2)
    Sha256 = $hash.Hash.ToLowerInvariant()
} | ConvertTo-Json -Depth 3
