$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Virtual environment not found. Follow the installation instructions in README.md.'
}
Set-Location -LiteralPath $projectDir

function Test-Api {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2
        return $health.status -eq 'ok' -and $health.storage -eq 'local sqlite' -and $health.mode -eq 'demo'
    } catch {
        return $false
    }
}

if (-not (Test-Api)) {
    $logDir = Join-Path $projectDir 'data'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $logId = [guid]::NewGuid().ToString('N')
    $errorLog = Join-Path $logDir "api-$logId.err.log"
    $outputLog = Join-Path $logDir "api-$logId.out.log"
    $api = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','backend.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $projectDir -WindowStyle Hidden -RedirectStandardOutput $outputLog -RedirectStandardError $errorLog -PassThru
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (Test-Api) { break }
        if ($api.HasExited) { break }
        Start-Sleep -Milliseconds 500
    }
    if (-not (Test-Api)) {
        throw "API startup failed. Check port 8000 and the log: $errorLog"
    }
    Write-Host 'API started: http://127.0.0.1:8000'
} else {
    Write-Host 'Using existing API: http://127.0.0.1:8000'
}

$portTest = New-Object System.Net.Sockets.TcpClient
try {
    $portTest.Connect('127.0.0.1', 8501)
    Write-Host 'Port 8501 is already in use. If the dashboard is running, open http://localhost:8501.'
    return
} catch [System.Net.Sockets.SocketException] {
    # Nothing is listening on the dashboard port.
} finally {
    $portTest.Dispose()
}

Write-Host 'Starting dashboard: http://localhost:8501 (stop with Ctrl+C)'
& $python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
