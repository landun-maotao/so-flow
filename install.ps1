# Sync repo files to ~/.claude — run from repo root
param(
    [switch]$Force
)

$Repo = $PSScriptRoot
$ClaudeDir = "$env:USERPROFILE\.claude"

$Files = @(
    @{Src = ".claude\commands\so.md"; DstRel = "commands\so.md"}
    @{Src = ".claude\scripts\cursor-agent\run.py"; DstRel = "scripts\cursor-agent\run.py"}
    @{Src = ".claude\scripts\cursor-agent\_builder.py"; DstRel = "scripts\cursor-agent\_builder.py"}
    @{Src = ".claude\scripts\cursor-agent\_executor.py"; DstRel = "scripts\cursor-agent\_executor.py"}
    @{Src = "hooks\agent-gatekeeper.py"; DstRel = "hooks\agent-gatekeeper.py"}
)

$Copied = 0
$Skipped = 0

foreach ($f in $Files) {
    $srcAbs = Join-Path $Repo $f.Src
    $dstAbs = Join-Path $ClaudeDir $f.DstRel

    if ((Test-Path $dstAbs) -and -not $Force) {
        Write-Host "  skip $($f.DstRel) (exists, use -Force to overwrite)"
        $Skipped++
        continue
    }

    $dstDir = Split-Path -Parent $dstAbs
    if (-not (Test-Path $dstDir)) {
        New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
    }
    Copy-Item -Path $srcAbs -Destination $dstAbs
    Write-Host "  copy $($f.DstRel)"
    $Copied++
}

Write-Host "Done: $Copied copied, $Skipped skipped"
