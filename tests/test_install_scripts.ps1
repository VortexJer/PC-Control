$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$temporary = Join-Path ([IO.Path]::GetTempPath()) ('pcc-install-scripts-' + [guid]::NewGuid().ToString('N'))
$previousProfile = $env:USERPROFILE
$previousCodex = $env:CODEX_HOME
$previousLanguage = $env:PC_CONTROL_LANG
$previousLegacyLanguage = $env:PCSIGHT_LANG
$uninstallClaude = '-m pc_control.cli uninstall --client claude'
$uninstallCodex = '-m pc_control.cli uninstall --client codex'
$removePackage = '-m pip uninstall -y claude-pc-control pc-control'
$installPackage = "-m pip install --upgrade $root"
$register = '-m pc_control.cli install --client claude --mode follow'
$zip = 'https://github.com/VortexJer/PC-Control/archive/refs/heads/main.zip'
$updatePackage = "-m pip install -q --upgrade $zip"
$reinstall = '-m pc_control.cli reinstall'
$cases = @(
    @('uninstall-success', 'uninstall.ps1', @{}, 0, 0,
        @($uninstallClaude, $removePackage), $null),
    @('uninstall-cli-error', 'uninstall.ps1', @{}, 23, 0,
        @($uninstallClaude), 'pc-control uninstall failed'),
    @('uninstall-pip-error', 'uninstall.ps1', @{}, 0, 24,
        @($uninstallClaude, $removePackage), 'pip uninstall failed'),
    @('uninstall-keep-package', 'uninstall.ps1', @{KeepPackage = $true}, 0, 0,
        @($uninstallClaude), $null),
    @('uninstall-keep-data', 'uninstall.ps1', @{KeepData = $true}, 0, 0,
        @("$uninstallClaude --keep-data", $removePackage), $null),
    @('uninstall-codex', 'uninstall.ps1', @{Client = 'codex'}, 0, 0,
        @($uninstallCodex, $removePackage), $null),
    @('uninstall-claude-shared', 'uninstall.ps1', @{}, 0, 0,
        @($uninstallClaude), $null),
    @('uninstall-codex-shared', 'uninstall.ps1', @{Client = 'codex'}, 0, 0,
        @($uninstallCodex), $null),
    @('uninstall-missing-python', 'uninstall.ps1', @{}, 0, 0,
        @(), 'Python was not found'),
    @('uninstall-invalid-client', 'uninstall.ps1', @{Client = 'invalid'}, 0, 0,
        @(), 'Client'),
    @('install-success', 'install.ps1', @{}, 0, 0,
        @($installPackage, $register), $null),
    @('install-pip-error', 'install.ps1', @{}, 0, 24,
        @($installPackage), 'pip install failed'),
    @('install-cli-error', 'install.ps1', @{}, 23, 0,
        @($installPackage, $register), 'pc-control install failed'),
    @('install-editable', 'install.ps1', @{Editable = $true}, 0, 0,
        @("-m pip install -e $root", $register), $null),
    @('install-invalid-reads', 'install.ps1', @{Client = 'codex'; AllowReads = $true}, 0, 0,
        @(), '-AllowReads is only available for Claude Code'),
    @('update-success', 'update.ps1', @{}, 0, 0,
        @($updatePackage, $reinstall), $null),
    @('update-pip-error', 'update.ps1', @{}, 0, 24,
        @($updatePackage), 'pip install failed'),
    @('update-cli-error', 'update.ps1', @{}, 23, 0,
        @($updatePackage, $reinstall), 'pc-control reinstall failed')
)

function Invoke-Case($case, $expectedLanguage) {
    $caseName, $scriptName, $options, $cliExit, $pipExit, $expectedCalls, $expectedError = $case
    if ($expectedLanguage -eq 'es' -and $expectedError) {
        $errors = @{
            'pc-control uninstall failed' = 'La desinstalación de pc-control falló'
            'pip uninstall failed' = 'La desinstalación con pip falló'
            'Python was not found' = 'No se encontró Python'
            'Client' = 'Client'
            'pip install failed' = 'La instalación con pip falló'
            'pc-control install failed' = 'La instalación de pc-control falló'
            '-AllowReads is only available for Claude Code' = '-AllowReads solo está disponible para Claude Code'
            'pc-control reinstall failed' = 'La reinstalación de pc-control falló'
        }
        $expectedError = $errors[$expectedError]
    }
    $profileHome = Join-Path $temporary $caseName
    $env:USERPROFILE = $profileHome
    $env:CODEX_HOME = Join-Path $profileHome 'codex'
    [void][IO.Directory]::CreateDirectory($profileHome)
    $unrelated = Join-Path $profileHome 'unrelated.txt'
    [IO.File]::WriteAllText($unrelated, 'keep')
    if ($caseName.EndsWith('-shared')) {
        $other = if ($options.Client -eq 'codex') { Join-Path $profileHome '.claude' } else { $env:CODEX_HOME }
        [void][IO.Directory]::CreateDirectory($other)
        [IO.File]::WriteAllText((Join-Path $other 'pc-control-install.json'), '')
    }
    $calls = New-Object 'System.Collections.Generic.List[string]'
    $output = New-Object 'System.Collections.Generic.List[string]'
    $threw = $false

    # These local functions prevent package, profile, process and network changes.
    function Get-Command {
        param([string]$Name, [string]$ErrorAction)
        if ($Name -eq 'python' -and $caseName -eq 'uninstall-missing-python') { return }
        return [pscustomobject]@{Name = $Name}
    }

    function Get-CimInstance {
        param([string]$ClassName)
    }

    function python {
        if ($args[0] -eq '-c') {
            if ($args[1].Contains('sys.version_info')) {
                $global:LASTEXITCODE = 0
                '3.13'
            } else {
                $global:LASTEXITCODE = 1
            }
            return
        }
        $calls.Add(($args -join ' '))
        if ($args[0] -ne '-m') { throw 'Unexpected Python invocation' }
        if ($args[1] -eq 'pip') {
            $global:LASTEXITCODE = $pipExit
        } elseif ($args[1] -eq 'pc_control.cli') {
            $global:LASTEXITCODE = $cliExit
        } else {
            throw 'Unexpected Python module'
        }
    }

    try {
        & (Join-Path $root $scriptName) @options *>&1 | ForEach-Object { $output.Add($_.ToString()) }
    } catch {
        $threw = $true
        $output.Add($_.Exception.Message)
    }
    $text = $output -join "`n"
    if ($threw -ne [bool]$expectedError) { throw "Unexpected failure state: $text" }
    if ($expectedError -and -not $text.Contains($expectedError)) { throw "Wrong error: $text" }
    if (($calls.ToArray() -join "`n") -ne ($expectedCalls -join "`n")) {
        throw "Unexpected commands: $($calls -join '; ')"
    }
    $success = switch ($scriptName) {
        'uninstall.ps1' {
            if ($expectedLanguage -eq 'es') { 'PC-Control eliminado de' } else { 'PC-Control removed from' }
        }
        'install.ps1' {
            if ($expectedLanguage -eq 'es') { 'PC-Control instalado para' } else { 'PC-Control installed for' }
        }
        'update.ps1' {
            if ($expectedLanguage -eq 'es') { 'PC-Control está actualizado' } else { 'PC-Control is up to date' }
        }
    }
    if ($text.Contains($success) -eq [bool]$expectedError) { throw "Wrong success announcement: $text" }
    if ([IO.File]::ReadAllText($unrelated) -ne 'keep') { throw 'An unrelated file changed' }
}

$failed = 0
$total = 0
try {
    foreach ($scriptName in @('install.ps1', 'update.ps1', 'uninstall.ps1')) {
        $bytes = [IO.File]::ReadAllBytes((Join-Path $root $scriptName))
        if (($bytes[0..2] -join ',') -ne '239,187,191') { throw "$scriptName needs a UTF-8 BOM" }
    }
    $env:PCSIGHT_LANG = 'en'
    foreach ($language in @('en', 'es')) {
        $env:PC_CONTROL_LANG = $language
        foreach ($case in $cases) {
            $total += 1
            try {
                Invoke-Case $case $language
            } catch {
                $failed += 1
                Write-Output "FAIL $language/$($case[0]): $($_.Exception.Message)"
            }
        }
    }
    Add-Type -Namespace PcControlTest -Name Language -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll")]
public static extern ushort GetUserDefaultUILanguage();
'@
    $windowsLanguage = if (([PcControlTest.Language]::GetUserDefaultUILanguage() -band 0x3FF) -eq 0x0A) {
        'es'
    } else { 'en' }
    foreach ($languageCase in @(@('', '', $windowsLanguage), @('fr', '', $windowsLanguage),
                               @('  ES-es  ', 'en', 'es'), @('', 'es', 'es'))) {
        $env:PC_CONTROL_LANG, $env:PCSIGHT_LANG, $expectedLanguage = $languageCase
        $total += 1
        try {
            Invoke-Case $cases[0] $expectedLanguage
        } catch {
            $failed += 1
            Write-Output "FAIL language detection: $($_.Exception.Message)"
        }
    }
} finally {
    $env:USERPROFILE = $previousProfile
    $env:CODEX_HOME = $previousCodex
    $env:PC_CONTROL_LANG = $previousLanguage
    $env:PCSIGHT_LANG = $previousLegacyLanguage
    if (Test-Path -LiteralPath $temporary) {
        Remove-Item -LiteralPath $temporary -Recurse -Force
    }
}
Write-Output "$($total - $failed)/$total install script cases passed"
if ($failed) { exit 1 }
Write-Output 'install scripts verification passed'
exit 0
