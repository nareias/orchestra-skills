<#
Orchestra status agent files: what the user has been told, and when they last had an update.
One set per orchestra folder (one status agent per orchestrator), in <Root>\status:

  told\<yyyy-MM>.jsonl   the told log, one JSON line per entry: time, from, project, items, text.
                         Git-ignored. Only this month's and last month's files are kept.
  marker.json            { "<slug>": "yyyy-MM-dd HH:mm", ... }: the last update per project.

The status agent writes both, about its own answers: when the user asks it for an update, what it
tells them is "told", and it doesn't tell them again unless they ask for it.
Other roles read them only through this script, never with a file-reading tool: opening a file under
status\ loads status\CLAUDE.md into the reader's context.

Commands:
  told-append  -Project <slug> -Text '<what was told>' [-Items 'P-012,L-034,#56,Q-007'] [-From status]
               appends one entry, now. -TextFile <path> reads the text from a UTF-8 file instead.
               Text over 4000 characters is cut.
  told         [-Since 'yyyy-MM-dd HH:mm'] [-Project <slug>] [-Item <id>] [-Last <n>]
               entries, oldest first. -Item matches an entry's items, or its text. Prints "none" if nothing.
               Without a project it lists every project's entries.
  mark         -Project <slug> [-At 'yyyy-MM-dd HH:mm']   sets the project's last-update time (default now)
  last         -Project <slug>   prints the project's last-update time, or "none"

-Root is the orchestra folder: it defaults to $env:ORCHESTRA_DIR, else ~\Documents\orchestra.
-Project defaults to $env:ORCHESTRA_PROJECT; told-append, mark and last need one.
Windows PowerShell 5.1. Files are UTF-8 without a BOM. Run it in-process with & or with
powershell -NoProfile -File; it opens no window.
#>
param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet('told-append', 'told', 'mark', 'last')]
    [string]$Command,
    [string]$Root = $(if ($env:ORCHESTRA_DIR) { $env:ORCHESTRA_DIR } else { Join-Path $HOME 'Documents\orchestra' }),
    [string]$Project = $env:ORCHESTRA_PROJECT,
    [string]$From = 'status',
    [string]$Text = '',
    [string]$TextFile = '',
    [string[]]$Items = @(),
    [string]$Since = '',
    [string]$Item = '',
    [int]$Last = 0,
    [string]$At = ''
)

$ErrorActionPreference = 'Stop'

if ($Command -ne 'told' -and -not $Project) {
    throw 'Project slug required: pass -Project <slug> or set $env:ORCHESTRA_PROJECT.'
}

$statusDir = Join-Path $Root 'status'
$toldDir = Join-Path $statusDir 'told'
$markerPath = Join-Path $statusDir 'marker.json'
$utf8 = New-Object System.Text.UTF8Encoding $false
$timeFormat = 'yyyy-MM-dd HH:mm'
$maxText = 4000

function Now { (Get-Date).ToString($timeFormat) }

function ParseTime([string]$s) {
    if (-not $s) { return $null }
    $t = [datetime]::MinValue
    $formats = [string[]]@('yyyy-MM-dd HH:mm', 'yyyy-MM-dd HH:mm:ss', 'yyyy-MM-ddTHH:mm', 'yyyy-MM-ddTHH:mm:ss', 'yyyy-MM-dd')
    if ([datetime]::TryParseExact($s.Trim(), $formats, [Globalization.CultureInfo]::InvariantCulture, 'None', [ref]$t)) { return $t }
    return $null
}

function Read-Text([string]$p) {
    for ($i = 0; $i -lt 20; $i++) {
        try { return [IO.File]::ReadAllText($p, $utf8) }
        catch [IO.IOException] { Start-Sleep -Milliseconds 100 }
    }
    throw "Can't read $p (still in use after 2 s)"
}

function Load-Marker {
    $m = [ordered]@{}
    if (Test-Path $markerPath) {
        $o = (Read-Text $markerPath) | ConvertFrom-Json
        if ($o) { foreach ($p in $o.PSObject.Properties) { $m[$p.Name] = [string]$p.Value } }
    }
    $m
}

function Save-Marker($m) {
    if (-not (Test-Path $statusDir)) { New-Item -ItemType Directory -Force $statusDir | Out-Null }
    $json = ConvertTo-Json -InputObject ([pscustomobject]$m) -Depth 3
    $tmp = "$markerPath.tmp"
    [IO.File]::WriteAllText($tmp, $json, $utf8)
    for ($i = 0; ; $i++) {
        try {
            if (Test-Path $markerPath) { [IO.File]::Replace($tmp, $markerPath, [NullString]::Value) }
            else { [IO.File]::Move($tmp, $markerPath) }
            return
        }
        catch [IO.IOException] { if ($i -ge 20) { throw }; Start-Sleep -Milliseconds 100 }
    }
}

function Load-Told {
    if (-not (Test-Path $toldDir)) { return @() }
    $files = @(Get-ChildItem -LiteralPath $toldDir -Filter '*.jsonl' | Sort-Object Name)
    @(foreach ($f in $files) {
        (Read-Text $f.FullName) -split "\r?\n" | Where-Object { $_.Trim() } | ForEach-Object { $_ | ConvertFrom-Json }
    })
}

switch ($Command) {
    'told-append' {
        $body = $Text
        if ($TextFile) { $body = Read-Text $TextFile }
        $body = $body.Trim()
        if (-not $body) { throw '-Text (or -TextFile) is required: what the user was told' }
        if ($body.Length -gt $maxText) { $body = $body.Substring(0, $maxText) + ' [cut]' }
        $ids = @($Items | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        $entry = [pscustomobject][ordered]@{ time = (Now); from = $From; project = $Project; items = $ids; text = $body }
        if (-not (Test-Path $toldDir)) { New-Item -ItemType Directory -Force $toldDir | Out-Null }
        $file = Join-Path $toldDir ((Get-Date).ToString('yyyy-MM') + '.jsonl')
        [IO.File]::AppendAllText($file, (ConvertTo-Json -InputObject $entry -Depth 3 -Compress) + "`n", $utf8)
        # Keep this month and last month only (at least 30 days).
        $keep = @((Get-Date).ToString('yyyy-MM'), (Get-Date).AddMonths(-1).ToString('yyyy-MM'))
        Get-ChildItem -LiteralPath $toldDir -Filter '*.jsonl' |
            Where-Object { $keep -notcontains $_.BaseName } |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
        "told $($entry.time) $Project ($($ids.Count) item(s))"
    }
    'told' {
        $sel = @(Load-Told)
        if ($Since) {
            $t0 = ParseTime $Since
            if (-not $t0) { throw "-Since '$Since' isn't a time; use 'yyyy-MM-dd HH:mm'" }
            $sel = @($sel | Where-Object { $t = ParseTime ([string]$_.time); $t -and $t -ge $t0 })
        }
        if ($Project) {
            $sel = @($sel | Where-Object { -not $_.project -or $_.project -eq $Project })
        }
        if ($Item) {
            $sel = @($sel | Where-Object {
                    (@($_.items) -contains $Item) -or ([string]$_.text).IndexOf($Item, [StringComparison]::OrdinalIgnoreCase) -ge 0
                })
        }
        if ($Last -gt 0 -and $sel.Count -gt $Last) { $sel = @($sel[($sel.Count - $Last)..($sel.Count - 1)]) }
        if ($sel.Count -eq 0) { 'none'; break }
        foreach ($e in $sel) {
            $ids = ''; if (@($e.items).Count -gt 0) { $ids = ' | ' + (@($e.items) -join ', ') }
            "$($e.time) [$($e.from)] $($e.project)$ids"
            foreach ($l in ([string]$e.text -split "\r?\n")) { "  $l" }
        }
    }
    'mark' {
        $when = Now
        if ($At) {
            $t = ParseTime $At
            if (-not $t) { throw "-At '$At' isn't a time; use 'yyyy-MM-dd HH:mm'" }
            $when = $t.ToString($timeFormat)
        }
        $m = Load-Marker
        $m[$Project] = $when
        Save-Marker $m
        "marked $Project $when"
    }
    'last' {
        $m = Load-Marker
        if ($m.Contains($Project) -and $m[$Project]) { $m[$Project] } else { 'none' }
    }
}
