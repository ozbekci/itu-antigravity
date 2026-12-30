# Usage: install.ps1 [client ...] [--enable-mail-send]
$ErrorActionPreference = "Stop"

$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvDir = Join-Path $RepoDir ".venv"

function Get-PythonCommand {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        return @("py", "-3")
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        return @("python")
    }
    throw "Python 3.10+ bulunamadi. Lutfen https://www.python.org/downloads/ adresinden Python kurun."
}

$PyCmd = Get-PythonCommand
Write-Host "==> Creating Python virtual environment in $VenvDir"
if ($PyCmd.Length -eq 2) {
    & $PyCmd[0] $PyCmd[1] -m venv $VenvDir
} else {
    & $PyCmd[0] -m venv $VenvDir
}

$PipBin = Join-Path $VenvDir "Scripts\pip.exe"
$Bin = Join-Path $VenvDir "Scripts\itu-mcp.exe"

Write-Host "==> Installing itu-mcp (editable, with Windows Credential Manager keyring)"
& $PipBin install --upgrade pip | Out-Null
# The package used to be called itu-antigravity and owns the same commands.
if ((& $PipBin list --format=freeze) -match "^itu[-_]antigravity==") {
    & $PipBin uninstall -y itu-antigravity | Out-Null
}
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $RepoDir "src\itu_antigravity.egg-info")
& $PipBin install -e $RepoDir
if ($LASTEXITCODE -ne 0) { throw "pip install basarisiz oldu." }

if ($args.Count -gt 0) {
    Write-Host "==> Adding the server to: $args"
    & $Bin install @args
    if ($LASTEXITCODE -ne 0) { throw "itu-mcp install basarisiz oldu." }
}

Write-Host ""
Write-Host "Kurulum tamamlandi!"
if ($args.Count -eq 0) {
    Write-Host "Yapay zeka aracina ekle (claude-code, claude-desktop, cursor, vscode, codex, antigravity):"
    Write-Host "  & `"$Bin`" install claude-code"
}
Write-Host "ITU hesabini guvenli kaydet ve test et:"
Write-Host "  & `"$Bin`" login"
Write-Host "  & `"$Bin`" test"
