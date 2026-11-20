# Worked example: one directive, three places

The fictional **shelf** project again (see [story-and-comments.md](story-and-comments.md)). After two search stories made no progress on the routine tier, the owner said to the orchestrator:

> Search performance work is hard. Always put it on the strong model, I don't want to burn a week on it again.

The orchestrator records it in the orchestra folder, then sends the planner a `DIRECTIVE` item, and the planner carries it into the repo.

## 1. The log: `<ORCHESTRA_DIR>/projects/shelf/directives-log.md` (orchestrator, append-only)

Added at the top, under today's date:

```markdown
## 2027-03-02

- 09:40 "Search performance work is hard. Always put it on the strong model, I don't want to burn a week on it again."
  - Decides: stories whose goal is search latency or throughput get `Difficulty: hard`.
  - Why: #131 and #136 each took two routine attempts with no measurable gain on p95.
  - Supersedes: none.
```

The quote is exactly what the owner said. Nothing in the log is ever edited; a later change gets its own entry that names this one under Supersedes.

## 2. The digest: `<ORCHESTRA_DIR>/projects/shelf/directives.md` (orchestrator)

Under its topic, rewritten in place, with the `Last updated` line bumped:

```markdown
Last updated: 2027-03-02 09:41, covers directives-log.md through the 2027-03-02 entry.

## Workers and models
- Search latency and throughput stories are hard: strong model, high effort. (2027-03-02)
- Everything else follows the routing table in WORK.md.
```

## 3. The repo: `docs/story-difficulty.md` (planner, through a docs PR)

The orchestra folder lives on one machine and only orchestra sessions read it, so every lasting rule also goes into the repo, where every harness sees it:

```markdown
## Search performance

Recorded 2027-03-02 (directive of 2027-03-02 09:40).

A story whose goal is search latency or throughput is `hard`: it usually needs profiling across the query, the ORM and
serialization, and two routine attempts in a row made no measurable progress. Planners mark it `Difficulty: hard`
when writing or refining it.
```

The repo's `DIRECTIVES.md` gets a line only if the directive constrains what every agent may do in the repo. This one only routes models, so `docs/story-difficulty.md` is enough. The planner also re-marks open search stories `Difficulty: hard` with `<backlog-tool> set`.
