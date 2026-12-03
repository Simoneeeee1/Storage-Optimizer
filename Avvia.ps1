param([switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$appUrl = 'http://127.0.0.1:8000/'
$backendUrl = 'http://127.0.0.1:8000/api/status'

function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect('127.0.0.1', $Port); return $true }
    catch { return $false }
    finally { $client.Dispose() }
}

function Test-Backend {
    try {
        $status = Invoke-RestMethod -Uri $backendUrl -TimeoutSec 2
        $expected = [IO.Path]::GetFullPath((Join-Path $root 'backups'))
        return $status.backup_dir -and [IO.Path]::GetFullPath($status.backup_dir) -eq $expected
    } catch { return $false }
}

# Il backend serve anche l'interfaccia compilata: controlliamo che la pagina ci sia.
function Test-Interface {
    try {
        $response = Invoke-WebRequest -Uri $appUrl -UseBasicParsing -TimeoutSec 2
        return $response.Content -match '<title>Storage Optimizer</title>'
    } catch { return $false }
}

try {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw 'Manca Python locale. Segui la preparazione iniziale nel README.'
    }
    $frontend = Join-Path $root 'frontend'
    $index = Join-Path $frontend 'dist\index.html'

    $backendReady = Test-Backend
    if (-not $backendReady -and (Test-Port 8000)) { throw 'La porta 8000 e occupata da un altro programma. Nessun processo e stato chiuso.' }

    if (-not $backendReady) {
        # Node.js serve solo per costruire l'interfaccia: la prima volta o dopo modifiche al codice.
        $newest = Get-ChildItem -LiteralPath (Join-Path $frontend 'src') -Recurse -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        $needsBuild = -not (Test-Path -LiteralPath $index) -or ($newest -and $newest.LastWriteTime -gt (Get-Item -LiteralPath $index).LastWriteTime)
        $nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
        if ($needsBuild -and -not $nodeCommand -and (Test-Path -LiteralPath $index)) {
            # L'interfaccia gia costruita basta per usare il programma: Node serve solo a ricostruirla.
            Write-Host 'Node.js non trovato: uso l''interfaccia gia costruita (potrebbe non includere le ultime modifiche).' -ForegroundColor Yellow
            $needsBuild = $false
        }
        if ($needsBuild) {
            if (-not $nodeCommand) { throw 'Node.js non trovato: serve per costruire l''interfaccia la prima volta. Installa Node.js, riapri il terminale e riprova.' }
            $nodeMajor = [int]((& $nodeCommand.Source --version).TrimStart('v').Split('.')[0])
            if ($nodeMajor -lt 22) { throw 'Node.js troppo vecchio: serve la versione 22 o successiva.' }
            if (-not (Test-Path -LiteralPath (Join-Path $frontend 'node_modules\vite\bin\vite.js'))) { throw 'Mancano le dipendenze del frontend. Segui la preparazione iniziale nel README.' }
            Write-Host 'Costruisco l''interfaccia (solo la prima volta o dopo modifiche)...'
            & $nodeCommand.Source (Join-Path $frontend 'node_modules\vite\bin\vite.js') build $frontend
            if ($LASTEXITCODE -ne 0) { throw 'Costruzione dell''interfaccia non riuscita.' }
        }

        $logs = Join-Path $root 'log'
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $run = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
        Write-Host 'Avvio il programma: database, scansioni e interfaccia...'
        Start-Process -FilePath $python -ArgumentList '-m','uvicorn','backend.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs "backend_$run.out.log") -RedirectStandardError (Join-Path $logs "backend_$run.err.log")
    } else {
        Write-Host 'Programma gia attivo: riutilizzo il server locale.'
    }

    $deadline = (Get-Date).AddSeconds(45)
    $ready = $false
    do {
        if ((Test-Backend) -and (Test-Interface)) { $ready = $true; break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    if (-not $ready) { throw "Avvio non riuscito. Controlla i file nella cartella $(Join-Path $root 'log'). Se un'altra copia era gia attiva, chiudila e riprova." }
    if (-not $NoBrowser) { Start-Process $appUrl }
    Write-Host "Storage Optimizer pronto: $appUrl"
    Write-Host 'Il programma resta attivo in background anche chiudendo il browser.'
    Write-Host "Messaggi delle operazioni: $(Join-Path $root 'log\backend.log')"
} catch {
    Write-Host ("Errore: " + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
