# Example Operations Toolkit

Generic template showing the runbook pattern. Adapt to your platform.

## Constants

### Base & Table IDs

```
BASE          = appXXXXXXXXXXXXXXX
EXPERT_TABLE  = tblXXXXXXXXXXXXXXX
TASK_TABLE    = tblXXXXXXXXXXXXXXX
REVIEW_TABLE  = tblXXXXXXXXXXXXXXX
```

### Task Field IDs

```
task_id              = fldXXXXXXXXXXXXXXX
task_status          = fldXXXXXXXXXXXXXXX
expert (linked rec)  = fldXXXXXXXXXXXXXXX
time_claimed         = fldXXXXXXXXXXXXXXX
github_pr_link       = fldXXXXXXXXXXXXXXX
```

### Status select option IDs

```
Unclaimed   = selXXXXXXXXXXXXXXX
Claimed     = selXXXXXXXXXXXXXXX
In Progress = selXXXXXXXXXXXXXXX
RFR         = selXXXXXXXXXXXXXXX
Merged      = selXXXXXXXXXXXXXXX
```

## Filter gotchas

1. **`contains` fails on linked record fields.** Use `hasAnyOf` with a record ID instead.
2. **`isEmpty` on checkbox fields is unreliable.** Test with `!= 1`.
3. **Empty strings on text fields:** `= ""` works, `isEmpty` doesn't always.
4. **Linked record writes** require `[{"id": "recXXX"}]`, not just `"recXXX"`.
5. **Pagination cursors expire** after ~5 minutes; refresh if they fail.

## The 3-Search Rule

Before declaring a record not found, search by:

1. **Exact key** (task ID, PR number, etc.)
2. **Name or branch** (partial match on the human-readable identifier)
3. **Linked record traversal** (via the join field, e.g., expert → all their tasks)

---

## OP-1: Look up a person by email

**Trigger:** You have an email, need the record ID

**Step 1 — Search expert table:**
```
records.search(EXPERT_TABLE,
    filter={email: "user@example.com"},
    fields=[email, position, active])
```

**Step 2 — If not found, try partial email match:**
```
records.search(EXPERT_TABLE,
    filter={email: {contains: "user"}},
    fields=[email, position, active])
```

**Output:** Record ID, position, active status. If multiple matches, return all and ask for disambiguation.

---

## OP-2: Assign a task (3-step sequence)

**Trigger:** Need to assign an unclaimed task to a person

**Prerequisites:**
- Expert record ID (run OP-1)
- Task is Unclaimed (verify first)
- Expert's claim count < max (e.g., 3 active tasks)

**Step 1 — Set expert field:**
```
records.update(TASK_TABLE, task_id, {
    expert: [{id: expert_record_id}]
})
```

**Step 2 — Set time_claimed:**
```
records.update(TASK_TABLE, task_id, {
    time_claimed: now_iso_8601
})
```

**Step 3 — Set status to Claimed:**
```
records.update(TASK_TABLE, task_id, {
    task_status: "Claimed"
})
```

**Why three steps?** In many platforms, the order matters — some automations trigger on status change and expect expert to already be set. Always: expert first, time second, status third.

**Output:** Updated task record with all three fields set.

---

## OP-3: Sync task status from source control to tracker

**Trigger:** PR merged on GitHub but tracker still shows RFR

**Prerequisites:**
- GH PR is MERGED (verify via API)
- GH author matches tracker's linked expert
- Tracker is NOT already "Merged" or "Discarded"

**Step 1 — Verify on GitHub:**
```
gh pr view <num> --repo <owner>/<repo> --json state,mergedAt,author
```
Expect: `state: MERGED`, `author.login` matches.

**Step 2 — Update tracker status:**
```
records.update(TASK_TABLE, task_id, {
    task_status: "Merged",
    time_merged: pr.mergedAt
})
```

**Step 3 — Verify:**
Re-read the record, confirm status=Merged and time_merged is set.

**Red flags:**
- Author mismatch → STOP, investigate misassignment
- Tracker status is "Discarded" → do NOT change, flag to operator

---

## OP-4: Release a stuck task back to the pool

**Trigger:** Task is stuck In Progress with no activity for X hours

**Step 1 — Verify staleness:**
Check `time_hours_in_status > threshold` AND no recent PR activity.

**Step 2 — Clear expert + status:**
```
records.update(TASK_TABLE, task_id, {
    expert: [],
    task_status: "Unclaimed",
    time_claimed: null
})
```

**Post-release:** Task is visible in the unclaimed pool for reassignment.

---

## Response templates

Standardized message text for common operator actions:

### Task Assigned DM
```
Hey {NAME}, just assigned you {COUNT} new task(s):
{TASK_LIST}
Check your dashboard. Let me know if anything looks off.
```

### Status Sync Confirmation
```
Synced {TASK_NAME} to Merged. Check your dashboard, should show up now. Pay is calculated on submission week, not merge week.
```

### Release Confirmation
```
Released {TASK_NAME} from your slate. Your claim slot is freed up. New tasks will come through auto-dispatch, or DM me if you need one assigned.
```

---

## Validation checklists

### Pre-Assignment
- [ ] Expert record verified (not terminated, correct pod, active)
- [ ] Expert's active claim count below max
- [ ] Task is Unclaimed
- [ ] Task type matches expert's capability

### Pre-Sync
- [ ] GH PR state is MERGED
- [ ] GH author matches tracker expert
- [ ] Tracker status is NOT already Merged
- [ ] Tracker status is NOT Discarded

### Pre-Release
- [ ] Threshold exceeded (e.g., >6 hrs stagnant)
- [ ] No recent activity
- [ ] Task is NOT Merged or Discarded
