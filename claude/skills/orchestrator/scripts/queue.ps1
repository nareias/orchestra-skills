<#
.SYNOPSIS
  Orchestra queue helper: the questions and human tasks that the orchestrator
  and its leads share. One markdown file per item in <Root>\queue.

.EXAMPLE
  queue.ps1 new -Type question -Project storefront -Summary "Stripe Checkout or Payment Element?" `
      -Why "Blocks the checkout worker; changes PCI scope" -Priority blocking `
      -Owner local_abc123 -OwnerName lead-storefront -AskedBy worker-checkout
  queue.ps1 list                         # open items, blocking first
  queue.ps1 list -Status all -Project storefront
  queue.ps1 count                        # one-line footer for the orchestrator
  queue.ps1 set -Id Q3 -Status answered
  queue.ps1 reassign -Project storefront -Owner local_def456 -OwnerName lead-storefront

.NOTES
  Call it with: powershell -NoProfile -File $HOME/.claude/skills/orchestrator/scripts/queue.ps1 <command> [args]
  IDs are allocated with an exclusive create, so several sessions can file items at once.
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('new', 'list', 'count', 'set', 'reassign')]
    [string]$Command,
    [ValidateSet('question', 'task')]
    [string]$Type,
    [string]$Project,
    [string]$Summary,
    [string]$Why = '',
    [ValidateSet('blocking', 'normal', 'low')]
    [string]$Priority = 'normal',
    [string]$Owner = '',
    [string]$OwnerName = '',
    [string]$AskedBy = '',
    [string]$Id,
    [string]$Status,
    [string]$Root = $(if ($env:ORCHESTRA_DIR) { $env:ORCHESTRA_DIR } else { Join-Path $HOME 'Documents\orchestra' })
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$QueueDir = Join-Path $Root 'queue'
$Utf8 = New-Object System.Text.UTF8Encoding $false
$Statuses = 'open', 'answered', 'done', 'failed', 'withdrawn'

function OneLine([string]$s) { ($s -replace '\s*\r?\n\s*', ' ').Trim() }

function Normalize-Id([string]$raw) {
    if ($raw -match '^([QqTt])-?(\d+)$') { return '{0}-{1:D3}' -f $Matches[1].ToUpper(), [int]$Matches[2] }
    throw "Not a queue id: '$raw' (expected something like Q-003, Q3 or T-012)"
}

function Read-Item([string]$path) {
    $lines = [System.IO.File]::ReadAllText($path, $Utf8) -split "\r?\n"
    if ($lines[0] -ne '---') { return $null }
    $fields = [ordered]@{ path = $path }
    for ($i = 1; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -eq '---') { break }
        if ($lines[$i] -match '^([A-Za-z_]+):\s?(.*)$') { $fields[$Matches[1]] = $Matches[2].Trim() }
    }
    [pscustomobject]$fields
}

function Get-Items {
    if (-not (Test-Path $QueueDir)) { return @() }
    @(Get-ChildItem -Path $QueueDir -Filter '*.md' | ForEach-Object { Read-Item $_.FullName } | Where-Object { $_ })
}

function Get-Rank([string]$priority) {
    switch ($priority) { 'blocking' { 0 } 'low' { 2 } default { 1 } }
}

function New-QueueItem {
    if (-not $Type -or -not $Project -or -not $Summary) { throw 'new needs -Type, -Project and -Summary' }
    $prefix = if ($Type -eq 'question') { 'Q' } else { 'T' }
    New-Item -ItemType Directory -Force $QueueDir | Out-Null

    $max = 0
    Get-ChildItem -Path $QueueDir -Filter "$prefix-*.md" | ForEach-Object {
        if ($_.BaseName -match "^$prefix-(\d+)$" -and [int]$Matches[1] -gt $max) { $max = [int]$Matches[1] }
    }

    $now = Get-Date -Format 'yyyy-MM-dd HH:mm'
    if ($Type -eq 'question') {
        $sections = @"
## Question
_TODO: the exact question, phrased so the user can answer it without other context._

## Context
_TODO: why it matters, what is blocked, what was already tried or ruled out, relevant files/branches/links._

## Options
_TODO: numbered options with trade-offs; mark one "(recommended)". Delete this section if the question is open-ended._

## Answer

## Follow-up log
"@
    } else {
        $sections = @"
## Task
_TODO: what the user needs to do, in one or two sentences._

## Why it's needed
_TODO: what this unblocks or verifies._

## Steps
_TODO: numbered steps, including where to find things (URLs, commands, branches)._

## How to verify
_TODO: what "done" looks like and what the user should report back if it fails._

## Sign-off

## Follow-up log
"@
    }

    for ($n = $max + 1; ; $n++) {
        $newId = '{0}-{1:D3}' -f $prefix, $n
        $path = Join-Path $QueueDir "$newId.md"
        $body = @"
---
id: $newId
type: $Type
status: open
priority: $Priority
project: $(OneLine $Project)
summary: $(OneLine $Summary)
why: $(OneLine $Why)
owner: $(OneLine $Owner)
owner_name: $(OneLine $OwnerName)
asked_by: $(OneLine $AskedBy)
created: $now
resolved:
---

$sections
"@
        try {
            $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write)
        } catch [System.IO.IOException] {
            continue  # another session took this id first
        }
        try {
            $bytes = $Utf8.GetBytes(($body -replace "\r\n", "`n"))
            $stream.Write($bytes, 0, $bytes.Length)
        } finally {
            $stream.Dispose()
        }
        return "$newId $path"
    }
}

function Show-List {
    $items = Get-Items
    if (-not $Status) { $items = @($items | Where-Object { $_.status -eq 'open' }) }
    elseif ($Status -ne 'all') { $items = @($items | Where-Object { $_.status -eq $Status }) }
    if ($Project) { $items = @($items | Where-Object { $_.project -eq $Project }) }
    if ($Type) { $items = @($items | Where-Object { $_.type -eq $Type }) }
    if ($items.Count -eq 0) { return 'No matching items.' }

    $items | Sort-Object @{ e = { Get-Rank $_.priority } }, @{ e = { $_.created } }, @{ e = { $_.id } } | ForEach-Object {
        $tags = @()
        if ($_.priority -ne 'normal') { $tags += $_.priority }
        if ($_.status -ne 'open') { $tags += $_.status }
        $tagText = if ($tags) { ' [' + ($tags -join ', ') + ']' } else { '' }
        '{0}{1} - {2} - {3}' -f $_.id, $tagText, $_.project, $_.summary
        if ($_.why) { '    ' + $_.why }
    }
}

function Show-Count {
    $open = @(Get-Items | Where-Object { $_.status -eq 'open' })
    if ($open.Count -eq 0) { return 'Queue: nothing waiting on you' }
    $q = @($open | Where-Object { $_.type -eq 'question' }).Count
    $t = @($open | Where-Object { $_.type -eq 'task' }).Count
    $b = @($open | Where-Object { $_.priority -eq 'blocking' }).Count
    $line = 'Queue: {0} question{1} | {2} task{3}' -f $q, $(if ($q -eq 1) { '' } else { 's' }), $t, $(if ($t -eq 1) { '' } else { 's' })
    if ($b) { $line += " ($b blocking)" }
    $line
}

function Set-ItemStatus {
    if (-not $Id -or -not $Status) { throw 'set needs -Id and -Status' }
    if ($Statuses -notcontains $Status) { throw "Status must be one of: $($Statuses -join ', ')" }
    $itemId = Normalize-Id $Id
    $path = Join-Path $QueueDir "$itemId.md"
    if (-not (Test-Path $path)) { throw "No queue item $itemId at $path" }

    $text = [System.IO.File]::ReadAllText($path, $Utf8)
    $end = $text.IndexOf("`n---", 3)
    if (-not $text.StartsWith('---') -or $end -lt 0) { throw "$itemId has no frontmatter block" }
    $front = $text.Substring(0, $end)
    $stamp = if ($Status -eq 'open') { '' } else { Get-Date -Format 'yyyy-MM-dd HH:mm' }
    $front = $front -replace '(?m)^status:[^\r\n]*', "status: $Status"
    $front = $front -replace '(?m)^resolved:[^\r\n]*', "resolved: $stamp"
    [System.IO.File]::WriteAllText($path, $front + $text.Substring($end), $Utf8)
    "$itemId -> $Status"
}

# Points every open item of a project at a new owner, e.g. when a project moves to a new lead.
function Set-ProjectOwner {
    if (-not $Project -or -not $Owner) { throw 'reassign needs -Project and -Owner (and usually -OwnerName)' }
    $changed = @()
    foreach ($it in (Get-Items | Where-Object { $_.status -eq 'open' -and $_.project -eq $Project })) {
        $text = [System.IO.File]::ReadAllText($it.path, $Utf8)
        $end = $text.IndexOf("`n---", 3)
        if ($end -lt 0) { continue }
        $front = $text.Substring(0, $end)
        $front = $front -replace '(?m)^owner:[^\r\n]*', "owner: $(OneLine $Owner)"
        $front = $front -replace '(?m)^owner_name:[^\r\n]*', "owner_name: $(OneLine $OwnerName)"
        [System.IO.File]::WriteAllText($it.path, $front + $text.Substring($end), $Utf8)
        $changed += $it.id
    }
    if ($changed) { "Reassigned to $OwnerName ($Owner): $($changed -join ', ')" } else { "No open items for $Project." }
}

switch ($Command) {
    'new' { New-QueueItem }
    'list' { Show-List }
    'count' { Show-Count }
    'set' { Set-ItemStatus }
    'reassign' { Set-ProjectOwner }
}
