<#
.SYNOPSIS
  Refreshes the NYC waste report that is open in Power BI Desktop and checks that it now shows
  the current integration bundle.

.DESCRIPTION
  Power BI Desktop hosts a local Analysis Services engine for the open report. This script:
    1. finds the engine's port in msmdsrv.port.txt (Microsoft Store and installer versions);
    2. picks the model that contains the RefreshInfo and FactRequests tables (this report);
    3. requests a full refresh through the Tabular Object Model (the same refresh as Home > Refresh);
    4. runs a DAX query and checks that RefreshInfo[Run] names the expected bundle and that
       SUM(FactRequests[total_requests]) equals the bundle's validated request_total.

  The expected bundle is $env:AUTO_INTEGRATION_RUN (set by integration/auto_integrate.py --on-publish)
  or, when run by hand, the bundle that integration/outputs/latest.json points to.

  The PBIX file is never saved: the refreshed data lives in the open Desktop session only.
  No credentials are read or printed; Desktop uses its own stored data-source credentials.

  Exit codes: 0 refreshed and verified; 2 Power BI Desktop/report not open; 1 any other failure.
  Libraries: Microsoft TOM and ADOMD.NET client DLLs in .local_packages/tom (see integration/README.md).
#>
param([string]$Run = $env:AUTO_INTEGRATION_RUN)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

$logFolder = Join-Path $root 'integration\auto_integration'
New-Item -ItemType Directory -Force $logFolder | Out-Null
function Write-Step([string]$message) {
    $line = '[refresh_desktop] {0} {1}' -f (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'), $message
    Add-Content -Path (Join-Path $logFolder 'powerbi_refresh.log') -Value $line -Encoding UTF8
    Write-Output $line
}

try {
    $lib = Join-Path $root '.local_packages\tom'
    foreach ($dll in 'Microsoft.AnalysisServices.Core.dll', 'Microsoft.AnalysisServices.dll',
                     'Microsoft.AnalysisServices.Tabular.dll', 'Microsoft.AnalysisServices.AdomdClient.dll') {
        $path = Join-Path $lib $dll
        if (-not (Test-Path $path)) { throw "Missing library $dll in .local_packages\tom" }
        Add-Type -Path $path
    }

    # ---- expected bundle -------------------------------------------------------------------
    $outputs = Join-Path $root 'integration\outputs'
    if ($Run) {
        $bundle = Get-Item $Run
    } else {
        $pointer = Get-Content (Join-Path $outputs 'latest.json') -Raw | ConvertFrom-Json
        $bundle = Get-Item (Join-Path $outputs $pointer.run)
    }
    $receipt = Get-Content (Join-Path $bundle.FullName 'run.json') -Raw | ConvertFrom-Json
    if ($receipt.status -ne 'success') { throw "Bundle $($bundle.Name) is not a successful run" }
    $expectedRun = 'runs/' + $bundle.Name
    $expectedTotal = [int64]$receipt.validation.request_total
    Write-Step "expected bundle $($bundle.Name), request_total $expectedTotal"

    # ---- find open Power BI Desktop engines ------------------------------------------------
    $workspaceRoots = @(
        (Join-Path $env:LOCALAPPDATA 'Microsoft\Power BI Desktop\AnalysisServicesWorkspaces'),
        (Join-Path $env:USERPROFILE 'Microsoft\Power BI Desktop Store App\AnalysisServicesWorkspaces'))
    $engines = Get-Process msmdsrv -ErrorAction SilentlyContinue
    $ports = @()
    foreach ($workspace in $workspaceRoots | Where-Object { Test-Path $_ }) {
        foreach ($file in Get-ChildItem $workspace -Recurse -Filter msmdsrv.port.txt -ErrorAction SilentlyContinue) {
            $port = [int](([IO.File]::ReadAllText($file.FullName, [Text.Encoding]::Unicode)).Trim([char]0, ' ', "`r", "`n"))
            $listener = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
                Where-Object { $engines.Id -contains $_.OwningProcess }
            if ($listener) { $ports += $port }
        }
    }
    $ports = $ports | Sort-Object -Unique
    if (-not $ports) {
        Write-Step 'Power BI Desktop is not running (no local Analysis Services engine found).'
        exit 2
    }

    # ---- refresh every open copy of this report --------------------------------------------
    $refreshed = 0
    foreach ($port in $ports) {
        $server = New-Object Microsoft.AnalysisServices.Tabular.Server
        $server.Connect("Data Source=localhost:$port")
        try {
            foreach ($database in $server.Databases) {
                $tables = @($database.Model.Tables | ForEach-Object { $_.Name })
                if (-not (($tables -contains 'RefreshInfo') -and ($tables -contains 'FactRequests'))) { continue }
                Write-Step "refreshing model on port $port"
                $timer = [Diagnostics.Stopwatch]::StartNew()
                $database.Model.RequestRefresh([Microsoft.AnalysisServices.Tabular.RefreshType]::Full)
                $database.Model.SaveChanges() | Out-Null
                Write-Step ('refresh finished in {0:N1} s' -f $timer.Elapsed.TotalSeconds)

                $connection = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection(
                    "Data Source=localhost:$port;Catalog=$($database.Name)")
                $connection.Open()
                try {
                    $command = $connection.CreateCommand()
                    $command.CommandText = 'EVALUATE ROW("Run", MAX(RefreshInfo[Run]), "Completed", MAX(RefreshInfo[IntegrationCompletedUTC]), "Total", SUM(FactRequests[total_requests]))'
                    $reader = $command.ExecuteReader()
                    [void]$reader.Read()
                    $modelRun = [string]$reader.GetValue(0)
                    $modelCompleted = $reader.GetValue(1)
                    $modelTotal = [int64]$reader.GetValue(2)
                    $reader.Close()
                } finally { $connection.Close() }
                Write-Step "model shows $modelRun, completed $($modelCompleted.ToString('yyyy-MM-dd HH:mm:ss')) UTC, total_requests $modelTotal"
                if ($modelRun -ne $expectedRun) { throw "Model shows $modelRun, expected $expectedRun" }
                if ($modelTotal -ne $expectedTotal) { throw "Model total_requests $modelTotal differs from bundle $expectedTotal" }
                $refreshed++
            }
        } finally { $server.Disconnect() }
    }
    if ($refreshed -eq 0) {
        Write-Step 'Power BI Desktop is open, but not with the NYC waste report (no RefreshInfo/FactRequests model).'
        exit 2
    }
    Write-Step "verified $refreshed open report(s)"
    exit 0
} catch {
    # Exception text from the engine can include a data-source message; it never contains our credentials,
    # because this script holds none. Print type and message so the watcher log shows the cause.
    Write-Step ('FAILED {0}: {1}' -f $_.Exception.GetType().FullName, $_.Exception.Message)
    exit 1
}
