<#
.SYNOPSIS
  Removes PC-Control completely: Claude Code registration, skill, CLAUDE.md block, hooks, permissions, data folder and the package.
.PARAMETER KeepData
  Keep the ~/.pc-control data folder (allow list, approvals).
.PARAMETER KeepPackage
  Keep the pip package (only undo the Claude Code integration).
.PARAMETER Client
  claude (default) or codex. The package is kept while the other client is installed.
#>
param([ValidateSet('claude', 'codex')][string]$Client = 'claude', [switch]$KeepData, [switch]$KeepPackage)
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

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw (Get-PcControlText 'Python was not found in PATH.' 'No se encontró Python en PATH.')
}
$cliArgs = @('-m', 'pc_control.cli', 'uninstall', '--client', $Client)
if ($KeepData) { $cliArgs += '--keep-data' }
& python @cliArgs
if ($LASTEXITCODE -ne 0) {
    throw (Get-PcControlText 'pc-control uninstall failed; package removal was not attempted.' `
        'La desinstalación de pc-control falló; no se intentó eliminar el paquete.')
}

$otherClient = if ($Client -eq 'codex') { 'claude' } else { 'codex' }
$otherHome = if ($otherClient -eq 'codex') {
    if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
} else { Join-Path $env:USERPROFILE '.claude' }
$otherInstalled = Test-Path (Join-Path $otherHome 'pc-control-install.json')
if ($otherInstalled) {
    Write-Host (Get-PcControlText 'Keeping the shared Python package: the other client is still installed.' `
        'Se conserva el paquete Python compartido: el otro cliente sigue instalado.')
}
if (-not $KeepPackage -and -not $otherInstalled) {
    # the package is "claude-pc-control" since 0.6 and was "pc-control" before: remove whichever (or both) is there
    & python -m pip uninstall -y claude-pc-control pc-control
    if ($LASTEXITCODE -ne 0) {
        throw (Get-PcControlText 'pip uninstall failed; PC-Control may only be partially removed.' `
            'La desinstalación con pip falló; PC-Control podría haberse eliminado solo parcialmente.')
    }
}
Write-Host (Get-PcControlText "`nPC-Control removed from $Client. Open a new session to see the change." `
    "`nPC-Control eliminado de $Client. Abre una sesión nueva para ver el cambio.") -ForegroundColor Green
