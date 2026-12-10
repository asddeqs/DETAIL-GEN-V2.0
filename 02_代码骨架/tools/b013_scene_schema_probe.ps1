# Invokes the existing PowerShell Schema implementation; no new validator rules.
param([Parameter(Mandatory=$true)][string]$SchemaPath,
      [Parameter(Mandatory=$true)][string]$InputPath)
$ErrorActionPreference='Stop'
$payload=Get-Content -LiteralPath $InputPath -Raw -Encoding utf8|ConvertFrom-Json
$nativeErrors=@()
$valid=Test-Json -Json ($payload.scene_binding|ConvertTo-Json -Depth 30) -SchemaFile $SchemaPath -ErrorAction SilentlyContinue -ErrorVariable nativeErrors
[ordered]@{valid=[bool]$valid;entry='PowerShell Test-Json -SchemaFile';
    errors=@($nativeErrors|ForEach-Object {$_.ToString()});powershell=$PSVersionTable.PSVersion.ToString()}|ConvertTo-Json -Depth 8
