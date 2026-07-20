"""Structured encodings of canonical personas, used to pin the datagen derivation
(golden_check.py derives quant_facts from these and compares to ground_truth.json).
As more personas are encoded, they extend the derivation's test coverage."""

SAM = [
    {"day": "Mon", "steps": 11200, "workouts": [{"type": "strength", "min": 35}], "sleep_h": 6.17,
     "drinks": [], "food": "porridge + berries; chicken salad; salmon, rice, veg; 2 coffees",
     "mood": "Good energy after the gym. Slept badly, busy head."},
    {"day": "Tue", "steps": 4300, "workouts": [], "sleep_h": 5.83,
     "drinks": [{"type": "beer", "units": 2}], "food": "sandwich + crisps; pasta; 3 coffees",
     "mood": "Flat and snacky. Too much screen time."},
    {"day": "Wed", "steps": 9800, "workouts": [{"type": "cycle", "min": 40}], "sleep_h": 6.5,
     "drinks": [], "food": "eggs + toast; lentil soup; stir-fry; 1 coffee", "mood": "Better. Cycling helped."},
    {"day": "Thu", "steps": 12500, "workouts": [{"type": "strength", "min": 30}], "sleep_h": 6.08,
     "drinks": [], "food": "yoghurt; poke bowl; pizza takeaway; 2 coffees",
     "mood": "Strong workout. Stressful deadline, ate out late."},
    {"day": "Fri", "steps": 3900, "workouts": [], "sleep_h": 5.5,
     "drinks": [{"type": "spirits", "units": 4}], "food": "croissant; burger + fries; nachos",
     "mood": "Fun night but wrecked. High stress day before."},
    {"day": "Sat", "steps": 14800, "workouts": [{"type": "hike", "min": 70}], "sleep_h": 8.33,
     "drinks": [{"type": "wine", "units": 1}], "food": "big brunch; fruit; roast dinner",
     "mood": "Relaxed, recovered. Best day."},
    {"day": "Sun", "steps": 7600, "workouts": [{"type": "mobility", "min": 25}], "sleep_h": 7.67,
     "drinks": [], "food": "oats + banana; soup; grilled fish", "mood": "Calm. Prepped meals."},
]

# persona_id -> structured week. Each is checked against ground_truth.json quant_facts.
FIXTURES = {"sam": SAM}
