<#
Orchestra inboxes: durable JSON work queues, one per role and project.

  -Inbox planner         <Root>\<Project>\planner-inbox.json         ids P-nnn   (orchestrator adds, planner works)
  -Inbox lead            <Root>\<Project>\lead-inbox.json            ids L-nnn   (orchestrator adds, lead works)
  -Inbox troubleshooter  <Root>\<Project>\troubleshooter-inbox.json  ids X-nnn   (orchestrator adds, troubleshooter works)
  -Inbox escalation      <Root>\<Project>\escalation-inbox.json      ids E-nnn   (orchestrator adds, escalation session starts and dones)

File: { "next_id": <n>, "items": [ ... ] }
Item: id, type, title, words, words_at, want, urgent, created, status (open|in_progress|done), note, updated, supersedes

Types:  planner         DIRECTIVE REVIEW ASK LOG
        lead            NEW PLAN PAUSE RESUME APPROVAL STUCK DIRECTIVE ASK
        troubleshooter  INVESTIGATE ASK
        escalation      ESCALATE HEALTHCHECK ASK

Commands (same for every inbox):
  add       -Type .. -Title .. [-Want ..] [-Words ..] [-WordsAt ..] [-Urgent] [-Supersedes L-003[,L-004]]   (orchestrator)
            prints the new id. -Supersedes closes the named items with "superseded by <new id>".
            APPROVAL needs -Words (the user's exact words); -WordsAt defaults to now.
  next      the item to work on now: urgent first, then in progress, then oldest. Prints a
            "PAUSE OPEN: ..." line first for each open PAUSE (PAUSE items are a state, never "next").
  paused    open PAUSE items, or "none"
  list      one line per item [-Status open|in_progress|done] [-Older <minutes>]
  stale     open or in-progress items not updated for -Older minutes (default 60); PAUSE excluded
  show      -Id L-008      full item as JSON
  start     -Id .. [-Note "done so far; next step"]                                       (worker of the inbox)
  done      -Id .. -Note "<story #n | comment #n | PR #n | Q-nnn | T-nnn | superseded by L-nnn | declined: why | done: result | PLAN note ...>"
            warns (but still saves) when the note starts with none of these
  unrelayed done items the orchestrator hasn't told the user about yet
  relayed   -Id ..   removes a done item once it's been relayed to the user               (orchestrator)

Every command that writes takes <file>.lock (exclusive create), retries for about 5 s,
takes over a lock older than 60 s, and releases it in finally.
-Project is required (or set $env:ORCHESTRA_PROJECT). <Root> defaults to $env:ORCHESTRA_DIR\projects, else ~\Documents\orchestra\projects.
Windows PowerShell 5.1. Files are UTF-8 without a BOM.
#>
param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet('add', 'next', 'paused', 'list', 'stale', 'show', 'start', 'done', 'unrelayed', 'relayed')]
    [string]$Command,
    [Parameter(Mandatory = $true)]
    [ValidateSet('planner', 'lead', 'troubleshooter', 'escalation')]
    [string]$Inbox,
    [string]$Project = $env:ORCHESTRA_PROJECT,
    [string]$Root = (Join-Path $(if ($env:ORCHESTRA_DIR) { $env:ORCHESTRA_DIR } else { Join-Path $HOME 'Documents\orchestra' }) 'projects'),
    [string]$Id,
    [ValidateSet('DIRECTIVE', 'REVIEW', 'ASK', 'LOG', 'NEW', 'PLAN', 'PAUSE', 'RESUME', 'APPROVAL', 'STUCK', 'INVESTIGATE', 'ESCALATE', 'HEALTHCHECK', '')]
    [string]$Type = '',
    [string]$Title,
    [string]$Words = '',
    [string]$WordsAt = '',
    [string]$Want = '',
    [switch]$Urgent,
    [string[]]$Supersedes = @(),
    [string]$Note = '',
    [ValidateSet('open', 'in_progress', 'done', '')]
    [string]$Status = '',
    [int]$Older = 0
)

$ErrorActionPreference = 'Stop'

if (-not $Project) { throw 'Project slug required: pass -Project <slug> or set $env:ORCHESTRA_PROJECT.' }

$cfg = @{
    planner        = @{ file = 'planner-inbox.json'; prefix = 'P'; types = @('DIRECTIVE', 'REVIEW', 'ASK', 'LOG') }
    lead           = @{ file = 'lead-inbox.json'; prefix = 'L'; types = @('NEW', 'PLAN', 'PAUSE', 'RESUME', 'APPROVAL', 'STUCK', 'DIRECTIVE', 'ASK') }
    troubleshooter = @{ file = 'troubleshooter-inbox.json'; prefix = 'X'; types = @('INVESTIGATE', 'ASK') }
    escalation     = @{ file = 'escalation-inbox.json'; prefix = 'E'; types = @('ESCALATE', 'HEALTHCHECK', 'ASK') }
}[$Inbox]

$dir = Join-Path $Root $Project
$path = Join-Path $dir $cfg.file
$lockPath = "$path.lock"
$utf8 = New-Object System.Text.UTF8Encoding $false
$timeFormat = 'yyyy-MM-dd HH:mm'

# Accepted starts of a done note. The last one is for the planner's PLAN notes.
$donePattern = '^(stor(y|ies) #\d+|comment #\d+|PR #\d+|Q-\d+|T-\d+|superseded by [PLXE]-\d+|declined: \S|done: \S|PLAN note)'

function Load {
    if (-not (Test-Path $path)) { return [pscustomobject]@{ next_id = 1; items = @() } }
    $text = $null
    for ($i = 0; $i -lt 20; $i++) {
        try { $text = [IO.File]::ReadAllText($path, $utf8); break }
        catch [IO.IOException] { Start-Sleep -Milliseconds 100 }
    }
    if ($null -eq $text) { throw "Can't read $path (still in use after 2 s)" }
    $d = $text | ConvertFrom-Json
    $d.items = @($d.items | Where-Object { $_ })
    return $d
}

function Save($d) {
    $obj = [ordered]@{ next_id = $d.next_id; items = @($d.items) }
    $json = ConvertTo-Json -InputObject $obj -Depth 6
    $tmp = "$path.tmp"
    [IO.File]::WriteAllText($tmp, $json, $utf8)
    for ($i = 0; ; $i++) {
        try {
            if (Test-Path $path) { [IO.File]::Replace($tmp, $path, [NullString]::Value) }
            else { [IO.File]::Move($tmp, $path) }
            return
        }
        catch [IO.IOException] {
            # A reader has the file open for a moment.
            if ($i -ge 20) { throw }
            Start-Sleep -Milliseconds 100
        }
    }
}

function Lock-Inbox {
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
    $deadline = (Get-Date).AddSeconds(5)
    while ($true) {
        try {
            $fs = [IO.File]::Open($lockPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            $stamp = $utf8.GetBytes("pid $PID $((Get-Date).ToString('s'))")
            $fs.Write($stamp, 0, $stamp.Length); $fs.Flush()
            return $fs
        }
        catch [IO.IOException] {
            # Held, or left behind by a writer that died. A lock older than 60 s is stale: take it over.
            # A live holder keeps the file open with FileShare.None, so the delete fails and we keep waiting.
            try {
                $age = ((Get-Date) - (Get-Item -LiteralPath $lockPath -Force).LastWriteTime).TotalSeconds
                if ($age -gt 60) { [IO.File]::Delete($lockPath); continue }
            }
            catch { }
            if ((Get-Date) -gt $deadline) { throw "$($cfg.file) is locked ($lockPath); try again. A lock older than 60 s is taken over." }
            Start-Sleep -Milliseconds (50 + (Get-Random -Maximum 100))
        }
    }
}

function Unlock-Inbox($fs) {
    if ($fs) { $fs.Dispose() }
    try { [IO.File]::Delete($lockPath) } catch { }
}

# Load, change and save under the lock. $Body gets the data and returns what to print.
function Edit-Inbox([scriptblock]$Body) {
    $fs = Lock-Inbox
    try {
        $d = Load
        $out = & $Body $d
        Save $d
        $out
    }
    finally { Unlock-Inbox $fs }
}

function Find($d, $id) {
    if (-not $id) { throw '-Id is required' }
    $it = @($d.items | Where-Object { $_.id -eq $id })
    if ($it.Count -eq 0) { throw "No item $id in $path" }
    return $it[0]
}

function Num($it) { [int]($it.id -replace '\D', '') }

function Now { (Get-Date).ToString($timeFormat) }

function AgeMinutes($it) {
    $t = [datetime]::MinValue
    if (-not [datetime]::TryParseExact([string]$it.updated, $timeFormat, $null, 'None', [ref]$t)) { return 0 }
    [int][math]::Floor(((Get-Date) - $t).TotalMinutes)
}

function Line($it, [switch]$Age) {
    $u = ''; if ($it.urgent) { $u = ' URGENT' }
    $s = ''; if ($it.supersedes) { $s = " (supersedes $($it.supersedes))" }
    $n = ''; if ($it.note) { $n = " - $($it.note)" }
    $a = ''; if ($Age) { $a = " (updated $($it.updated), $(AgeMinutes $it) min ago)" }
    "$($it.id)$u $($it.type) [$($it.status)] $($it.title)$s$n$a"
}

function OpenPauses($d) {
    @($d.items | Where-Object { $_.type -eq 'PAUSE' -and $_.status -ne 'done' } | Sort-Object @{ e = { Num $_ } })
}

function PauseLine($it) {
    $n = ''; if ($it.note) { $n = " - $($it.note)" }
    "PAUSE OPEN: $($it.id) $($it.title) (since $($it.created))$n"
}

switch ($Command) {
    'add' {
        if (-not $Type) { throw '-Type is required' }
        if ($cfg.types -notcontains $Type) { throw "-Type $Type isn't valid for the $Inbox inbox. Use one of: $($cfg.types -join ', ')" }
        if (-not $Title) { throw '-Title is required' }
        if ($Type -eq 'APPROVAL' -and -not $Words) { throw "APPROVAL needs -Words: the user's exact words" }
        $sup = @($Supersedes | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        Edit-Inbox {
            param($d)
            $newId = '{0}-{1:D3}' -f $cfg.prefix, [int]$d.next_id
            $targets = @(foreach ($s in $sup) { Find $d $s })
            # (PowerShell names are case-insensitive: don't reuse a parameter's name for a local here.)
            $at = ''
            if ($Words) { if ($WordsAt) { $at = $WordsAt } else { $at = (Now) } }
            $closed = @()
            foreach ($t in $targets) {
                if ($t.status -eq 'done') { Write-Warning "$($t.id) is already done ($($t.note)); left as it is"; continue }
                $t.status = 'done'; $t.note = "superseded by $newId"; $t.updated = (Now)
                $closed += $t.id
            }
            $item = [pscustomobject][ordered]@{
                id = $newId; type = $Type; title = $Title; words = $Words; words_at = $at; want = $Want
                urgent = [bool]$Urgent; created = (Now); status = 'open'; note = ''; updated = (Now)
                supersedes = ($closed -join ',')
            }
            $d.items = @($d.items) + $item
            $d.next_id = [int]$d.next_id + 1
            $newId
            foreach ($c in $closed) { "closed ${c}: superseded by $newId" }
        }
    }
    'next' {
        $d = Load
        foreach ($p in (OpenPauses $d)) { PauseLine $p }
        $todo = @($d.items | Where-Object { $_.status -ne 'done' -and $_.type -ne 'PAUSE' } |
            Sort-Object @{ e = { -not $_.urgent } }, @{ e = { $_.status -ne 'in_progress' } }, @{ e = { Num $_ } })
        if ($todo.Count -eq 0) { 'none'; break }
        ConvertTo-Json -InputObject $todo[0] -Depth 5
    }
    'paused' {
        $d = Load
        $p = @(OpenPauses $d)
        if ($p.Count -eq 0) { 'none'; break }
        foreach ($it in $p) { PauseLine $it }
    }
    { $_ -in 'list', 'stale' } {
        $d = Load
        $mins = $Older
        if ($Command -eq 'stale' -and $mins -le 0) { $mins = 60 }
        $sel = @($d.items | Where-Object { -not $Status -or $_.status -eq $Status })
        if ($mins -gt 0) {
            $sel = @($sel | Where-Object { $_.status -ne 'done' -and $_.type -ne 'PAUSE' -and (AgeMinutes $_) -ge $mins })
        }
        $sel = @($sel | Sort-Object @{ e = { Num $_ } })
        if ($sel.Count -eq 0) { 'none'; break }
        foreach ($it in $sel) { Line $it -Age:($mins -gt 0) }
    }
    'show' { ConvertTo-Json -InputObject (Find (Load) $Id) -Depth 5 }
    'start' {
        Edit-Inbox {
            param($d)
            $it = Find $d $Id
            if ($it.status -eq 'done') { throw "$Id is already done ($($it.note))" }
            $it.status = 'in_progress'; if ($Note) { $it.note = $Note }; $it.updated = (Now)
            Line $it
        }
    }
    'done' {
        if (-not $Note) { throw '-Note is required: name the durable result (story #n, comment #n, PR #n, Q-nnn, T-nnn, superseded by L-nnn, declined: <why>, done: <result>)' }
        if ($Note -notmatch $donePattern) {
            Write-Warning "done note should start with story #n, comment #n, PR #n, Q-nnn, T-nnn, superseded by L-nnn, declined: <why> or done: <result>. Saved anyway."
        }
        Edit-Inbox {
            param($d)
            $it = Find $d $Id
            $it.status = 'done'; $it.note = $Note; $it.updated = (Now)
            Line $it
        }
    }
    'unrelayed' {
        $d = Load
        $sel = @($d.items | Where-Object { $_.status -eq 'done' } | Sort-Object @{ e = { Num $_ } })
        if ($sel.Count -eq 0) { 'none'; break }
        foreach ($it in $sel) { Line $it }
    }
    'relayed' {
        Edit-Inbox {
            param($d)
            $it = Find $d $Id
            if ($it.status -ne 'done') { throw "$Id is $($it.status), not done; only done items can be removed" }
            $d.items = @($d.items | Where-Object { $_.id -ne $Id })
            "removed $Id"
        }
    }
}
