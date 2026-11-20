# Worked example: a stuck story, end to end

A fictional project: **shelf**, a small web app for a library's catalog (a Python API, a Postgres database, a React front end). Everything here is made up; it shows what each artifact looks like when the orchestra runs a story that gets stuck, gets a second opinion, and changes hands.

Order of events:

1. The planner writes story #142.
2. A worker's first attempt gets closer. Attempt 1 is logged.
3. A follow-up story, #151, carries the count. Its attempt is no closer, and the worker says stuck. Attempt 2 is logged. Two "no closer" in a row isn't reached yet, but `Next: stuck:` flags the goal.
4. The troubleshooter posts a Diagnosis with the verdict **next try**.
5. A Codex session takes the story over from the Claude worker. Handoff comment.
6. The next try meets the Done-when.

The directive behind the difficulty choice is in [directive-entry.md](directive-entry.md).

---

## 1. The story

**#142 Catalog search answers in under 500 ms at p95**
Labels: `type:story`, `owner:agent`, `status:ready`, `size:M`, `area:search`. Epic: #120 Search that patrons use.

```markdown
## Goal
Catalog search returns its first page in under 500 ms at the 95th percentile, on the staging data set, so the
search box can search as patrons type.

## Context
- Design: docs/design/search.md, "Latency budget".
- Today's numbers: #138 (p95 1,900 ms on staging, 2027-03-01).
- Directive 2027-03-02: search work is hard (docs/story-difficulty.md).

## Scope
- Make the search query and its endpoint fast enough. Add the index or query change it needs, with a migration.
- **Touches:** api/search/, db/migrations/, tests/perf/search_test.py
- **Difficulty:** hard
- **Out of scope:** the front end's debounce; ranking changes (#145).

## Done when
- `make perf-search` on staging reports p95 < 500 ms over its 2,000 recorded queries.
- `make test` passes; the migration applies and rolls back cleanly (`make migrate-check`).
- The PR naming this story is merged per AGENTS.md "Merge and deploy".

## Notes
- Staging has a copy of production's catalog, about 1.2 million titles. Never run perf tests against production.
- The ORM builds the search query in api/search/query.py.
```

The lead runs `<backlog-tool> ready`, sees no running story touching `api/search/` or `db/migrations/`, reads `Difficulty: hard`, and launches the worker on the hard row of the routing table.

## 2. Attempt 1 (closer)

Posted by the lead on #142 with `<backlog-tool> set 142 --comment-file <file>`, from the worker's report:

```text
Attempt 1 on #142, worker-agent (Claude Code, Opus high), 2027-03-04 16:40
Tried: added a trigram GIN index on titles.title and titles.author (migration 0087), branch feat/search-p95 @ 3f9c2e1.
Result: make perf-search on staging: p95 1,900 -> 1,050 ms, p50 220 -> 140 ms. make test green (412 passed). PR #149, draft.
Done-when: closer. p95 roughly halved; still twice the target.
Next: the slow tail is queries with a subject filter; EXPLAIN shows a sequential scan on title_subjects. Add an index there.
```

The worker's next step is a different change in the same Touches, so the lead files a follow-up story, #151 "Search p95: subject-filter tail", which links #142 and carries the count: its body's Notes say "Continues #142; attempt count so far: 1".

## 3. Attempt 2 (no closer, stuck)

Posted on #151:

```text
Attempt 2 on #142, worker-agent (Claude Code, Opus high), 2027-03-05 11:15
Tried: composite index on title_subjects(subject_id, title_id) (migration 0088); rewrote the subject filter as EXISTS.
       Branch feat/search-p95 @ 8a41d07.
Result: make perf-search on staging: p95 1,050 -> 1,020 ms. EXPLAIN now uses the new index, but total time is the same.
        make test green (414 passed).
Done-when: no closer. 30 ms is inside run-to-run noise (three runs: 1,020 / 1,060 / 990).
Next: stuck: the plan looks right and is still slow; I don't know where the time goes.
```

`Next: stuck:` flags the goal. The lead sends the orchestrator:

```text
STUCK shelf #142: search p95 < 500 ms; 2 attempts; p95 1,020 ms, last attempt no closer
```

The orchestrator files X-017 and launches the troubleshooter with only the X-id and the links.

## 4. The troubleshooter's Diagnosis

Posted on #151 (the story in progress):

```text
Diagnosis (troubleshooter, X-017, 2027-03-05)
Goal: make perf-search on staging, p95 < 500 ms over 2,000 recorded queries.
Tried: 2 attempts; best p95 1,020 ms (from 1,900).
Finding: the remaining time isn't in the query. The perf harness logs per-request timings: in the slowest 5% of requests,
         SQL takes 90-140 ms and the endpoint spends 700-900 ms after the query returns, in serialize_results(). For each
         of the 50 results it lazily loads the title's authors and subjects, which is 100 extra queries per request
         (visible in the harness's query count: 101-103 per slow request vs 1-3 for fast ones, which have few results).
         The fast requests are the ones that return under 10 results. Confidence: high.
Verdict: next try
Next try: in api/search/query.py, load authors and subjects with the result query (selectinload or a single join), so a
          request makes at most 3 queries. Measure with make perf-search on staging, three runs, and record the query
          count per request. Done-when as #142. Stop if p95 is still over 700 ms with 3 queries per request: then the
          cost is elsewhere, report back with the harness's timing breakdown instead of trying another index.
```

The orchestrator relays `TROUBLESHOOT DONE X-017 #151: next try; N+1 lazy loads in serialize_results` to the lead. The next try runs on #151, as attempt 3.

## 5. Handoff to a Codex session

The Claude lead is near its plan's usage limit, and the owner has a Codex session free. The lead hands the story over. The outgoing worker pushed its WIP; the lead posts on #151:

```text
Handoff #151 from Claude Code lead (lead-shelf) to Codex session codex-shelf-2
Released: both
Branch: feat/search-p95 @ 8a41d07
PR: #149 (draft)
Progress: indexes from attempts 1-2 are in the branch (migrations 0087, 0088). Remaining Done when: p95 < 500 ms; migration
          check. Attempt count: 2; the next run is attempt 3.
Evidence: make perf-search on staging @ 8a41d07: p95 1,020 ms (three runs). make test green, 414 passed.
Next: the troubleshooter's next try on this story (Diagnosis X-017): eager-load authors and subjects in query.py. No
      blockers.
Integration: codex-shelf-2
```

The Codex session reads the story, the comments and the PR, checks that the branch tip is still `8a41d07`, and accepts:

```text
Accepted #151: codex-shelf-2, resuming from feat/search-p95 @ 8a41d07, owns integration of PR #149.
```

## 6. Attempt 3 (met)

```text
Attempt 3 on #142, codex-shelf-2 (Codex, high effort), 2027-03-05 17:30
Tried: selectinload for authors and subjects in query.py; serialize_results reads the loaded rows. Branch
       feat/search-p95 @ c0d5b94.
Result: make perf-search on staging, three runs: p95 410 / 425 / 398 ms; 3 queries per request. make test green (418
        passed); make migrate-check clean. CI on c0d5b94 green: <link to the CI run>.
Done-when: met. p95 under 500 ms on all three runs.
Next: merge PR #149 per AGENTS.md "Merge and deploy"; it closes #151 and #142.
```

PR #149's description says `Closes #142` and `Closes #151` and links the CI run as evidence. It merges through the team's normal process.
