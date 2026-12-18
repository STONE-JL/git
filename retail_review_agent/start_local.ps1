# Start the project-local, CPU-only inference service. No admin install required.
[CmdletBinding()]
param([switch]$Stop, [switch]$App)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot 'runtime'
$server = Join-Path $runtime 'b13435\llama-server.exe'
$model = 'Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
$weights = Join-Path $runtime $model
$pidFile = Join-Path $runtime 'local-model.pid'
$port = 18081

function Get-RetailPilotServer {
    if (Test-Path -LiteralPath $pidFile -PathType Leaf) {
        $serverId = [int](Get-Content -LiteralPath $pidFile -Raw)
        $process = Get-Process -Id $serverId -ErrorAction SilentlyContinue
        if ($process -and $process.Path -eq $server) { return $process }
    }
}

$process = Get-RetailPilotServer
if ($Stop) {
    if ($process) {
        Stop-Process -InputObject $process
        Write-Output 'RetailPilot local model stopped.'
    }
    return
}
if (-not (Test-Path -LiteralPath $server -PathType Leaf) -or
    -not (Test-Path -LiteralPath $weights -PathType Leaf)) {
    throw 'Run .\.venv\Scripts\python.exe setup_local.py first.'
}
if (-not $process) {
    $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if ($listeners.Port -contains $port) { throw 'Port 18081 is occupied. No other process was stopped.' }
    $arguments = @('-m', $model, '--alias', 'qwen3-4b-instruct-2507', '--host', '127.0.0.1',
                   '--port', "$port", '--parallel', '1', '--ctx-size', '4096', '--jinja',
                   '--offline', '--no-webui', '--no-slots')
    $process = Start-Process -FilePath $server -WorkingDirectory $runtime -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'model.log') -RedirectStandardError (Join-Path $runtime 'model-error.log')
    Set-Content -LiteralPath $pidFile -Value $process.Id -Encoding ascii
}
Add-Type -AssemblyName System.Net.Http
$handler = [System.Net.Http.HttpClientHandler]::new()
$handler.UseProxy = $false
$handler.AllowAutoRedirect = $false
$client = [System.Net.Http.HttpClient]::new($handler)
$client.Timeout = [TimeSpan]::FromSeconds(3)
$ready = $false
try {
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($process.HasExited) { throw 'Model failed to start. See runtime\model-error.log.' }
        try {
            $info = $client.GetStringAsync("http://127.0.0.1:$port/v1/models").GetAwaiter().GetResult() | ConvertFrom-Json
            if ($info.data.id -contains 'qwen3-4b-instruct-2507') { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
} finally {
    $client.Dispose()
}
if (-not $ready) { throw 'Model not ready yet. See runtime\model-error.log.' }
Write-Output "RetailPilot Qwen3 ready at 127.0.0.1:$port (PID $($process.Id))."
if ($App) {
    $priorProvider = $env:RETAILPILOT_PROVIDER
    Push-Location -LiteralPath $PSScriptRoot
    try {
        $env:RETAILPILOT_PROVIDER = 'local'
        & '.\.venv\Scripts\python.exe' -m streamlit run app.py --server.address=127.0.0.1
    } finally {
        $env:RETAILPILOT_PROVIDER = $priorProvider
        Pop-Location
    }
}
