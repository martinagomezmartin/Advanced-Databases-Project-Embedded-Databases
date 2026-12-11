param(
    [Parameter(Mandatory=$true)][string]$AuditRoot,
    [string]$RepositoryRoot = (Get-Location).Path,
    [string]$RunPrefix = 'smoke',
    [string]$JavaExecutable = '',
    [string]$NativeStem = 'native'
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $RepositoryRoot
$auditPath = (Resolve-Path -LiteralPath $AuditRoot).Path
$classpath = (Join-Path $auditPath 'bin/benchbase.jar') + ';' + (Join-Path $auditPath 'runtime/*')
$javaPath = if ($JavaExecutable) {$JavaExecutable} elseif ($env:JAVA_HOME) {Join-Path $env:JAVA_HOME 'bin/java.exe'} else {(Get-Command java.exe).Source}
$binaryHash = (Get-FileHash -LiteralPath (Join-Path $auditPath 'bin/benchbase.jar') -Algorithm SHA256).Hash
$records = @()
foreach ($engine in @('sqlite','duckdb')) {
    $extension = if ($engine -eq 'duckdb') {'duckdb'} else {'sqlite'}
    foreach ($concurrency in @(1,2)) {
        foreach ($mode in @('oltp','olap','mixed')) {
            $casePath = Join-Path $auditPath "$engine/$RunPrefix/$mode-c$concurrency"
            if (Test-Path -LiteralPath $casePath) { throw "Refusing to reuse audit case: $casePath" }
            New-Item -ItemType Directory -Path $casePath | Out-Null
            Copy-Item -LiteralPath (Join-Path $auditPath "$engine/$NativeStem.$extension") -Destination (Join-Path $casePath "input.$extension")
            [xml]$config = [IO.File]::ReadAllText((Join-Path $auditPath "$engine/config.xml"))
            $config.parameters.terminals = [string]$concurrency
            $url = "jdbc:${engine}:" + (Join-Path $casePath "input.$extension").Replace('\','/')
            if ($engine -eq 'sqlite') { $url += '?foreign_keys=on&date_class=TEXT' }
            $config.parameters.url = $url
            $work = $config.SelectSingleNode('/parameters/works/work')
            foreach ($rate in @($work.SelectNodes('rate[@bench]'))) { [void]$work.RemoveChild($rate) }
            if ($mode -ne 'mixed') {
                $rate = $config.CreateElement('rate')
                $rate.SetAttribute('bench', $(if ($mode -eq 'oltp') {'chbenchmark'} else {'tpcc'}))
                $rate.InnerText = 'disabled'
                [void]$work.AppendChild($rate)
            }
            $configPath = Join-Path $casePath 'config.xml'
            $config.Save($configPath)
            # Quote arguments that can contain spaces in the Windows command line.
            $arguments = @('-Duser.language=en', '-Duser.country=US', '-cp', ('"'+$classpath+'"'),
                'com.oltpbenchmark.DBWorkload', '-b', 'tpcc,chbenchmark', '-c', ('"'+$configPath+'"'),
                '--execute=true', '-d', ('"'+(Join-Path $casePath 'results')+'"'))
            $command = '"' + $javaPath + '" ' + ($arguments -join ' ')
            Add-Content -LiteralPath (Join-Path $auditPath 'commands-smoke.txt') -Value $command
            $watch = [Diagnostics.Stopwatch]::StartNew()
            $process = New-Object Diagnostics.Process
            $process.StartInfo = New-Object Diagnostics.ProcessStartInfo
            $process.StartInfo.FileName = $javaPath
            $process.StartInfo.Arguments = $arguments -join ' '
            $process.StartInfo.UseShellExecute = $false
            $process.StartInfo.CreateNoWindow = $true
            $process.StartInfo.RedirectStandardOutput = $true
            $process.StartInfo.RedirectStandardError = $true
            [void]$process.Start()
            $stdoutTask = $process.StandardOutput.ReadToEndAsync()
            $stderrTask = $process.StandardError.ReadToEndAsync()
            $peakWorkingSet = 0L
            while (-not $process.WaitForExit(250)) {
                $process.Refresh()
                $peakWorkingSet = [Math]::Max($peakWorkingSet, $process.PeakWorkingSet64)
            }
            $process.WaitForExit()
            $watch.Stop()
            [IO.File]::WriteAllText((Join-Path $casePath 'stdout.log'), $stdoutTask.GetAwaiter().GetResult())
            [IO.File]::WriteAllText((Join-Path $casePath 'stderr.log'), $stderrTask.GetAwaiter().GetResult())
            $record = [pscustomobject]@{
                engine=$engine; mode=$mode; clientsPerWorkload=$concurrency;
                exitCode=$process.ExitCode; wallSeconds=$watch.Elapsed.TotalSeconds;
                observedPeakWorkingSetBytes=$peakWorkingSet; directory=$casePath
                binarySha256=$binaryHash;nativeStem=$NativeStem
            }
            $records += $record
            ConvertTo-Json -InputObject @($records) -Depth 6 | Set-Content -LiteralPath (Join-Path $auditPath "$RunPrefix-processes.json")
            Write-Output "$engine $mode clients=$concurrency exit=$($process.ExitCode)"
        }
    }
}
