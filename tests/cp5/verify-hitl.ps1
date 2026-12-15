$ErrorActionPreference = "Stop"
$project = "cp5-check-" + [guid]::NewGuid().ToString("N")
$flags = @("compose", "--progress", "quiet", "-p", $project, "--profile", "*", "-f", "compose.yaml", "-f", "tests/cp4/actions-test.yaml", "-f", "tests/cp5/hitl.yaml")
Push-Location (Join-Path $PSScriptRoot "../..")
$previousEncoding = $OutputEncoding
try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    docker @flags up --no-build --no-deps --wait --wait-timeout 100 -d postgres
    if ($LASTEXITCODE) { throw "Temporary PostgreSQL unavailable" }
    $sql = "INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd) VALUES ('C-42','CP5 test','Test','sme','active',100000000)"
    docker @flags exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres -d capstone -c $sql
    if ($LASTEXITCODE) { throw "Cannot seed isolated test account" }
    docker @flags up --no-build --no-deps --wait --wait-timeout 180 -d litellm mcp-data mcp-knowledge mcp-actions agent-api
    if ($LASTEXITCODE) { throw "Isolated CP5 stack unavailable" }
    Get-Content -Raw -Encoding UTF8 services/pipeline/vinpipe/litellm_keys.py | docker @flags run --rm --no-deps -T litellm-init python -
    if ($LASTEXITCODE) { throw "Cannot initialize gateway" }
    foreach ($phase in @("propose", "approve", "replay", "reject")) {
        if ($phase -eq "approve") {
            docker @flags restart agent-api
            if ($LASTEXITCODE) { throw "Cannot restart agent" }
            docker @flags up --no-recreate --no-deps --wait -d agent-api
            if ($LASTEXITCODE) { throw "Agent unavailable" }
        }
        Get-Content -Raw -Encoding UTF8 tests/cp5/verify_hitl.py | docker @flags exec -T agent-api python - $phase
        if ($LASTEXITCODE) { throw "HITL check failed in $phase" }
        $actual = docker @flags exec -T postgres psql -At -U postgres -d capstone -c "SELECT count(*) FROM erp.credit_requests"
        $expected = if ($phase -eq 'propose') { '0' } else { '1' }
        if ($LASTEXITCODE -or $actual -ne $expected) { throw "Unexpected ERP count after $phase" }
        Write-Output "PASS $phase ERP rows=$actual"
    }
} finally {
    $OutputEncoding = $previousEncoding
    docker @flags down
    Pop-Location
    if ($LASTEXITCODE) { throw "Cleanup failed: $project" }
}
