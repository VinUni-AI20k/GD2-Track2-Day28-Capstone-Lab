$ErrorActionPreference = "Stop"
$project = "cp46-check-" + [guid]::NewGuid().ToString("N")
$flags = @("compose", "--progress", "quiet", "-p", $project, "--profile", "*", "-f", "compose.yaml", "-f", "tests/cp4/actions-test.yaml")
Push-Location (Join-Path $PSScriptRoot "../..")
try {
    docker @flags up --no-build --wait --wait-timeout 100 -d postgres mcp-actions
    if ($LASTEXITCODE) { throw "Cannot start temporary CP4 stack" }

    $sql = "INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd) VALUES ('C-42','CP4 test','Test','sme','active',100000000)"
    docker @flags exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres -d capstone -c $sql
    if ($LASTEXITCODE) { throw "Cannot create test fixture" }

    Get-Content -Raw -Encoding UTF8 tests/cp4/verify_actions.py | docker @flags exec -T mcp-actions python -
    if ($LASTEXITCODE) { throw "MCP Actions checks failed" }
} finally {
    docker @flags down
    if ($LASTEXITCODE) { throw "Cannot clean up temporary project $project" }
    Pop-Location
}
