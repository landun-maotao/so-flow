# Pull ~/.claude changes back to repo — run after testing in global
param(
    [switch]$Force
)

$Repo = $PSScriptRoot
$ClaudeDir = "$env:USERPROFILE\.claude"

$Files = @(
    @{Dest = ".claude\commands\so.md"; SrcRel = "commands\so.md"}
    @{Dest = ".claude\scripts\cursor-agent\run.py"; SrcRel = "scripts\cursor-agent\run.py"}
    @{Dest = ".claude\scripts\cursor-agent\_builder.py"; SrcRel = "scripts\cursor-agent\_builder.py"}
    @{Dest = ".claude\scripts\cursor-agent\_executor.py"; SrcRel = "scripts\cursor-agent\_executor.py"}
    @{Dest = "hooks\agent-gatekeeper.py"; SrcRel = "hooks\agent-gatekeeper.py"}
)

$Copied = 0
$Skipped = 0

foreach ($f in $Files) {
    $srcAbs = Join-Path $ClaudeDir $f.SrcRel
    $dstAbs = Join-Path $Repo $f.Dest

    if (-not (Test-Path $srcAbs)) {
        Write-Host "  skip $($f.SrcRel) (not found in global)"
        $Skipped++
        continue
    }

    if ((Test-Path $dstAbs) -and -not $Force) {
        Write-Host "  skip $($f.Dest) (exists in repo, use -Force to overwrite)"
        $Skipped++
        continue
    }

    $dstDir = Split-Path -Parent $dstAbs
    if (-not (Test-Path $dstDir)) {
        New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
    }
    Copy-Item -Path $srcAbs -Destination $dstAbs
    Write-Host "  pull $($f.Dest) ← $($f.SrcRel)"
    $Copied++
}

Write-Host "Done: $Copied pulled, $Skipped skipped"
