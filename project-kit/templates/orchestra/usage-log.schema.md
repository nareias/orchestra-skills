# usage-log.jsonl

`<ORCHESTRA_DIR>/projects/<slug>/usage-log.jsonl`: one JSON object per line, appended by the lead before every worker launch and on every worker report (orchestra-lead, "Usage pacing"). It lets anyone see how plan usage tracked the number of running workers, and why the lead ramped down.

Append-only. Write UTF-8 without a BOM, one object per line, no trailing commas. Create the file on the first check.

| Field | Type | Meaning |
|---|---|---|
| `at` | string | Local ISO time of the check, `YYYY-MM-DDTHH:MM:SS`. |
| `five_h_pct` | number | Percent of the 5-hour plan window used, 0-100. |
| `five_h_resets` | string | When the 5-hour window resets, local ISO time. |
| `week_pct` | number | Percent of the weekly limit used, 0-100. |
| `running` | integer | Workers running at the time of the check, after this launch if it's a pre-launch check. |

Optional fields a lead may add (readers must ignore unknown fields): `cap` (the worker cap it computed), `event` (`launch`, `report`, `ramp_down`, `ramp_up`), `story` (the story number for a launch or report).

Example lines (fictional numbers):

```json
{"at":"2027-03-04T10:15:02","five_h_pct":34,"five_h_resets":"2027-03-04T13:00:00","week_pct":41,"running":4}
{"at":"2027-03-04T12:20:47","five_h_pct":81,"five_h_resets":"2027-03-04T13:00:00","week_pct":47,"running":2,"cap":2,"event":"ramp_down"}
```
