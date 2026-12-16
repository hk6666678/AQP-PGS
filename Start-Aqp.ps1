param(
    [int]$Port = 8000,
    [switch]$EnableBailianAgent,
    [switch]$PromptBailianKey,
    [switch]$SaveBailianKey
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONPATH = Join-Path $PSScriptRoot 'backend'
$env:PYTHONUTF8 = '1'
if ($SaveBailianKey) {
    $Host.UI.RawUI.WindowTitle = 'AQP-PGS 保存百炼凭证'
    $key = Read-Host '输入百炼 API Key（输入隐藏，留空取消）' -AsSecureString
    $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($key)
    $previousKey = $env:AQP_MODEL_KEY_BAILIAN
    try {
        $env:AQP_MODEL_KEY_BAILIAN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
        & .venv\Scripts\python.exe tools\bailian_credential.py --save
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
        $key.Dispose()
        $env:AQP_MODEL_KEY_BAILIAN = $previousKey
    }
    return
}
if (-not (Test-Path -LiteralPath 'frontend/dist/index.html')) { throw '请先执行 frontend 中的 npm run build' }
if ($PromptBailianKey -and -not $EnableBailianAgent) { throw '请输入 -EnableBailianAgent 以启用百炼 Agent' }
$occupiedPorts = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
    Where-Object { $_.Port -eq $Port }
if ($occupiedPorts) {
    throw "本机端口 $Port 已被其他程序占用，请先关闭占用进程，或改用其他端口启动（例如：.\Start-Aqp.ps1 -Port 8003）"
}
$previousDb = $env:AQP_DB
$previousKey = $env:AQP_MODEL_KEY_BAILIAN
$worker = $null
try {
if (-not $env:AQP_DB -and -not $env:AQP_ATTACHMENTS -and -not (Test-Path -LiteralPath 'data/aqp.sqlite3')) {
    & .venv\Scripts\python.exe -m aqp.demo
    if ($LASTEXITCODE -ne 0) { throw '演示初始化失败，请检查上方提示后重试' }
    $env:AQP_DB = Join-Path $PSScriptRoot 'data/demo/aqp.sqlite3'
}
if (-not $PromptBailianKey -and [string]::IsNullOrWhiteSpace($env:AQP_MODEL_KEY_BAILIAN)) {
    $hasSavedKey = $false
    & .venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'tools'); import bailian_credential as bc; sys.exit(0 if bc.vault().get_password(bc.SERVICE, bc.ACCOUNT) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) { $hasSavedKey = $true }
    if (-not $hasSavedKey -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
        $optionalKey = Read-Host '未检测到百炼 API Key，输入可直接保存到本机凭据管理器以启用全部 AI Agent（直接回车跳过，先体验本地全部功能）' -AsSecureString
        $optionalKeyPtr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($optionalKey)
        try {
            $optionalPlain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($optionalKeyPtr)
            if (-not [string]::IsNullOrWhiteSpace($optionalPlain)) {
                $env:AQP_MODEL_KEY_BAILIAN = $optionalPlain.Trim()
                & .venv\Scripts\python.exe tools\bailian_credential.py --save
                if ($LASTEXITCODE -ne 0) { throw '保存百炼 API Key 失败，请重试或直接回车跳过' }
                $EnableBailianAgent = $true
            }
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($optionalKeyPtr)
            $optionalKey.Dispose()
        }
    }
}
$worker = Start-Process -FilePath (Join-Path $PSScriptRoot '.venv/Scripts/python.exe') -ArgumentList '-m aqp.paper_worker' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
if ($PromptBailianKey) {
    $bailianKey = Read-Host '输入百炼 API Key' -AsSecureString
    $bailianKeyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($bailianKey)
    try {
        $env:AQP_MODEL_KEY_BAILIAN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bailianKeyPointer)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bailianKeyPointer)
        $bailianKey.Dispose()
    }
}
$serverArgs = @('--port', "$Port")
if ($EnableBailianAgent) { $serverArgs += '--enable-agent' }
& .venv\Scripts\python.exe tools\bailian_credential.py @serverArgs

} finally {
    $env:AQP_DB = $previousDb
    $env:AQP_MODEL_KEY_BAILIAN = $previousKey
    if ($worker -and -not $worker.HasExited) { Stop-Process -Id $worker.Id -ErrorAction SilentlyContinue }
}
