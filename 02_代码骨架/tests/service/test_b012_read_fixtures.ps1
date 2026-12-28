# Synthetic helper tests only. They do not create historical M02 Fixtures.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$ResultsRoot)
$ErrorActionPreference='Stop'
$workspace=(Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$source=Join-Path $workspace '02_代码骨架/tools/b012_read_fixtures.ps1'
$resultRoot=[IO.Path]::GetFullPath($ResultsRoot)
if(Test-Path -LiteralPath $resultRoot){throw 'NEW_TEST_RESULT_DIRECTORY_REQUIRED'}
[void][IO.Directory]::CreateDirectory($resultRoot)
$tokens=$null; $parseErrors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$parseErrors)
$functionAst=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Record-Bytes'},$true)
if(-not $functionAst){throw 'SOURCE_FUNCTION_MISSING'}
# Define only the exact-match helper in an isolated synthetic test scope.
# The source script, admin guard and its seven production pins are not changed.
. ([scriptblock]::Create($functionAst.Extent.Text))
$cases=[Collections.Generic.List[object]]::new()
function Test-Case([string]$Name,[scriptblock]$Body){
    try { & $Body; $cases.Add(@{name=$Name;status='PASS'}) }
    catch { $cases.Add(@{name=$Name;status='FAIL';error=$_.Exception.Message}) }
}
function Need([bool]$Condition,[string]$Message){if(-not $Condition){throw $Message}}
$raw=[Text.Encoding]::UTF8.GetBytes('{"synthetic_unit_test_only":true}')
$h=[Security.Cryptography.SHA256]::Create()
try{$expected=[BitConverter]::ToString($h.ComputeHash($raw)).Replace('-','').ToLowerInvariant()}finally{$h.Dispose()}

Test-Case 'source_parses' { Need ($parseErrors.Count -eq 0) 'Source parse errors' }
Test-Case 'seven_pins_equal_B011' {
    $ledger=Get-Content -LiteralPath (Join-Path $workspace '03_交付产物/B01_1_M02/exact_dependency_ledger.json') -Raw | ConvertFrom-Json
    $missing=@($ledger|Where-Object {$_.status -eq 'MISSING_EXACT_REVIEW_ISOLATED'})
    Need ($missing.Count -eq 7) 'Unexpected history pin count'
    $text=[IO.File]::ReadAllText($source)
    foreach($entry in $missing){Need ($text.Contains("'"+$entry.file+"' = '"+$entry.expected_sha256+"'")) 'Authority pin drift'}
}
Test-Case 'no_security_mutation_commands' {
    $commands=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.CommandAst]},$true)|ForEach-Object {$_.GetCommandName()})
    foreach($name in @('Set-Acl','takeown','icacls','Set-ExecutionPolicy','Set-ItemProperty','Remove-Item','Move-Item','Rename-Item')){
        Need ($commands -notcontains $name) ('Forbidden command: '+$name)
    }
    $methods=@($ast.FindAll({param($n) $n -is [Management.Automation.Language.InvokeMemberExpressionAst]},$true)|ForEach-Object {$_.Member.Value})
    foreach($name in @('SetAccessControl','SetOwner','SetSecurityDescriptorSddlForm','AdjustTokenPrivileges','AddAccessRule')){
        Need ($methods -notcontains $name) ('Forbidden method: '+$name)
    }
}
Test-Case 'exact_bytes_copy_and_json_parse' {
    $targets=[ordered]@{'fixtures/unit-test.json'=$expected};$output=Join-Path $resultRoot 'exact-case'
    $foundFiles=[Collections.Generic.List[object]]::new()
    Record-Bytes $raw 'SYNTHETIC_UNIT_TEST_NOT_HISTORY' ''
    $path=Join-Path $output 'exact/fixtures/unit-test.json'
    Need ((Get-FileHash -LiteralPath $path).Hash.ToLowerInvariant() -eq $expected) 'Copied bytes differ'
    Need ($foundFiles.Count -eq 1 -and $foundFiles[0].json_parse -eq 'PASS') 'Missing exact observation'
}
Test-Case 'wrong_sha_does_not_copy' {
    $targets=[ordered]@{'fixtures/unit-test.json'=$expected};$output=Join-Path $resultRoot 'wrong-sha-case'
    $foundFiles=[Collections.Generic.List[object]]::new()
    Record-Bytes ([Text.Encoding]::UTF8.GetBytes('{"changed":true}')) 'SYNTHETIC_UNIT_TEST_NOT_HISTORY' ''
    Need (-not (Test-Path -LiteralPath $output)) 'Mismatched file copied'
    Need ($foundFiles.Count -eq 0) 'Mismatched file reported as recovered'
}
Test-Case 'existing_wrong_bytes_are_never_overwritten' {
    $targets=[ordered]@{'fixtures/unit-test.json'=$expected};$output=Join-Path $resultRoot 'no-overwrite-case'
    $foundFiles=[Collections.Generic.List[object]]::new()
    $path=Join-Path $output 'exact/fixtures/unit-test.json';[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
    [IO.File]::WriteAllText($path,'protected')
    $blocked=$false
    try{Record-Bytes $raw 'SYNTHETIC_UNIT_TEST_NOT_HISTORY' ''}catch{ $blocked=$_.Exception.Message.Contains('RESTORED_SHA_MISMATCH') }
    Need $blocked 'Existing different bytes not blocked'
    Need ([IO.File]::ReadAllText($path) -eq 'protected') 'Existing data changed'
}
Test-Case 'invalid_json_is_not_copied' {
    $invalid=[Text.Encoding]::UTF8.GetBytes('{not-json}')
    $h=[Security.Cryptography.SHA256]::Create();try{$digest=[BitConverter]::ToString($h.ComputeHash($invalid)).Replace('-','').ToLowerInvariant()}finally{$h.Dispose()}
    $targets=[ordered]@{'fixtures/unit-test.json'=$digest};$output=Join-Path $resultRoot 'invalid-json-case'
    $foundFiles=[Collections.Generic.List[object]]::new();$blocked=$false
    try{Record-Bytes $invalid 'SYNTHETIC_UNIT_TEST_NOT_HISTORY' ''}catch{$blocked=$true}
    Need $blocked 'Invalid JSON accepted';Need (-not (Test-Path -LiteralPath $output)) 'Invalid JSON copied'
}
Test-Case 'output_escape_is_blocked' {
    $targets=[ordered]@{'../../escape.json'=$expected};$output=Join-Path $resultRoot 'escape-case'
    $foundFiles=[Collections.Generic.List[object]]::new();$blocked=$false
    try{Record-Bytes $raw 'SYNTHETIC_UNIT_TEST_NOT_HISTORY' ''}catch{$blocked=$_.Exception.Message.Contains('OUTPUT_ESCAPE')}
    Need $blocked 'Output escape accepted';Need (-not (Test-Path -LiteralPath (Join-Path $resultRoot 'escape.json'))) 'Escaped file created'
}
Test-Case 'non_admin_full_script_rejected_before_source_read' {
    $identity=[Security.Principal.WindowsIdentity]::GetCurrent();$principal=[Security.Principal.WindowsPrincipal]::new($identity)
    Need (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'Run helper tests in normal user session'
    $shell=[Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
    $destination=Join-Path $resultRoot 'non-admin-case'
    $message=(& $shell -NoProfile -File $source -SourceRoot $resultRoot -OutputRoot $destination 2>&1 | Out-String)
    Need ($LASTEXITCODE -ne 0 -and $message.Contains('ADMINISTRATOR_READ_SESSION_REQUIRED')) 'Admin guard did not reject'
    Need (-not (Test-Path -LiteralPath $destination)) 'Output created before admin guard'
}
$summary=[ordered]@{test_kind='SYNTHETIC_HELPER_TESTS_NOT_FIXTURE_RECOVERY';total=$cases.Count;
    passed=@($cases|Where-Object {$_.status -eq 'PASS'}).Count;failed=@($cases|Where-Object {$_.status -eq 'FAIL'}).Count;
    cases=@($cases.ToArray());script_sha256=(Get-FileHash -LiteralPath $source).Hash.ToLowerInvariant()}
$summary|ConvertTo-Json -Depth 8|Set-Content -LiteralPath (Join-Path $resultRoot 'result.json') -Encoding utf8
$summary|ConvertTo-Json -Depth 8
if($summary.failed -gt 0){exit 1}
