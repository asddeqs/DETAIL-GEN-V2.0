# Standard Schema evaluation only; never calls a production executor.
param([Parameter(Mandatory=$true)][string]$SchemaPath,
      [Parameter(Mandatory=$true)][string]$CasesPath)
$ErrorActionPreference='Stop'
$cases=Get-Content -LiteralPath $CasesPath -Raw -Encoding utf8|ConvertFrom-Json
$results=@(foreach($case in $cases){
    $errors=@()
    $valid=Test-Json -Json ($case.data|ConvertTo-Json -Depth 80 -Compress) -SchemaFile $SchemaPath -ErrorAction SilentlyContinue -ErrorVariable errors
    [ordered]@{case=$case.name;expected=$case.expected;actual=[bool]$valid;
        passed=([bool]$valid -eq [bool]$case.expected);errors=@($errors|ForEach-Object {$_.ToString()})}
})
[ordered]@{entry='PowerShell Test-Json -SchemaFile';powershell=$PSVersionTable.PSVersion.ToString();
    cases=$results;passed=@($results|Where-Object {$_.passed}).Count;total=$results.Count}|ConvertTo-Json -Depth 10
if(@($results|Where-Object {-not $_.passed}).Count){exit 1}
