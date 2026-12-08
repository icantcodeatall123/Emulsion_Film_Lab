# Install a local Windows build for the current user, without administrator rights.
# Copies dist\EmulsionFilmLab (made by build.py) to %LOCALAPPDATA%\Programs\Emulsion Film Lab
# and adds a Start Menu shortcut. Run it again after a new build to replace the install.
# -WaitForExit waits until Emulsion Film Lab is closed, then installs.
# -DesktopShortcut also adds a Desktop shortcut; without it, a Desktop shortcut to this install is removed.
param([switch]$WaitForExit, [switch]$DesktopShortcut)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root "dist\EmulsionFilmLab"
$target = Join-Path $env:LOCALAPPDATA "Programs\Emulsion Film Lab"
$staging = "$target.new"
$previous = "$target.old"
$exe = Join-Path $target "EmulsionFilmLab.exe"

if (-not (Test-Path (Join-Path $source "EmulsionFilmLab.exe"))) {
    throw "No build at $source. Run build.py first."
}

# The copy goes to a staging folder first, so the install itself is two renames.
foreach ($path in @($staging, $previous)) {
    if (Test-Path $path) { Remove-Item -Recurse -Force -Confirm:$false $path }
}
New-Item -ItemType Directory -Force (Split-Path -Parent $target) | Out-Null
Copy-Item -Recurse -Force $source $staging

function Test-Running { [bool](Get-Process -Name "EmulsionFilmLab" -ErrorAction SilentlyContinue) }
if (Test-Running) {
    if (-not $WaitForExit) {
        Remove-Item -Recurse -Force -Confirm:$false $staging
        throw "Emulsion Film Lab is running. Close it, then run this script again."
    }
    Write-Output "Waiting for Emulsion Film Lab to close..."
    $closedFor = 0
    while ($closedFor -lt 5) {
        Start-Sleep -Seconds 1
        $closedFor = if (Test-Running) { 0 } else { $closedFor + 1 }
    }
}

if (Test-Path $target) { Move-Item $target $previous }
Move-Item $staging $target
if (Test-Path $previous) { Remove-Item -Recurse -Force -Confirm:$false $previous }

$shell = New-Object -ComObject WScript.Shell
$folders = @([Environment]::GetFolderPath("Programs"))
$desktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "Emulsion Film Lab.lnk"
if ($DesktopShortcut) {
    $folders += [Environment]::GetFolderPath("Desktop")
} elseif ((Test-Path $desktopLink) -and ($shell.CreateShortcut($desktopLink).TargetPath -eq $exe)) {
    Remove-Item -Force -Confirm:$false $desktopLink
}
foreach ($folder in $folders) {
    $shortcut = $shell.CreateShortcut((Join-Path $folder "Emulsion Film Lab.lnk"))
    $shortcut.TargetPath = $exe
    $shortcut.WorkingDirectory = $target
    $shortcut.IconLocation = "$exe,0"
    $shortcut.Description = "Emulsion Film Lab"
    $shortcut.Save()
}

Write-Output "Installed to $target"
