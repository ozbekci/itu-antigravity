$ErrorActionPreference = "Stop"

$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PluginDir = Join-Path $env:USERPROFILE ".gemini\config\plugins\itu"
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
$McpBin = Join-Path $VenvDir "Scripts\itu-mcp.exe"
$CliBin = Join-Path $VenvDir "Scripts\itu-antigravity.exe"

Write-Host "==> Installing itu-antigravity (editable, with Windows Credential Manager keyring)"
& $PipBin install --upgrade pip | Out-Null
& $PipBin install -e $RepoDir

Write-Host "==> Installing Antigravity plugin bundle to $PluginDir"
New-Item -ItemType Directory -Force -Path (Join-Path $PluginDir "assets") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $PluginDir "rules") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $PluginDir "skills\itu") | Out-Null

Copy-Item -Force (Join-Path $RepoDir "plugin.json") (Join-Path $PluginDir "plugin.json")
Copy-Item -Force (Join-Path $RepoDir "README.md") (Join-Path $PluginDir "README.md")
Copy-Item -Force (Join-Path $RepoDir "assets\logo.svg") (Join-Path $PluginDir "assets\logo.svg")
Copy-Item -Force (Join-Path $RepoDir "rules\AGENTS.md") (Join-Path $PluginDir "rules\AGENTS.md")
Copy-Item -Force (Join-Path $RepoDir "skills\itu\SKILL.md") (Join-Path $PluginDir "skills\itu\SKILL.md")

$McpConfig = @{
    mcpServers = @{
        "itu-campus" = @{
            command = $McpBin
            args    = @()
            env     = @{
                PYTHONUTF8 = "1"
            }
        }
    }
} | ConvertTo-Json -Depth 5

[System.IO.File]::WriteAllText(
    (Join-Path $PluginDir "mcp_config.json"),
    $McpConfig + "`n",
    (New-Object System.Text.UTF8Encoding($false))
)

Write-Host ""
Write-Host "Kurulum tamamlandi!"
Write-Host "  - Plugin klasoru : $PluginDir"
Write-Host "  - CLI araci      : $CliBin"
Write-Host "  - MCP sunucusu   : $McpBin"
Write-Host ""
Write-Host "Sonraki adim - ITU hesabini Windows Credential Manager'a guvenli kaydet:"
Write-Host "  $CliBin login"
Write-Host "  $CliBin test"
