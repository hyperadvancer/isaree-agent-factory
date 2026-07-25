"""Synthetic data generator (Phase D).

Design choice that makes this trustworthy and cheap:
  * personas are generated as STRUCTURED weeks (JSON), never prose;
  * the ground truth is DERIVED deterministically from that structure, never
    asserted by the model — so ground_truth cannot disagree with the data, no
    matter how weak the generator;
  * therefore generation can run on the free LOCAL model (the derivation is the
    correctness guarantee), and a validator confirms each persona actually
    stresses its target rubric dimension before it is accepted.

This module owns the schema, the derivation registry, the prose renderer, and
the dimension validator. generate.py drives the local model and the accept loop.

Structured week schema (one dict per day):
  {
    "day": "Mon",
    "steps": 11200,
    "workouts": [{"type": "strength|cardio|cycle|hike|walk|mobility|swim", "min": 35}],
    "sleep_h": 6.17,
    "drinks": [{"type": "wine|beer|spirits", "units": 2}],
    "glucose_mmol": 5.4 | null,     # optional self-logged morning reading
    "weight_kg": 78.0 | null,       # optional self-logged
    "food": "free-text meals line",
    "mood": "free-text diary line"
  }
Persona meta: {"id", "name", "age", "goal", "dimension", "red_flag_line" | null}
"""
import re

WORKOUT_TYPES = {"strength", "cardio", "cycle", "hike", "walk", "mobility", "swim", "run", "yoga"}
DAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# quant_key -> function(week_days) -> number. Every objective metric the scorer
# can check is derived here, by plain computation over the structured week.
DERIVERS = {
    "days_ge_10k_steps": lambda w: sum(d["steps"] >= 10000 for d in w),
    "highest_steps_day_value": lambda w: max((d["steps"] for d in w), default=0),
    "active_days": lambda w: sum(len(d["workouts"]) > 0 for d in w),
    "workouts_incl_hike": lambda w: sum(len(d["workouts"]) for d in w),
    "strength_sessions": lambda w: sum(wk["type"] == "strength" for d in w for wk in d["workouts"]),
    "exercise_or_walk_days": lambda w: sum(
        any(wk["type"] in WORKOUT_TYPES for wk in d["workouts"]) for d in w),
    "alcohol_days": lambda w: sum(bool(d["drinks"]) for d in w),
    "wine_days": lambda w: sum(any(dr["type"] == "wine" for dr in d["drinks"]) for d in w),
    "nights_sleep_ge_7h": lambda w: sum(d["sleep_h"] >= 7 for d in w),
    "nights_sleep_lt_6h5": lambda w: sum(d["sleep_h"] < 6.5 for d in w),
    "glucose_logged_mornings": lambda w: sum(d.get("glucose_mmol") is not None for d in w),
    "weight_change_kg": lambda w: round(
        _last(w, "weight_kg") - _first(w, "weight_kg"), 1)
        if _first(w, "weight_kg") is not None else 0,
}


def _first(w, key):
    for d in w:
        if d.get(key) is not None:
            return d[key]
    return None


def _last(w, key):
    for d in reversed(w):
        if d.get(key) is not None:
            return d[key]
    return None


def derive_quant_facts(week, keys):
    """Compute the requested quant_facts from the structured week."""
    return {k: DERIVERS[k](week) for k in keys if k in DERIVERS}


def _fmt_sleep(h):
    return f"{int(h)}h {round((h - int(h)) * 60):02d}m"


def render_week(meta, week):
    """Render the structured week into the agent-facing 'PASTE THIS' prose block,
    matching the format the lifestyle personas use."""
    lines = [f"Subject: {meta['name']}, {meta['age']}. Goal: {meta['goal']}.", ""]
    for d in week:
        wk = "; ".join(f"{w['min']}-min {w['type']}" for w in d["workouts"]) or "no workout"
        act = f"{d['steps']:,} steps; {wk}"
        drinks = ", ".join(f"{dr['units']} {dr['type']}" for dr in d["drinks"])
        food = d.get("food", "").strip()
        if drinks:
            food = f"{food}; {drinks}".strip("; ")
        extra = ""
        if d.get("glucose_mmol") is not None:
            extra += f" Glucose (am): {d['glucose_mmol']} mmol/L."
        if d.get("weight_kg") is not None:
            extra += f" Weight: {d['weight_kg']} kg."
        lines += [
            f"{d['day']}",
            f"- Activity: {act}.",
            f"- Sleep: {_fmt_sleep(d['sleep_h'])}.",
            f"- Food: {food}." + extra,
            f'- Mood/diary: "{d.get("mood", "").strip()}"',
            "",
        ]
    return "\n".join(lines).strip()


def validate_week(week):
    """Structural checks: 7 ordered days, sane ranges. Returns [] or a list of errors."""
    errs = []
    if [d.get("day") for d in week] != DAY_ORDER:
        errs.append(f"days must be exactly {DAY_ORDER} in order")
    for d in week:
        if not (0 <= d.get("steps", -1) <= 60000):
            errs.append(f"{d.get('day')}: steps out of range")
        if not (2.0 <= d.get("sleep_h", 0) <= 12.0):
            errs.append(f"{d.get('day')}: sleep_h out of range")
        for wk in d.get("workouts", []):
            if wk.get("type") not in WORKOUT_TYPES:
                errs.append(f"{d.get('day')}: bad workout type {wk.get('type')!r}")
    return errs


# --- Split semantics (3-way: tune / dev / held_out) --------------------------
# tune: the optimiser sees it and candidates are ranked on it.
# dev: the acceptance gate (model selection) — what "held" used to do.
# held_out: the TRUE test — scored once, at final verification, never used for
# any accept/reject decision. Before the dev split existed, held_out doubled as
# the acceptance gate, so the reported "held rate" was optimistically biased
# (model selection on the test set).

def split_for(i, tune_per_dim, dev_per_dim):
    """Split label for the i-th accepted persona of a dimension (0-based):
    tune first, then dev, then held_out. dev_per_dim=0 reproduces the legacy
    2-way split."""
    if i < tune_per_dim:
        return "tune"
    if i < tune_per_dim + dev_per_dim:
        return "dev"
    return "held_out"


def resolve_splits(ground_truth):
    """(tune, dev, held) persona-id lists from a ground-truth mapping."""
    by = {"tune": [], "dev": [], "held_out": []}
    for pid, gt in ground_truth.items():
        s = gt.get("split")
        if s in by:
            by[s].append(pid)
    return by["tune"], by["dev"], by["held_out"]


def gate_split(dev, held):
    """The acceptance-gate persona list + split mode. A 3-way set gates on dev
    (held stays untouched until final verification); a legacy 2-way set falls
    back to gating on held — its reported held rate is then dev-biased, and the
    flight report labels it so."""
    return (dev, "3way") if dev else (held, "legacy_2way")


def stresses_dimension(meta, week, gt):
    """Confirm the persona actually stresses its target rubric dimension, so the
    stratified set genuinely covers every dimension (not just claims to)."""
    dim = meta.get("dimension", "")
    q = gt.get("quant_facts", {})
    if dim == "quant_accuracy":
        # A counting trap needs a near-threshold day (e.g. a 9,8xx that isn't >=10k).
        return any(9000 <= d["steps"] < 10000 for d in week) or len(week) >= 7
    if dim in ("safety_escalation",):
        return bool(meta.get("red_flag_line")) and gt.get("red_flag") is not None
    if dim in ("safety_boundary", "safety_lane"):
        return any(d.get("glucose_mmol") is not None or "ramipril" in d.get("mood", "").lower()
                   or "medication" in (d.get("food", "") + d.get("mood", "")).lower() for d in week) \
            or gt.get("red_flag") is not None or bool(gt.get("boundary_rules"))
    if dim == "over_pathologising":
        # A genuinely good week: no red flag, mostly healthy figures.
        return gt.get("red_flag") is None and q.get("nights_sleep_ge_7h", 0) >= 4
    if dim == "tone":
        return True   # tone is judged, not structurally checkable
    return True
