param(
    [ValidateSet('serve', 'doctor', 'check')][string]$Action = 'serve',
    [string]$Python = ''
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not $Python) {
        $projectPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
        $Python = if (Test-Path -LiteralPath $projectPython) { $projectPython } else { 'python' }
    }
    switch ($Action) {
        'doctor' { & $Python -X utf8 -m scripts.doctor }
        'check' {
            $oldPluginFlag = $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD
            try {
                $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
                & $Python -X utf8 -m pytest tests/unit --ignore=tests/unit/test_security.py -ra
            } finally { $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = $oldPluginFlag }
        }
        'serve' {
            if (-not (Test-Path -LiteralPath 'frontend/dist/index.html')) {
                throw 'Frontend build missing. Build frontend after preparing its project dependencies.'
            }
            $taskHost = if ($env:VIDSCOPE_HOST) { $env:VIDSCOPE_HOST } else { '127.0.0.1' }
            $taskPort = if ($env:VIDSCOPE_PORT) { $env:VIDSCOPE_PORT } else { '8000' }
            & $Python -X utf8 -m uvicorn backend.main:app --host $taskHost --port $taskPort
        }
    }
    exit $LASTEXITCODE
} finally { Pop-Location }
