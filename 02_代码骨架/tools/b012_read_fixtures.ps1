# Read-only source search. Writes only to a NEW caller-selected output directory.
# No ACL, owner, security-policy, service, registry or source changes.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$SourceRoot,
    [Parameter(Mandatory=$true)][string]$OutputRoot
)
$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'ADMINISTRATOR_READ_SESSION_REQUIRED; no security changes attempted'
}
$source = (Get-Item -LiteralPath $SourceRoot -Force).FullName
if ((Get-Item -LiteralPath $source -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'SOURCE_ROOT_REPARSE_POINT'
}
$output = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path -LiteralPath $output) { throw 'NEW_OUTPUT_DIRECTORY_REQUIRED' }
if ($output.StartsWith($source.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'OUTPUT_MUST_BE_OUTSIDE_SOURCE'
}
# Establish source readability before creating any output.
$initial = @(Get-ChildItem -LiteralPath $source -Force)
$targets = [ordered]@{
    'fixtures/binding.json' = '971daabf7774994f9b02b147f2ff984fd9deb84571e99e68441dcae9fa706e1d'
    'fixtures/input.json' = '4153b7a992af5986a88b3320ba0ecbecd425933a9eaa313abbdd613918f06777'
    'fixtures/manifest.json' = 'ff326d17bb196799fa6115e636aa9cdd1769cc992827b42437a2f1e072cd3d05'
    'fixtures/requests/projection.json' = 'ff1083cba68f197dbf6fd90aae0367834b7cd04cab7a626d67e680abc2230b77'
    'fixtures/reviews/semantic_review.json' = '39ca147c0139cd893bed9e2ec9dca2c8f3d3c067649c4d732dc97d0f582d73d6'
    'fixtures/task_data.json' = '14cc5ca5e6526daa5c2b41275e80dc1ba3f0c166936543541dcfa17f8efe028e'
    'fixtures/text_mapping.json' = '6f717b365ba66a19e1f6a21be58f7d52520b5d825dc689a7b1cc72e11200b4a1'
}
$names = @($targets.Keys | ForEach-Object { [IO.Path]::GetFileName($_) })
$foundFiles = [Collections.Generic.List[object]]::new()
$errors = [Collections.Generic.List[object]]::new()
$directories = [Collections.Generic.Stack[string]]::new()
$directories.Push($source)
$counts = @{ directories=0; candidates=0; archives=0; archive_candidates=0; skipped_reparse=0 }
[void][IO.Directory]::CreateDirectory($output)

function Record-Bytes([byte[]]$Bytes, [string]$Origin, [string]$Member) {
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { $hash = [BitConverter]::ToString($hasher.ComputeHash($Bytes)).Replace('-','').ToLowerInvariant() }
    finally { $hasher.Dispose() }
    foreach ($target in $targets.Keys) {
        if ($hash -ne $targets[$target]) { continue }
        # Parse only exact-authority bytes, never arbitrary personal JSON.
        $text = [Text.Encoding]::UTF8.GetString($Bytes).TrimStart([char]0xfeff)
        $null = ConvertFrom-Json -InputObject $text
        $destination = [IO.Path]::GetFullPath((Join-Path $output ('exact/' + $target)))
        if (-not $destination.StartsWith($output.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'OUTPUT_ESCAPE'
        }
        if (-not [IO.File]::Exists($destination)) {
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
            $stream = [IO.File]::Open($destination, [IO.FileMode]::CreateNew)
            try { $stream.Write($Bytes,0,$Bytes.Length) } finally { $stream.Dispose() }
        }
        $after = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($after -ne $hash) { throw 'RESTORED_SHA_MISMATCH' }
        $foundFiles.Add([ordered]@{target=$target; source=$Origin; member=$Member; bytes=$Bytes.Length;
            original_sha256=$hash; restored_sha256=$after; json_parse='PASS'})
    }
}

try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    while ($directories.Count -gt 0) {
        $directory = $directories.Pop()
        $counts.directories++
        try { $items = @(Get-ChildItem -LiteralPath $directory -Force -ErrorAction Stop) }
        catch { $errors.Add(@{path=$directory; error=$_.Exception.Message}); continue }
        foreach ($item in $items) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                $counts.skipped_reparse++; continue
            }
            if ($item.PSIsContainer) { $directories.Push($item.FullName); continue }
            try {
                if ($names -contains $item.Name -and $item.Length -le 16777216) {
                    $counts.candidates++
                    Record-Bytes ([IO.File]::ReadAllBytes($item.FullName)) $item.FullName ''
                } elseif ($item.Extension -ieq '.zip') {
                    $counts.archives++
                    $zip = [IO.Compression.ZipFile]::OpenRead($item.FullName)
                    try {
                        foreach ($entry in $zip.Entries) {
                            $leaf = [IO.Path]::GetFileName($entry.FullName.Replace('/','\'))
                            if ($names -notcontains $leaf -or $entry.Length -gt 16777216) { continue }
                            $counts.archive_candidates++
                            $entryStream = $entry.Open(); $memory = [IO.MemoryStream]::new()
                            try { $entryStream.CopyTo($memory); Record-Bytes ($memory.ToArray()) $item.FullName $entry.FullName }
                            finally { $entryStream.Dispose(); $memory.Dispose() }
                        }
                    } finally { $zip.Dispose() }
                }
            } catch { $errors.Add(@{path=$item.FullName; error=$_.Exception.Message}) }
        }
    }
} finally {
    $result = [ordered]@{source_root=$source; counts=$counts; matches=@($foundFiles.ToArray());
        errors=@($errors.ToArray()); recovered_count=@($foundFiles | Select-Object -ExpandProperty target -Unique).Count;
        acl_changed=$false; owner_changed=$false; security_settings_changed=$false;
        production_authorized=$false; native_execution=$false}
    $json = $result | ConvertTo-Json -Depth 12
    $resultBytes = [Text.UTF8Encoding]::new($false).GetBytes($json)
    $resultStream = [IO.File]::Open((Join-Path $output 'read-result.json'), [IO.FileMode]::CreateNew)
    try { $resultStream.Write($resultBytes,0,$resultBytes.Length) } finally { $resultStream.Dispose() }
}
