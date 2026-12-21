<#
.SYNOPSIS
  Installs PC-Control from this checkout and registers it in Claude Code or Codex.
.DESCRIPTION
  1. pip-installs the package (non-editable by default; -Editable for development).
  2. Runs `pc-control install`, which registers the MCP server, writes the skill, adds a managed block to ~/.claude/CLAUDE.md
     and registers the permission hooks. `uninstall.ps1` undoes all of it.
.PARAMETER Mode
  follow (default: follows Claude Code's permission mode) | auto | ask | strict | bypass
.PARAMETER Client
  claude (default) or codex. Codex follow uses auto; user permissions use MCP elicitation.
.PARAMETER AllowReads
  Let `windows` and `look` run without asking.
.PARAMETER Editable
  pip install -e (development).
#>
param(
    [ValidateSet('claude', 'codex')][string]$Client = 'claude',
    [ValidateSet('follow', 'auto', 'ask', 'strict', 'bypass')][string]$Mode = 'follow',
    [switch]$AllowReads,
    [switch]$Editable
)
$ErrorActionPreference = 'Stop'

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

$py = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $py) {
    throw (Get-PcControlText 'Python 3.10+ was not found in PATH. Install it from https://www.python.org/downloads/ and try again.' `
        'No se encontró Python 3.10+ en PATH. Instálalo desde https://www.python.org/downloads/ y vuelve a intentarlo.')
}
$ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$ver -lt [version]'3.10') {
    throw (Get-PcControlText "Python 3.10+ is required (found $ver)." "Se requiere Python 3.10+ (versión encontrada: $ver).")
}
if ($Client -eq 'codex' -and $AllowReads) {
    throw (Get-PcControlText '-AllowReads is only available for Claude Code.' '-AllowReads solo está disponible para Claude Code.')
}
if (-not (Get-Command $Client -ErrorAction SilentlyContinue)) {
    if ($Client -eq 'codex') {
        throw (Get-PcControlText "The 'codex' command was not found in PATH. Install Codex first." `
            "No se encontró el comando 'codex' en PATH. Instala Codex primero.")
    }
    Write-Warning (Get-PcControlText `
        "The 'claude' command was not found in PATH: install Claude Code first (https://claude.com/claude-code), then run this script again." `
        "No se encontró 'claude' en PATH: instala Claude Code (https://claude.com/claude-code) y ejecuta de nuevo este script.")
}

# Before 0.6 the package was called "pc-control"; it is now "claude-pc-control" and both install the same files (pc_control/), so an old
# install has to be removed BEFORE the new one goes in (removing it afterwards would delete the new code).
$prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'      # Windows PowerShell 5.1: stderr of a native command is fatal under 'Stop'
& python -c "import importlib.metadata as m, sys; sys.exit(0 if 'pc-control' in {(d.metadata['Name'] or '').lower().replace('_', '-') for d in m.distributions()} else 1)" 2>$null
$hasLegacy = ($LASTEXITCODE -eq 0); $ErrorActionPreference = $prev
if ($hasLegacy) {
    Write-Host (Get-PcControlText "Removing the old 'pc-control' package (now 'claude-pc-control')..." `
        "Eliminando el paquete antiguo 'pc-control' (ahora 'claude-pc-control')...")
    & python -m pip uninstall -y pc-control
    if ($LASTEXITCODE -ne 0) {
        throw (Get-PcControlText "Could not uninstall the old 'pc-control' package." `
            "No se pudo desinstalar el paquete antiguo 'pc-control'.")
    }
}

# only OUR source: this script saved next to another project's pyproject.toml must not install (and run the build code of) that project
$toml = if ($PSScriptRoot) { Join-Path $PSScriptRoot 'pyproject.toml' }
$hasSource = [bool]($toml -and (Test-Path $toml) -and (Select-String -Path $toml -Pattern '^name\s*=\s*"claude-pc-control"' -Quiet))
# Python puts the folder it starts in first on its import path: never one where someone else's files could be
Push-Location $env:SystemRoot
try {
if ($Editable) {
    if (-not $hasSource) {
        throw (Get-PcControlText '-Editable needs the full source folder (pyproject.toml next to this script).' `
            '-Editable necesita el código fuente completo (pyproject.toml junto a este script).')
    }
    & python -m pip install -e $PSScriptRoot
} elseif ($hasSource) {
    & python -m pip install --upgrade $PSScriptRoot
} else {
    # only this script was downloaded: install the latest release straight from PyPI (no git needed)
    & python -m pip install --upgrade 'claude-pc-control'
}
if ($LASTEXITCODE -ne 0) { throw (Get-PcControlText 'pip install failed.' 'La instalación con pip falló.') }

$cliArgs = @('-m', 'pc_control.cli', 'install', '--client', $Client, '--mode', $Mode)
if ($AllowReads) { $cliArgs += '--allow-reads' }
& python @cliArgs
if ($LASTEXITCODE -ne 0) { throw (Get-PcControlText 'pc-control install failed.' 'La instalación de pc-control falló.') }
Write-Host (Get-PcControlText `
    "`nPC-Control installed for $Client. Reconnect MCP or open a NEW session; the tools appear as PC-Control." `
    "`nPC-Control instalado para $Client. Reconecta MCP o abre una sesión NUEVA; las herramientas aparecen como PC-Control.") `
    -ForegroundColor Green
} finally { Pop-Location }
