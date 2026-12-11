# Standalone native helper probes, not M02 applicability or PRD approval.
param([Parameter(Mandatory=$true)][string]$CommonPath,
      [Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference='Stop'
$expected='e2d9c30c6538bb4f09a58347a9242537d5a90ab5b2029fefbc7b69b613d2ef06'
if((Get-FileHash -LiteralPath $CommonPath).Hash.ToLowerInvariant() -ne $expected){throw 'PRDPREFILL_SOURCE_SHA_MISMATCH'}
if(Test-Path -LiteralPath $OutputPath){throw 'NEW_OUTPUT_REQUIRED'}
. $CommonPath
$cases=[Collections.Generic.List[object]]::new()
$text='GENERATED_TEST_ONLY_B014_HASH_PROBE'
$hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($text)))
$cases.Add(@{case='native_hash_matches_utf8_sha256';passed=((Get-PrdHash $text) -ceq $hash)})
$cases.Add(@{case='missing_approval_rejected';passed=(-not (Test-PrdApproval $null $hash))})
$cases.Add(@{case='wrong_hash_approval_rejected';passed=(-not (Test-PrdApproval @{decision='APPROVED';value_sha256='INTENTIONALLY_WRONG'} $hash))})
$missing=Join-Path ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($OutputPath))) 'not-created-material'
$cases.Add(@{case='missing_material_rejected';passed=(-not (Test-PrdMaterialSources @(@{kind='material';locator=$missing;sha256=('0'*64)})))})
$rejected=$false
try{$null=Get-PrdSections 'GENERATED_TEST_ONLY_INVALID_TEMPLATE'}catch{$rejected=$true}
$cases.Add(@{case='invalid_template_structure_rejected';passed=$rejected})
$after=(Get-FileHash -LiteralPath $CommonPath).Hash.ToLowerInvariant()
$cases.Add(@{case='native_source_unchanged';passed=($after -ceq $expected)})
$result=[ordered]@{scope='STANDALONE_NATIVE_HELPER_PROBES_ONLY';data_origin='GENERATED_TEST_ONLY';
    source_sha256=$expected;powershell=$PSVersionTable.PSVersion.ToString();cases=@($cases.ToArray());
    passed=@($cases|Where-Object {$_.passed}).Count;total=$cases.Count;
    M02_applicability='UNVERIFIED';approval_created=$false;ApprovalStore_apply_called=$false;
    TaskPlan_executed=$false;PRE_executed=$false;POST_executed=$false;model_calls=0}
$bytes=[Text.UTF8Encoding]::new($false).GetBytes(($result|ConvertTo-Json -Depth 8))
$stream=[IO.File]::Open([IO.Path]::GetFullPath($OutputPath),[IO.FileMode]::CreateNew)
try{$stream.Write($bytes,0,$bytes.Length)}finally{$stream.Dispose()}
$result|ConvertTo-Json -Depth 8
if($result.passed -ne $result.total){exit 1}
