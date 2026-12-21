<#
.SYNOPSIS
  Updates PC-Control from ANY earlier version (including the old "pcsight", which had no update command) and reinstalls it with
  the same settings.
.DESCRIPTION
  1. Gets the new code: if PC-Control runs from a git checkout, `git pull` there; otherwise the latest version from GitHub (no git needed).
  2. Runs the NEW code's `pc-control reinstall`: same mode/scope/options as before, and whatever an earlier version left behind
     (old server name, skill, CLAUDE.md block, hooks, permission rules) is removed. Open a NEW Claude Code session afterwards.
#>
param([switch]$StopServers)
$ErrorActionPreference = 'Stop'
$zip = 'claude-pc-control'   # the latest release published on PyPI (not the unsigned main branch)
function Get-PcControlLanguage {
    $forced = if ($env:PC_CONTROL_LANG) { $env:PC_CONTROL_LANG } else { $env:PCSIGHT_LANG }
    $forced = "$forced".Trim().ToLowerInvariant()
    if ($forced.Length -gt 2) { $forced = $forced.Substring(0, 2) }
    if ($forced -in @('en', 'es')) { return $forced }
    try {
        if (-not ('PcControl.Language' -as [type])) {
            Add-Type -Namespace PcControl -Name Language -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll")]
public static extern ushort GetUserDefaultUILanguage();
'@
        }
        if (([PcControl.Language]::GetUserDefaultUILanguage() -band 0x3FF) -eq 0x0A) { return 'es' }
    } catch { }
    return 'en'
}
$pcLanguage = Get-PcControlLanguage
function Get-PcControlText([string]$en, [string]$es) {
    if ($pcLanguage -eq 'es') { return $es }
    return $en
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw (Get-PcControlText 'Python was not found in PATH.' 'No se encontró Python en PATH.')
}

# Before 0.6 the package was called "pc-control"; it is now "claude-pc-control" and both install the same files (pc_control/), so the old
# one has to go BEFORE the new one is installed (removing it afterwards would delete the new code).
function Get-Python([string]$code) {
    # a probe that may fail (the package is not there): Windows PowerShell 5.1 turns ANY stderr of a native command into a terminating
    # error under 'Stop', even with 2>$null, so the probe runs under 'Continue' and the caller reads ok / out
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & python -c $code 2>$null; return @{ ok = ($LASTEXITCODE -eq 0); out = $out } } finally { $ErrorActionPreference = $prev }
}
function Remove-LegacyPackage {
    $r = Get-Python "import importlib.metadata as m, sys; sys.exit(0 if 'pc-control' in {(d.metadata['Name'] or '').lower().replace('_', '-') for d in m.distributions()} else 1)"
    if ($r.ok) {
        Write-Host (Get-PcControlText "Removing the old 'pc-control' package (now 'claude-pc-control')..." `
            "Eliminando el paquete antiguo 'pc-control' (ahora 'claude-pc-control')...")
        & python -m pip uninstall -y pc-control
        if ($LASTEXITCODE -ne 0) {
            throw (Get-PcControlText "Could not uninstall the old 'pc-control' package." `
                "No se pudo desinstalar el paquete antiguo 'pc-control'.")
        }
    }
}

# Windows will not let pip replace `pc-control-mcp.exe` while it runs (one server per open Claude Code session that uses PC-Control), and
# the launcher cannot even be renamed. Say so BEFORE touching anything, or stop those servers when asked with -StopServers.
# Only servers that run THIS Python's pip launcher block pip (Windows cannot replace a running .exe). Sessions of 0.8.4.6 and later run a
# copy in ~/.pc-control/bin and never block it; servers of another installation (another Python, a venv) are not this update's business.
# Python puts the folder it starts in first on its import path: never one where someone else's files could be
Push-Location $env:SystemRoot
try {
$launchers = @((Get-Python "import sysconfig, os`nfor s in ('nt', 'nt_user'):`n    try: print(os.path.join(sysconfig.get_path('scripts', s), 'pc-control-mcp.exe').lower())`n    except KeyError: pass").out | Where-Object { $_ })
$servers = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and ($launchers -contains $_.ExecutablePath.ToLower()) })
if ($servers.Count) {
    $ids = ($servers | ForEach-Object { $_.ProcessId }) -join ', '
    if (-not $StopServers) {
        throw (Get-PcControlText `
            "PC-Control's server is running (processes ${ids}; each open Claude Code session that uses it has one) and Windows will not let it be replaced meanwhile. Close those sessions and run this again, or run it with -StopServers (their PC-Control tools stop until you open a new session)." `
            "El servidor de PC-Control está en ejecución (procesos ${ids}) y Windows no puede sustituirlo. Cierra esas sesiones y vuelve a intentarlo, o usa -StopServers (sus herramientas se detendrán hasta abrir una sesión nueva).")
    }
    $servers | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host (Get-PcControlText "Stopped the running PC-Control server processes: $ids" `
        "Procesos del servidor de PC-Control detenidos: $ids")
}
# where the installed code lives (empty if PC-Control is not installed, e.g. only the old "pcsight" is)
$probe = Get-Python "import os, pc_control; print(os.path.dirname(os.path.dirname(os.path.abspath(pc_control.__file__))))"
$src = $probe.out
if ($probe.ok -and $src -and (Test-Path (Join-Path $src '.git')) -and (Test-Path (Join-Path $src 'pyproject.toml'))) {
    & git -C $src pull --ff-only
    if ($LASTEXITCODE -ne 0) {
        throw (Get-PcControlText "git pull failed in $src" "git pull falló en $src")
    }
    Remove-LegacyPackage
    & python -m pip install -q -e $src
} else {
    Remove-LegacyPackage
    & python -m pip install -q --upgrade $zip
}
if ($LASTEXITCODE -ne 0) { throw (Get-PcControlText 'pip install failed.' 'La instalación con pip falló.') }

& python -m pc_control.cli reinstall
if ($LASTEXITCODE -ne 0) {
    throw (Get-PcControlText 'pc-control reinstall failed.' 'La reinstalación de pc-control falló.')
}
Write-Host (Get-PcControlText "`nPC-Control is up to date. Open a NEW Claude Code session to load it." `
    "`nPC-Control está actualizado. Abre una sesión NUEVA de Claude Code para cargarlo.") -ForegroundColor Green
} finally { Pop-Location }
