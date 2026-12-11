param([Parameter(Mandatory=$true)][string]$AuditRoot, [string]$RunPrefix='smoke-final')
$ErrorActionPreference='Stop'
$auditPath=(Resolve-Path -LiteralPath $AuditRoot).Path
$processes=Get-Content -LiteralPath (Join-Path $auditPath "$RunPrefix-processes.json") -Raw | ConvertFrom-Json
if (@($processes).Count -ne 12) { throw 'All twelve cases must finish before summarizing' }
function Count-Histogram([string]$Text,[string]$Start,[string]$End) {
    $begin=$Text.IndexOf($Start)
    if ($begin -lt 0) { throw "Missing histogram: $Start" }
    $begin += $Start.Length
    $finish=if ($End) {$Text.IndexOf($End,$begin)} else {$Text.Length}
    if ($finish -lt $begin) { throw "Missing histogram boundary: $End" }
    $sum=0L
    foreach($match in [regex]::Matches($Text.Substring($begin,$finish-$begin),'\[\s*(\d+)\]')) { $sum += [long]$match.Groups[1].Value }
    return $sum
}
$records=@()
foreach($process in $processes) {
    $dir=$process.directory
    $log=[IO.File]::ReadAllText((Join-Path $dir 'stdout.log'))
    $log=[regex]::Replace($log,([char]27)+'\[[0-9;]*m','')
    $stderr=[IO.File]::ReadAllText((Join-Path $dir 'stderr.log'))
    $summaryFile=Get-ChildItem (Join-Path $dir 'results') -Filter '*.summary.json' | Select-Object -First 1
    $rawFile=Get-ChildItem (Join-Path $dir 'results') -Filter '*.raw.csv' | Select-Object -First 1
    if (-not $summaryFile -or -not $rawFile) { throw "Missing output: $dir" }
    $summary=Get-Content -LiteralPath $summaryFile.FullName -Raw | ConvertFrom-Json
    $raw=@(Import-Csv -LiteralPath $rawFile.FullName)
    $counts=@{SUCCESS=0;ERROR=0;USER_ABORTED=0;RETRY=0;RETRY_DIFFERENT=0;UNKNOWN=0}
    foreach($row in $raw) {
        $status=$row.'Transaction Status'
        if (-not $status -or -not $counts.ContainsKey($status)) { throw "Invalid outcome: $dir" }
        $counts[$status]++
    }
    $csv=Get-Content -LiteralPath $rawFile.FullName
    $malformed=@($csv | Where-Object { $_ -and $_.Split(',').Count -ne 7 }).Count
    $duration=[double]$summary.'Elapsed Time (nanoseconds)'/1e9
    $computedGoodput=$counts.SUCCESS/$duration
    $metricValid=($malformed -eq 0 -and $raw.Count -eq $summary.'Measured Requests' -and [Math]::Abs($computedGoodput-$summary.'Goodput (requests/second)') -lt 1e-9)
    $success=Count-Histogram $log 'Completed Transactions:' 'Aborted Transactions:'
    $aborts=Count-Histogram $log 'Aborted Transactions:' 'Rejected Transactions (Server Retry):'
    $retry=Count-Histogram $log 'Rejected Transactions (Server Retry):' 'Rejected Transactions (Retry Different):'
    $retryDifferent=Count-Histogram $log 'Rejected Transactions (Retry Different):' 'Unexpected SQL Errors:'
    $errors=Count-Histogram $log 'Unexpected SQL Errors:' 'Unknown Status Transactions:'
    $record=[pscustomobject]@{
        engine=$process.engine;mode=$process.mode;clientsPerWorkload=$process.clientsPerWorkload;
        exitCode=$process.exitCode; measuredRequests=$raw.Count;measuredOutcomes=$counts;
        fullRunSuccess=$success;fullRunAborts=$aborts;fullRunRetryableFailures=$retry;
        fullRunRetryDifferent=$retryDifferent;fullRunErrors=$errors;
        sqlExceptionLines=@([regex]::Matches($log+$stderr,'(?:java\.sql\.SQLException|org\.sqlite\.SQLiteException):')).Count;
        csvMalformedRows=$malformed;goodputMatchesMeasuredSuccess=$metricValid;
        wallSeconds=$process.wallSeconds;observedPeakWorkingSetBytes=$process.observedPeakWorkingSetBytes;
        status=$(if (-not $metricValid -or $process.exitCode -ne 0) {'FAIL'} elseif ($errors -gt 0) {'PARTIAL'} else {'PASS'});
        directory=$dir
    }
    $records += $record
}
ConvertTo-Json -InputObject @($records) -Depth 8 | Set-Content -LiteralPath (Join-Path $auditPath "$RunPrefix-summary.json")
$records | Select-Object engine,mode,clientsPerWorkload,measuredRequests,fullRunSuccess,fullRunErrors,fullRunAborts,fullRunRetryableFailures,status | Format-Table -AutoSize
