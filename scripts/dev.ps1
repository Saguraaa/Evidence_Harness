param(
  [string]$MasPath = 'E:\impfile\imp\ICT\EvidenceRoute-MAS\EvidenceRoute-MAS',
  [switch]$Seed,
  [switch]$Built
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
if (!(Test-Path $python)) { throw '先在项目目录执行 uv sync --python 3.11。' }
$MasPath = (Resolve-Path -LiteralPath $MasPath).Path
if (!(Test-Path (Join-Path $MasPath 'mcp_server.py'))) { throw 'MAS 路径下找不到 mcp_server.py。' }
$local = Join-Path $root '.local'
$env:HARNESS_DATA_DIR = Join-Path $local 'harness'
$env:HARNESS_MODE = 'fake'
$env:EVIDENCEROUTE_MODE = 'mock'
$env:EVIDENCEROUTE_DB = Join-Path $local 'mas_mock.db'
$env:MCP_API_KEY = 'dev-key'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:FAKE_AGENT01_URL = 'http://127.0.0.1:8767/v1/chat/completions'
$env:FAKE_MCP_URL = 'http://127.0.0.1:8765/mcp'
New-Item -ItemType Directory -Force $local | Out-Null
$started = @()
function Start-Local([string]$Name,[string]$File,[string[]]$Arguments,[string]$Working) {
  $p = Start-Process -FilePath $File -ArgumentList $Arguments -WorkingDirectory $Working -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $local "$Name.out.log") -RedirectStandardError (Join-Path $local "$Name.err.log")
  $script:started += $p
}
function Wait-Local([string]$Url) {
  for($i=0;$i -lt 60;$i++) {
    try { $null = Invoke-RestMethod -Uri $Url -Headers @{'X-API-Key'='dev-key'} -TimeoutSec 1; return } catch { Start-Sleep -Milliseconds 250 }
  }
  throw "本地服务没有启动：$Url。请查看 $local 下的日志。"
}
try {
  Start-Local mas $python @('-m','uvicorn','mcp_server:app','--host','127.0.0.1','--port','8765') $MasPath
  Start-Local fake $python @('-m','uvicorn','fakes.fake_agent01:app','--host','127.0.0.1','--port','8767') $root
  Start-Local harness $python @('-m','uvicorn','harness.app:app','--host','127.0.0.1','--port','8766','--timeout-graceful-shutdown','3') $root
  Wait-Local 'http://127.0.0.1:8765/health'
  Wait-Local 'http://127.0.0.1:8767/openapi.json'
  Wait-Local 'http://127.0.0.1:8766/api/mode'
  if ($Seed) { Push-Location $root; try { & $python -m scripts.demo_seed; if ($LASTEXITCODE) { throw '演示数据生成失败。' } } finally { Pop-Location } }
  if ($Built) {
    Write-Output '本机审查： http://127.0.0.1:8766'
    while ($true) { Start-Sleep -Seconds 1 }
  } else {
    Write-Output '本机审查： http://127.0.0.1:5173'
    Push-Location $root
    try { & npm --prefix web run dev } finally { Pop-Location }
  }
} finally { $started | Where-Object { !$_.HasExited } | Stop-Process }

