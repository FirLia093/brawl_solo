# Run two independent, unchanged judge calibrations and observe the selected Windows cores.
param(
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][int[]]$Cpu,
    [int]$Samples = 24,
    [int]$SoakSeconds = 30,
    [string]$CapacityCalibration,
    [int]$Matches = 120
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
if (Test-Path -LiteralPath $Output) { throw 'Choose a new private output directory.' }
$dir = (New-Item -ItemType Directory -Path $Output).FullName
Push-Location $repo
try {
    $topology = (& $python -B -c 'import json;from cpu_policy import host;print(json.dumps(host()["topology"]))') | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'CPU topology unavailable.' }
    $physical = @($topology | Where-Object { $_.cpu -in $Cpu } | ForEach-Object core)
    $logical = @($topology | Where-Object { $_.core -in $physical } | ForEach-Object cpu)
    $cpuFilter = ($logical | ForEach-Object { "Name='0,$_'" }) -join ' OR '
    $plan = (& powercfg /getactivescheme | Out-String).Trim()
    $thermal = @()
    $availability = [ordered]@{}
    foreach ($provider in @(
        @{ns='root/WMI'; cls='MSAcpi_ThermalZoneTemperature'; field='CurrentTemperature'},
        @{ns='root/cimv2'; cls='Win32_PerfFormattedData_Counters_ThermalZoneInformation'; field='HighPrecisionTemperature'},
        @{ns='root/LibreHardwareMonitor'; cls='Sensor'; field='Value'},
        @{ns='root/OpenHardwareMonitor'; cls='Sensor'; field='Value'}
    )) {
        $query = @{Namespace=$provider.ns; ClassName=$provider.cls; ErrorAction='Stop'}
        if ($provider.cls -eq 'Sensor') { $query.Filter = "SensorType='Temperature' AND Name LIKE '%CPU%'" }
        try {
            $rows = @(Get-CimInstance @query)
            $availability[$provider.ns] = @{instances=$rows.Count;class=$provider.cls}
            if ($rows.Count) { $thermal += @{query=$query; field=$provider.field} }
        } catch { $availability[$provider.ns] = @{error=$_.Exception.Message;class=$provider.cls} }
    }
    @{selected=$Cpu; monitored=$logical; plan=$plan; thermal=$availability; samples=$Samples; soak_seconds=$SoakSeconds} |
        ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $dir 'environment.json')
    $vendorSensor = $null
    try {
        $vendorSensor = Get-CimInstance -Namespace root/WMI -ClassName LENOVO_GAMEZONE_DATA -ErrorAction Stop
        if (-not $vendorSensor) { throw 'No firmware instance.' }
        $probe = Invoke-CimMethod -InputObject $vendorSensor -MethodName GetCPUTemp
        $availability['Lenovo.GetCPUTemp'] = @{probe=$probe.Data}
    } catch { $availability['Lenovo.GetCPUTemp'] = @{error=$_.Exception.Message}; $vendorSensor = $null }
    $availability | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 (Join-Path $dir 'sensor-status.json')
    $rounds = @('a','b')
    if ($CapacityCalibration) {
        $CapacityCalibration = (Resolve-Path -LiteralPath $CapacityCalibration).Path
        $calibrated = (Get-Content -Raw -Encoding utf8 $CapacityCalibration | ConvertFrom-Json).cycles_per_ms.PSObject.Properties.Name
        if (($Cpu.Count % 2) -or (Compare-Object ($Cpu | ForEach-Object { [string]$_ }) $calibrated)) {
            throw 'Monitored cores must match the calibration.'
        }
        $rounds = @('capacity')
    }
    foreach ($round in $rounds) {
        $cal = Join-Path $dir "$round.json"
        $arguments = @('-B','cpu_calibrate.py',('"{0}"' -f $cal),'--samples',$Samples,'--soak-seconds',$SoakSeconds)
        foreach ($core in $Cpu) { $arguments += @('--cpu',$core) }
        if ($round -eq 'b') { $arguments += @('--repeat-of',('"{0}"' -f (Join-Path $dir 'a.json'))) }
        if ($CapacityCalibration) {
            $arguments = @('-B','-m','tools.capacity_suite',('"{0}"' -f $CapacityCalibration),
                          ('"{0}"' -f (Join-Path $dir 'run')),'--workers',($Cpu.Count / 2),
                          '--profiles','long-heavy','--matches',$Matches,'--keep-databases')
        }
        $proc = Start-Process $python -ArgumentList $arguments -WorkingDirectory $repo -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $dir "$round.stdout") -RedirectStandardError (Join-Path $dir "$round.stderr")
        $log = [IO.StreamWriter]::new((Join-Path $dir "$round-host.jsonl"), $false, [Text.UTF8Encoding]::new($false))
        try {
            do {
                $sample = [ordered]@{utc=[DateTimeOffset]::UtcNow.ToString('o'); errors=@()}
                try {
                    $sample.cores = @(Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter $cpuFilter |
                        Select-Object Name,ProcessorFrequency,ActualFrequency,PercentProcessorPerformance,PercentProcessorTime,PercentInterruptTime,ParkingStatus,PerformanceLimitFlags)
                    $sample.scheduler = Get-CimInstance Win32_PerfFormattedData_PerfOS_System |
                        Select-Object ContextSwitchesPersec,ProcessorQueueLength
                    # Restrict thread accounting to the calibration parent and its direct worker processes.
                    $ids = @($proc.Id) + @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id)" | ForEach-Object ProcessId)
                    if ($CapacityCalibration) {
                        $workerFilter = ($ids | ForEach-Object { "ParentProcessId=$_" }) -join ' OR '
                        $bots = @(Get-CimInstance Win32_Process -Filter "Name='entry.exe' AND ($workerFilter)" | ForEach-Object ProcessId)
                        $sample.bot_pids = $bots
                        $ids += $bots
                    }
                    $threadFilter = ($ids | ForEach-Object { "IDProcess=$_" }) -join ' OR '
                    $sample.threads = @(Get-CimInstance Win32_PerfRawData_PerfProc_Thread -Filter $threadFilter |
                        Select-Object IDProcess,IDThread,ContextSwitchesPersec,PercentProcessorTime)
                } catch { $sample.errors += $_.Exception.Message }
                try { $sample.power_online = @(Get-CimInstance -Namespace root/WMI BatteryStatus | ForEach-Object PowerOnline) }
                catch { $sample.errors += $_.Exception.Message }
                $sample.thermal = @()
                if ($null -ne $vendorSensor) {
                    try { $sample.firmware_cpu_reading = (Invoke-CimMethod -InputObject $vendorSensor -MethodName GetCPUTemp).Data }
                    catch { $sample.errors += $_.Exception.Message }
                }
                foreach ($sensor in $thermal) {
                    $query = $sensor.query
                    try { $sample.thermal += @(Get-CimInstance @query | Select-Object Name,InstanceName,$sensor.field) }
                    catch { $sample.errors += $_.Exception.Message }
                }
                $log.WriteLine(($sample | ConvertTo-Json -Depth 5 -Compress))
                $log.Flush()
            } while (-not $proc.WaitForExit($(if ($CapacityCalibration) { 15000 } else { 2000 })))
            $proc.WaitForExit()
            if ($CapacityCalibration) {
                if ($proc.ExitCode -ne 0) { throw 'Capacity run failed. Preserve the private database and stderr.' }
                continue
            }
            if ($proc.ExitCode -notin 0,1 -or -not (Test-Path $cal)) { throw "Calibration $round did not produce a complete result." }
            $result = Get-Content -Raw -Encoding utf8 $cal | ConvertFrom-Json
            if (($proc.ExitCode -eq 0) -ne $result.passed) { throw 'Calibration verdict differs from its exit status.' }
            Write-Output "$round passed=$($result.passed) failures=$($result.failures -join ', ')"
        } finally { $log.Dispose(); $proc.Dispose() }
    }
    (& powercfg /getactivescheme | Out-String).Trim() | Set-Content -Encoding utf8 (Join-Path $dir 'final-plan.txt')
} finally { Pop-Location }
