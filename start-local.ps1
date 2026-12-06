param([int]$Port=8765)
$ErrorActionPreference='Stop'
$project=$PSScriptRoot
$interpreter=Join-Path (Split-Path -Parent $project) '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $interpreter -PathType Leaf)) { throw "Missing workspace environment at $interpreter" }
$runtime=Join-Path $project 'state'
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
function Start-ResearchProcess([string[]]$Arguments,[string]$Name){
    $options=@{
        WindowStyle='Hidden'
        FilePath=$interpreter
        ArgumentList=$Arguments
        WorkingDirectory=$project
        RedirectStandardOutput=(Join-Path $runtime "$Name.stdout.log")
        RedirectStandardError=(Join-Path $runtime "$Name.stderr.log")
        PassThru=$true
    }
    Start-Process @options
}
if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) { throw "Port $Port is in use" }
$web=Start-ResearchProcess @('-m','uvicorn','app:app','--host','127.0.0.1','--port',[string]$Port) 'web'
try {
    for($i=0;$i -lt 25;$i++){
        Start-Sleep -Milliseconds 250
        if($web.HasExited){throw 'Web process exited. See state/web.stderr.log'}
        if(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue){break}
    }
    if(!(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)){throw 'Web process did not open its port'}
    $worker=Start-ResearchProcess @('worker.py','--workers','4') 'worker'
    Start-Sleep -Milliseconds 500
    if($worker.HasExited){throw 'Worker exited. See state/worker.stderr.log'}
    [pscustomobject]@{URL="http://127.0.0.1:$Port/";WebProcess=$web.Id;WorkerProcess=$worker.Id}
} catch {
    if(!$web.HasExited){Stop-Process -Id $web.Id}
    if($worker -and !$worker.HasExited){Stop-Process -Id $worker.Id}
    throw
}
