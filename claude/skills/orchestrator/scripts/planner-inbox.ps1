<#
Planner inbox: kept so existing calls keep working. It forwards everything to
  inbox.ps1 -Inbox planner
which holds the code and the help (commands, types, locking). File: <Root>\<Project>\planner-inbox.json, ids P-nnn.
#>
param(
    [Parameter(Position = 0, Mandatory = $true)]
    [string]$Command,
    [string]$Project,
    [string]$Root,
    [string]$Id,
    [string]$Type,
    [string]$Title,
    [string]$Words,
    [string]$WordsAt,
    [string]$Want,
    [switch]$Urgent,
    [string[]]$Supersedes,
    [string]$Note,
    [string]$Status,
    [int]$Older,
    [string]$AskedBy,
    [string[]]$From,
    [string]$Since,
    [switch]$Archive
)

& (Join-Path $PSScriptRoot 'inbox.ps1') -Inbox planner @PSBoundParameters
