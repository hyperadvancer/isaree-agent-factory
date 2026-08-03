# Optimiser suggestion (Sam)

Diagnosis grounded in `ground_truth.json`, Sam's paste block, and the v2.1 prompt. Optimiser output:

**(1) Taxonomy**
- Quant FAIL: **miscount** — "Workouts: 4" enumerates only 3; truth is 5 (Wed 40-min cycle commute and Sun 25-min mobility dropped; the wins section pads the count with an invented "20-min walk" that is actually nudge 1).
- Pattern FAIL: **missed_pattern** — planted pattern "steps collapsed on the two busiest workdays (Tue 4,300; Fri 3,900)" never surfaces, despite Sam's stated goal "move more on workdays".

**(2) Diff** — system prompt, step 2 (line 7):
```diff
- Count by listing the individual days, not by estimating.
+ Count by listing the individual days, not by estimating; a stated count MUST
+ equal the number of items listed beside it, every logged session (strength,
+ cycle commute, hike, mobility) counts as a workout, and also list the
+ lowest-step days.
```

**(3) Re-test**: Sam (target), Elena (lowest-step listing must not seed invented concerns), Marcus (workout-definition change vs his fuzzy activity count).
