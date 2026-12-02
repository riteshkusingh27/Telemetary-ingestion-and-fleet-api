# Seed S = 9152
param(
    [string]$BaseUrl = "http://localhost:8080"
)

$ErrorActionPreference = "Stop"
$cart = "proof-" + (Get-Date -Format "HHmmss")

function Invoke-Sql([string]$sql) {
    docker compose exec -T postgres psql -U telemetry -d telemetry -At -F "|" -c $sql
}

function Send-Batch([string]$json) {
    $file = New-TemporaryFile
    [IO.File]::WriteAllText($file, $json)
    $out = curl.exe -s -w "`nHTTP %{http_code}" -H "Content-Type: application/json" --data-binary "@$file" "$BaseUrl/api/v1/telemetry/batches"
    Remove-Item $file
    $out
}

function Rec([string]$id, [string]$at, $temp) {
    '{"recordId":"' + $id + '","recordedAt":"' + $at + '","cabinTemp1C":' + $temp + ',"cabinTemp2C":null,"doorOpen":false,"compressorState":"ON","fanState":"ON","batteryVoltageV":24.1,"batteryCurrentA":1.8,"socPct":81,"latitude":null,"longitude":null,"faultBits":null}'
}

function Batch([string[]]$recs) {
    '{"schemaVersion":1,"cartId":"' + $cart + '","records":[' + ($recs -join ",") + ']}'
}

$rowsSql = "SELECT record_id, recorded_at, cabin_temp1_c, cabin_temp2_c, fan_state, latitude, received_at FROM telemetry WHERE cart_id = '$cart' ORDER BY recorded_at, record_id"
$countSql = "SELECT count(*) FROM telemetry WHERE cart_id = '$cart'"

"cart under test: $cart"
$batch1 = Batch @((Rec "p1" "2026-12-02T04:30:00Z" 4.2), (Rec "p2" "2026-12-02T04:30:10Z" 4.3), (Rec "p3" "2026-12-02T04:30:20Z" "null"))

"`n=== CASE 1: upload a valid batch ==="
Send-Batch $batch1
"rows stored:"; Invoke-Sql $rowsSql
$c1 = [int](Invoke-Sql $countSql)
"row count after case 1: $c1"

"`n=== CASE 2: replay the identical batch ==="
Send-Batch $batch1
$c2 = [int](Invoke-Sql $countSql)
"row count after case 2: $c2"
"RESULT: " + $(if ($c2 -eq $c1) { "PASS (count unchanged)" } else { "FAIL" })

"`n=== CASE 3: mixed batch, one new record and one stored ID with different data ==="
$before = Invoke-Sql "SELECT * FROM telemetry WHERE cart_id = '$cart' AND record_id = 'p1'"
$mixed = Batch @((Rec "p-new" "2026-12-02T04:30:30Z" 4.4), (Rec "p1" "2026-12-02T04:30:00Z" 9.9))
Send-Batch $mixed
$after = Invoke-Sql "SELECT * FROM telemetry WHERE cart_id = '$cart' AND record_id = 'p1'"
$newRows = [int](Invoke-Sql "SELECT count(*) FROM telemetry WHERE cart_id = '$cart' AND record_id = 'p-new'")
$c3 = [int](Invoke-Sql $countSql)
"existing row p1 before: $before"
"existing row p1 after:  $after"
"p1 unchanged: " + ($before -eq $after)
"p-new rows present (expect 0): $newRows"
"row count after case 3: $c3 (expect $c1)"
"RESULT: " + $(if (($before -eq $after) -and $newRows -eq 0 -and $c3 -eq $c1) { "PASS (409 expected above, original intact, new row rolled back)" } else { "FAIL" })
