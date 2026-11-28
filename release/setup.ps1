[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Install', 'Uninstall')][string] $Action,
    [Parameter(Position = 0)][string] $GameDirectory,
    [switch] $NonInteractive
)

$ErrorActionPreference = 'Stop'
$folderName = 'hon-zh-cn'
$markerName = 'installed-package.json'
$packageId = 'hon-reborn-zh-cn'
$managedFiles = @('resources0.jz', 'Play-zh-CN.cmd', 'Noto-Sans-SC-OFL.txt')

function Get-GameRoot([string] $candidate) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { return }
    $candidate = $candidate.Trim().Trim('"')
    $root = Get-Item -LiteralPath $candidate -ErrorAction SilentlyContinue
    if ($null -eq $root -or -not $root.PSIsContainer) { return }
    if (-not (Test-Path -LiteralPath (Join-Path $root.FullName 'bin\juvio.exe') -PathType Leaf)) { return }
    if (-not (Test-Path -LiteralPath (Join-Path $root.FullName 'heroes of newerth\resources0.jz') -PathType Leaf)) { return }
    return $root.FullName
}

function Find-GameRoot {
    if ($GameDirectory) {
        $root = Get-GameRoot $GameDirectory
        if (-not $root) { throw "No HoN Reborn installation found at $GameDirectory." }
        return $root
    }
    $nearby = Get-GameRoot (Split-Path -Parent $PSScriptRoot)
    if ($nearby) { return $nearby }

    $registryPaths = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $roots = @(
        Get-ItemProperty -Path $registryPaths -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -in @('Heroes of Newerth: Reborn', 'Heroes of Newerth Launcher') } |
            ForEach-Object { Get-GameRoot $_.InstallLocation } |
            Select-Object -Unique
    )
    if ($roots.Count -eq 1) { return $roots[0] }
    if ($NonInteractive) { throw 'Specify the installation directory with -GameDirectory.' }
    if ($roots.Count -gt 1) { Write-Host ($roots -join [Environment]::NewLine) }
    $root = Get-GameRoot (Read-Host 'Enter the full path to your HoN Reborn installation')
    if (-not $root) { throw 'The directory must contain bin\juvio.exe and heroes of newerth\resources0.jz.' }
    return $root
}

function Assert-FileHash([string] $path, [string] $expected) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Package file is missing: $path"
    }
    $stream = [IO.File]::OpenRead($path)
    $sha256 = [Security.Cryptography.SHA256]::Create()
    try {
        $actual = [BitConverter]::ToString($sha256.ComputeHash($stream)).Replace('-', '')
    } finally {
        $sha256.Dispose()
        $stream.Dispose()
    }
    if ($actual -ne $expected) {
        throw "File differs from the expected package contents: $path"
    }
}

function Assert-ManagedFolder([string] $path) {
    $item = Get-Item -LiteralPath $path
    if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "The patch location is not an ordinary folder: $path"
    }
    $known = $managedFiles + $markerName
    if (@(Get-ChildItem -LiteralPath $path -Force | Where-Object {
        $_.Name -notin $known -or $_.PSIsContainer -or
        ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
    }).Count -gt 0) {
        throw "The existing patch folder contains user files: $path"
    }
    $marker = Join-Path $path $markerName
    if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) {
        throw "The existing patch folder was not created by this installer: $path"
    }
    $installed = Get-Content -LiteralPath $marker -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($installed.packageId -ne $packageId) { throw "Unknown patch installation: $path" }
    foreach ($file in $managedFiles) {
        Assert-FileHash (Join-Path $path $file) $installed.files.$file
    }
}

function Remove-SetupFolder([string] $path) {
    if (-not (Test-Path -LiteralPath $path -PathType Container)) { return }
    foreach ($file in ($managedFiles + $markerName)) {
        $entry = Join-Path $path $file
        if (Test-Path -LiteralPath $entry -PathType Leaf) { Remove-Item -LiteralPath $entry }
    }
    [IO.Directory]::Delete($path, $false)
}

$installerLock = $null
try {
    $root = Find-GameRoot
    $launcherPath = Join-Path $root 'bin\juvio.exe'
    $running = @(Get-Process -Name 'juvio' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $launcherPath })
    if ($running.Count -gt 0) { throw 'Close HoN Reborn and its launcher before running setup.' }

    $lockPath = Join-Path $root 'hon-zh-cn.setup.lock'
    $installerLock = [IO.FileStream]::new($lockPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::ReadWrite,
        [IO.FileShare]::None, 4096, [IO.FileOptions]::DeleteOnClose)
    $target = Join-Path $root $folderName
    $exists = Test-Path -LiteralPath $target
    if ($exists) { Assert-ManagedFolder $target }

    if ($Action -eq 'Uninstall') {
        if ($exists) { Remove-SetupFolder $target }
        Write-Host 'Simplified Chinese patch removed. Start HoN Reborn from its regular launcher.'
        exit 0
    }

    $manifestPath = Join-Path $PSScriptRoot 'package.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($manifest.packageId -ne $packageId -or $manifest.format -ne 1) {
        throw 'This package uses an unsupported manifest.'
    }
    $base = Get-Item -LiteralPath (Join-Path $root 'heroes of newerth\resources0.jz')
    if ($base.Length -ne $manifest.base.length) {
        throw "This package requires the supported HoN Reborn $($manifest.gameVersion) game files."
    }
    $payload = Join-Path $PSScriptRoot 'payload'
    foreach ($file in $managedFiles) {
        Assert-FileHash (Join-Path $payload $file) $manifest.files.$file
    }
    Write-Host "Checking installed game files for HoN Reborn $($manifest.gameVersion)..."
    Assert-FileHash $base.FullName $manifest.base.sha256
    $id = [Guid]::NewGuid().ToString('N')
    $stage = Join-Path $root "$folderName.pending.$id"
    $backup = Join-Path $root "$folderName.previous.$id"
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    $published = $false
    try {
        foreach ($file in $managedFiles) {
            $destination = Join-Path $stage $file
            Copy-Item -LiteralPath (Join-Path $payload $file) -Destination $destination
            Assert-FileHash $destination $manifest.files.$file
        }
        Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $stage $markerName)
        if ($exists) { [IO.Directory]::Move($target, $backup) }
        try {
            [IO.Directory]::Move($stage, $target)
            $published = $true
        } catch {
            if ($exists) { [IO.Directory]::Move($backup, $target) }
            throw
        }
    } finally {
        if (Test-Path -LiteralPath $stage) { Remove-SetupFolder $stage }
        if ($published -and $exists) { Remove-SetupFolder $backup }
    }
    Write-Host 'Patch installed. In the game, use the language dropdown and restart to apply.'
    Write-Host ('Launch entry: ' + (Join-Path $target 'Play-zh-CN.cmd'))
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($null -ne $installerLock) { $installerLock.Dispose() }
}
