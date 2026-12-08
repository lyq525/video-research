param(
    [ValidateSet('serve', 'doctor', 'check')][string]$Action = 'serve',
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    switch ($Action) {
        'doctor' { & $Python -m scripts.doctor }
        'check' {
            $oldPluginFlag = $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD
            try {
                $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
                & $Python -m pytest tests/unit --ignore=tests/unit/test_security.py -ra
            } finally { $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = $oldPluginFlag }
        }
        'serve' {
            if (-not (Test-Path -LiteralPath 'frontend/dist/index.html')) {
                throw 'Frontend build missing. Build frontend after preparing its project dependencies.'
            }
            $taskHost = if ($env:VIDSCOPE_HOST) { $env:VIDSCOPE_HOST } else { '127.0.0.1' }
            $taskPort = if ($env:VIDSCOPE_PORT) { $env:VIDSCOPE_PORT } else { '8000' }
            & $Python -m uvicorn backend.main:app --host $taskHost --port $taskPort
        }
    }
    exit $LASTEXITCODE
} finally { Pop-Location }
