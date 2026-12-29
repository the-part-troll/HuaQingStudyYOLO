# Start the local MySQL instance only when needed. Leave the service on 3306 alone.
$ErrorActionPreference = 'Stop'
$dbDir = Join-Path $env:LOCALAPPDATA 'YOLOSYS'
$server = Join-Path $dbDir 'mysql-8.4.13.1-winx64\bin\mysqld.exe'
$python = Join-Path $HOME 'anaconda3\envs\yolo13\python.exe'

function Test-YoloDatabasePort {
    $network = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
    return $network.GetActiveTcpListeners().Port -contains 3307
}

if (-not (Test-YoloDatabasePort)) {
    $process = Start-Process -FilePath $server -WindowStyle Hidden -PassThru `
        -ArgumentList "--defaults-file=`"$dbDir\my.ini`""
    for ($i = 0; $i -lt 80 -and -not $process.HasExited; $i++) {
        if (Test-YoloDatabasePort) { break }
        Start-Sleep -Milliseconds 250
    }
    if (-not (Test-YoloDatabasePort)) { throw "Check $dbDir\mysql.err" }
}

& $python "$PSScriptRoot\manage.py" runserver 127.0.0.1:8000 @args
