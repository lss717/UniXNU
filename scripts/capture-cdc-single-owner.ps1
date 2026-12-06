param(
    [Parameter(Mandatory=$true)][string]$Port,
    [Parameter(Mandatory=$true)][string]$RawOut,
    [Parameter(Mandatory=$true)][string]$EventLog,
    [int]$Seconds = 1050,
    [int]$ExportAt = 1015,
    [uint32]$RequestId = 424737,
    [switch]$Manual,
    [switch]$StopAfterClientScanEvidence,
    [switch]$StopAfterFrameSnapshot,
    [switch]$StopAfterFramePair
)

$ErrorActionPreference = "Stop"
function Write-Event([string]$Name, [string]$Detail = "") {
    $line = "[$((Get-Date).ToString('o'))] $Name $Detail"
    Add-Content -LiteralPath $EventLog -Value $line -Encoding UTF8
    Write-Output $line
}
function Get-Crc32([byte[]]$Data) {
    [uint32]$crc = [uint32]4294967295
    foreach ($value in $Data) {
        $crc = $crc -bxor [uint32]$value
        for ($bit = 0; $bit -lt 8; ++$bit) {
            if (($crc -band 1) -ne 0) {
                $crc = ($crc -shr 1) -bxor [uint32]3988292384
            } else {
                $crc = $crc -shr 1
            }
        }
    }
    return [uint32]($crc -bxor [uint32]4294967295)
}

$rawPath = [IO.Path]::GetFullPath($RawOut)
New-Item -ItemType Directory -Force -Path (Split-Path $rawPath -Parent) | Out-Null
New-Item -ItemType Directory -Force -Path (Split-Path $EventLog -Parent) | Out-Null
$serial = New-Object IO.Ports.SerialPort $Port,115200,'None',8,'One'
$serial.ReadTimeout = 500
$serial.WriteTimeout = 2000
$serial.DtrEnable = $true
$serial.RtsEnable = $true
$openDeadline = (Get-Date).AddSeconds(120)
$attempt = 0
$pnpQuery = New-Object System.Management.WqlEventQuery "SELECT * FROM __InstanceOperationEvent WITHIN 1 WHERE TargetInstance ISA 'Win32_PnPEntity'"
$pnpScope = New-Object System.Management.ManagementScope 'root\cimv2'
$pnpWatcher = New-Object System.Management.ManagementEventWatcher $pnpScope,$pnpQuery
$pnpWatcher.Options.Timeout = [TimeSpan]::FromSeconds(5)
Write-Event "OPEN_BEGIN" "port=$Port dtr_requested=1 rts_requested=1"
while ($true) {
    ++$attempt
    try {
        $serial.Open()
        Write-Event "OPEN_OK" "port=$Port attempt=$attempt dtr=$($serial.DtrEnable) rts=$($serial.RtsEnable)"
        $pnpWatcher.Dispose()
        break
    } catch {
        if ((Get-Date) -ge $openDeadline) {
            Write-Event "OPEN_FAILED" "port=$Port attempts=$attempt error=$($_.Exception.Message)"
            $pnpWatcher.Dispose()
            $serial.Dispose()
            throw
        }
        if (($attempt % 20) -eq 1) {
            Write-Event "OPEN_RETRY" "port=$Port attempt=$attempt error=$($_.Exception.Message)"
        }
        try { $null = $pnpWatcher.WaitForNextEvent() }
        catch [System.Management.ManagementException] { }
    }
}

$stream = [IO.FileStream]::new($rawPath, [IO.FileMode]::Create,
    [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
$buffer = New-Object byte[] 8192
$started = Get-Date
$deadline = if ($Manual) { [datetime]::MaxValue } else { $started.AddSeconds($Seconds) }
$lastHeartbeat = $started
$firstByte = $false
$sent = $false
$rx = 0
$errors = 0
$textCarry = ""
$lastControl = ""
$selector4Seen = $false
$transferSeen = $false
$retirementSeen = $false
$clientKind0Seen = $false
$snapshotFinalSeen = $false
$pairHeaderSeen = $false
$pairEndStatus = $null
$evidenceStop = $false
try {
    while ((Get-Date) -lt $deadline) {
        $elapsed = ((Get-Date) - $started).TotalSeconds
        if ((-not $Manual) -and (-not $sent) -and ($evidenceStop -or $elapsed -ge $ExportAt)) {
            $frame = New-Object byte[] 16
            [Text.Encoding]::ASCII.GetBytes('UXC1').CopyTo($frame, 0)
            $frame[4] = 1
            $frame[5] = 1
            [Array]::Copy([BitConverter]::GetBytes($RequestId), 0, $frame, 8, 4)
            [Array]::Copy([BitConverter]::GetBytes((Get-Crc32 $frame[0..11])), 0,
                          $frame, 12, 4)
            try {
                $serial.Write($frame, 0, $frame.Length)
                $reason = if ($evidenceStop) {
                    if ($StopAfterFramePair) { "frame-pair-evidence" } else { "client-scan-evidence" }
                } else { "deadline" }
                Write-Event "TX_OK" "request=$RequestId bytes=$($frame.Length) t=$([Math]::Round($elapsed,3)) reason=$reason"
                $sent = $true
            } catch {
                Write-Event "TX_FAILED" "request=$RequestId t=$([Math]::Round($elapsed,3)) error=$($_.Exception.Message)"
                $sent = $true
            }
        }
        try {
            $count = $serial.Read($buffer, 0, $buffer.Length)
            $errors = 0
        } catch [TimeoutException] {
            $count = 0
        } catch {
            ++$errors
            if (($errors % 10) -eq 1) {
                Write-Event "RX_ERROR" "count=$errors error=$($_.Exception.Message)"
            }
            if ($errors -ge 50) { break }
            $count = 0
        }
        if ($count -gt 0) {
            if (-not $firstByte) {
                $firstByte = $true
                Write-Event "FIRST_BYTE" "bytes=$count t=$([Math]::Round($elapsed,3))"
            }
            $stream.Write($buffer, 0, $count)
            $stream.Flush()
            $rx += $count
            $text = $textCarry + [Text.Encoding]::UTF8.GetString($buffer, 0, $count)
            if ((-not $Manual) -and ($StopAfterClientScanEvidence -or $StopAfterFrameSnapshot -or $StopAfterFramePair)) {
                if ($text -match 'NATIVE_LEGACY: client seq [^\r\n]*selector=4 status=0') {
                    if (-not $selector4Seen) {
                        Write-Event "EVIDENCE_SELECTOR4" "t=$([Math]::Round($elapsed,3))"
                        $selector4Seen = $true
                        $transferSeen = $false
                        $retirementSeen = $false
                        $clientKind0Seen = $false
                        $snapshotFinalSeen = $false
                        $pairHeaderSeen = $false
                        $pairEndStatus = $null
                    }
                }
                if ($selector4Seen -and $text -match 'NATIVE_LEGACY: transfer status=0') {
                    $transferSeen = $true
                }
                if ($selector4Seen -and $text -match 'NATIVE_LEGACY: retirement observed') {
                    $retirementSeen = $true
                }
                if ($selector4Seen -and $text -match 'NATIVE_FRAME: frames=[0-9]+ kind=0 ') {
                    $clientKind0Seen = $true
                }
                if ($text -match 'NATIVE_FRAME_SNAPSHOT: status=(ok|failed)') {
                    $snapshotStatus = $matches[1]
                    $snapshotFinalSeen = $true
                    Write-Event "EVIDENCE_SNAPSHOT" "status=$snapshotStatus t=$([Math]::Round($elapsed,3))"
                }
                if ($text -match 'NATIVE_H872_FRAME_HEADER:') {
                    $pairHeaderSeen = $true
                }
                if ($text -match 'NATIVE_H872_FRAME_END: status=(ok|truncated)') {
                    $pairEndStatus = $matches[1]
                    Write-Event "EVIDENCE_FRAME_PAIR_END" "status=$pairEndStatus t=$([Math]::Round($elapsed,3))"
                }
                $scanEvidence = $selector4Seen -and $transferSeen -and
                    $retirementSeen -and $clientKind0Seen
                $complete = if ($StopAfterFrameSnapshot) {
                    $scanEvidence -and $snapshotFinalSeen
                } elseif ($StopAfterFramePair) {
                    $scanEvidence -and $pairHeaderSeen -and ($null -ne $pairEndStatus)
                } else {
                    $scanEvidence
                }
                if (-not $evidenceStop -and $complete) {
                    $evidenceStop = $true
                    Write-Event "EVIDENCE_COMPLETE" "selector4=1 transfer=1 retirement=1 kind0=1 snapshot=$($snapshotFinalSeen ? 1 : 0) pair=$($pairEndStatus ?? 'none') t=$([Math]::Round($elapsed,3))"
                }
            }
            $matches = [regex]::Matches($text, 'CHEESEBURGER_USB: control status start ep=(\d) data_in=(\d)')
            foreach ($match in $matches) {
                $control = "$($match.Groups[1].Value)/$($match.Groups[2].Value)"
                if ($control -ne $lastControl) {
                    Write-Event "CONTROL_STATE" "ep=$($match.Groups[1].Value) data_in=$($match.Groups[2].Value) t=$([Math]::Round($elapsed,3))"
                    $lastControl = $control
                }
            }
            if ($text.Length -gt 512) { $textCarry = $text.Substring($text.Length - 256) } else { $textCarry = $text }
        }
        if (((Get-Date) - $lastHeartbeat).TotalSeconds -ge 60) {
            Write-Event "HEARTBEAT" "rx=$rx t=$([Math]::Round($elapsed,0)) sent=$sent"
            $lastHeartbeat = Get-Date
        }
    }
} finally {
    $stream.Dispose()
    if ($serial.IsOpen) { $serial.Close() }
    $serial.Dispose()
}
Write-Event "DONE" "rx=$rx sent=$sent raw=$rawPath"
