import json
import argparse
import base64
import os
import numpy as np
from decimal import Decimal, getcontext, ROUND_FLOOR

# Use 80-digit precision for final simulations
getcontext().prec = 80

CONCEPTS = ["Graphite", "Wax", "Charcoal", "Coffee", "Ink", "Marker", "Acrylic", "Spray", "Photon", "Gold Leaf"]

OPTIMIZER_DATE = '2026-12-05' # I am going to manually update this before posting new versions in RD discord

# Simulation steps at 0.1 second intervals
STEP_INTERVAL = 0.1

# Use one-minute switching blocks to map nicely onto brush automation "start in N minutes"
BLOCK_SECONDS = 60.0

# Maximum number of propagation passes
MAX_PASSES = 30

# 1 hour by default
SIMULATION_TIME = 3600.0

# Should we print baselines
PRINT_BASELINES = True

# Global game state
INITIAL_GENERATORS   = []
BASE_RATES           = []
PRESETS              = []
STARTING_PENDING_QE  = Decimal("0")
STARTING_LIFETIME_QE = Decimal("0")

# Softcap variables
SOFTCAP_THRESHOLD           = Decimal("1000")
SOFTCAP_TIER_MULTIPLIER     = 1.0
SOFTCAP_MILESTONE_REDUCTION = 0


# Misc game state
VICTORY_STUDIES = {
    "Wax": ("waxRarityVictoryConceptBoost", "0.00001"),
    "Charcoal": ("charcoalRarityVictoryConceptBoost", "0.00003"),
    "Coffee": ("coffeeRarityVictoryConceptBoost", "0.00005"),
    "Ink": ("inkRarityVictoryConceptBoost", "0.0001"),
}

PRODUCTION_EFFECTS = {
    n: n.lower().replace(" ", "") + "ConceptProductionMultiplier" for n in CONCEPTS[1:]
}

def read_save(path):
    # Read the save file
    with open(path, "r", encoding="utf-8-sig") as file:
        data = file.read().strip()
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        payload = json.loads(base64.b64decode("".join(data.split()), validate=True))
    if "state" not in payload:
        raise ValueError("Input is not a Rejected Draft save file")
    state = payload["state"]
    if "concepts" not in state or "fundamentals" not in state:
        raise ValueError("Input is not a Rejected Draft save file")
    # Add extra useful data for ourselves
    softcap_mult = 1
    if "multiverse" in state and "currentUniverseId" in state["multiverse"]:
        universe = state["multiverse"]["currentUniverseId"]
        if universe == "mv-easy-1": # PR-1 4x
            softcap_mult = 2
        elif universe == "mv-medium-1": # PA-1 6x
            softcap_mult = 3
        elif universe == "mv-hard-1": # OR-1 8x
            softcap_mult = 4
        elif universe == "mv-brutal-3": # FA-3 10x
            softcap_mult = 5
    state["softcapTierPenaltyMultiplier"] = softcap_mult
    state["collectibles"] = {}
    if "multiverse" in state and "collectibles" in state["multiverse"]:
        state["collectibles"] = state["multiverse"]["collectibles"]
    state["pending"] = state.get("pendingQuintessence", "0")
    return state

def to_dec(x):
    return Decimal(str(x or 0))

def build_simulation_model(state):
    # Parse basic arrays
    fundamentals = state["fundamentals"]
    collectibles = state["collectibles"]
    multiverse   = state["multiverse"] if "multiverse" in state else {}
    effects      = multiverse["resolvedEffects"] if "resolvedEffects" in multiverse else {}
    recycled     = collectibles["recycled"] if "recycled" in collectibles else {}
    brushes      = { brush["id"] : brush for brush in collectibles["brushes"] } if "brushes" in collectibles else {}
    init_concept = [to_dec(state["concepts"][c]) for c in CONCEPTS]
    is_easy_mode = state["gameMode"] == "easy"
    time_accel   = to_dec(fundamentals["timeAcceleration"] if "timeAcceleration" in fundamentals else 1)
    universe     = multiverse["currentUniverseId"] if "currentUniverseId" in multiverse else None
    def make_rates(preset_brushes):
        # Build equipped brush multipliers
        equipped = {}
        for brush_id in dict.fromkeys(preset_brushes):
            #print("Brushes", brushes)
            #print(brush_id)
            #print(preset_brushes)
            brush = brushes.get(brush_id)
            if not brush or brush.get("toBeRecycled"):
                continue
            for k,v in brush["effects"].items():
                equipped[k] = (equipped[k] if k in equipped else Decimal(1)) * to_dec(v)
        rates = []
        for i, name in enumerate(CONCEPTS):
            milestone = int(state["conceptMilestones"].get(name, 0))
            if milestone <= 0:
                rates.append(Decimal(0))
                continue
            elif universe == "mv-easy-4" and i > 0 and name != "Graphite": # PR-4 is graphite only
                rates.append(Decimal(0))
                continue
            milestone_mult = Decimal(1)
            for level in range(2, milestone + 1):
                if level <= 4:
                    milestone_mult *= Decimal("1e3")
                elif level <= 7:
                    milestone_mult *= Decimal("1e6")
                elif level <= 10:
                    milestone_mult *= Decimal("1e9")
                elif level <= 11:
                    milestone_mult *= Decimal("1e12")
            if i == 0: # QE
                qe_mult = max(Decimal("0.0001"), Decimal(1) + to_dec(effects.get("quintessenceSquaredMultiplier")))
                qe_mult += to_dec(recycled.get("qe"))
                qe_mult *= to_dec(equipped.get("qe", 1))
                qe_mult *= Decimal(2) ** to_dec(effects.get("quintessenceFirstClearDoublings"))
                if universe == "mv-original": # Apply home-only boost
                    qe_mult *= max(Decimal(1), to_dec(effects.get("originalUniverseQuintessenceMultiplier", 1)))
                if universe == "mv-easy-4": # Glossary mult ^ 100 in PR-4
                    qe_mult *= to_dec(state.get("glossaryMultiplier", 1)) ** 100
                abr = state.get("availableSketchCountsByRarity", {})
                empty = state.get("redrawVictories", 0) > 0 and all(not abr.get(r) for r in ["scrap", "rough", "framed", "opus", "masterpiece"])
                if empty:
                    qe_mult *= 1 + to_dec(effects.get("emptyGalleryQuintessenceMultiplier"))
                pinnacle = to_dec(state.get("quintessencePinnacleMultiplier", 1))
                qe_gain  = (1 + to_dec(fundamentals.get("quintessenceGain")) / 100)
                final_rate = milestone_mult * qe_gain * pinnacle * qe_mult * time_accel
                if is_easy_mode:
                    final_rate *= 10
                rates.append(final_rate)
            else: # Non-QE concept
                boost = to_dec(fundamentals.get(name.lower().replace(" ","") + "ConceptBoost"))
                effect = PRODUCTION_EFFECTS.get(name)
                con_mult = max(Decimal("0.0001"), Decimal(1) + to_dec(effects.get(effect))) if effect else Decimal(1)
                con_mult += to_dec(recycled.get("concept:"+name))
                con_mult *= to_dec(equipped.get("concept:"+name, 1))
                study = VICTORY_STUDIES.get(name)
                study_mult = Decimal(1)
                if study:
                    study_name, study_per_victory = study
                    boost_counts = state.get("conceptVictoryBoostCounts") or {}
                    study_mult = (1 + to_dec(boost_counts.get(name)) * to_dec(study_per_victory)) if fundamentals.get(study_name, 0) else Decimal(1)
                final_rate = milestone_mult * (1 + boost / 100) * con_mult * study_mult * time_accel
                if is_easy_mode:
                    final_rate *= 10
                rates.append(final_rate)
        return rates
    presets = collectibles.get("presets", [])
    parsed = []
    for i,p in enumerate(presets):
        name = p.get("name", "Preset #%d" % (i+1))
        p_brushes = p.get("brushIds")
        #print(name, p_brushes)
        parsed.append((name, make_rates(collectibles.get("equipped") if p_brushes is None else p_brushes)))
    if not parsed:
        raise ValueError("No brush presets found in save file")
    # Make rates relative to the first preset.
    base = parsed[0][1]
    presets = [(name, [float(rate / ref) if ref else 0.0 for rate, ref in zip(rates, base)]) for name, rates in parsed]
    return init_concept, [float(r) for r in base], presets

def precompute_block_operators(blocks, presets, rates, dt):
    operators = {}
    for steps in set(blocks):
        for it,p in enumerate(presets):
            mults = [float(x) for x in p[1]]
            time = steps * dt
            op = np.identity(11, dtype=np.float64)
            for i in range(10):
                term = 1.0
                for j in range(i + 1, 11):
                    term *= time * rates[j-1] * mults[j-1] / (j - i)
                    op[i][j] = term
            operators[(steps, it)] = op
    return operators

def backward_end_costates(policy, blocks, operators):
    result = [None] * len(blocks)
    costate = np.zeros(11, dtype=np.float64)
    costate[0] = 1.0
    for b in range(len(blocks) - 1, -1, -1):
        result[b] = costate.copy()
        costate = operators[(blocks[b], policy[b])].T @ costate
    return result

def optimize_policy(start_policy, blocks, operators, npresets, initial):
    policy  = start_policy[:]
    nblocks = len(blocks)
    passes = 0

    for p in range(MAX_PASSES):
        passes = p + 1
        changed = False
        end_costates = backward_end_costates(policy, blocks, operators)
        state = np.empty(11, dtype=np.float64)
        state[0] = 0.0
        state[1:] = initial

        # Propagate this pass
        for b in range(nblocks):
            steps = blocks[b]
            costate = end_costates[b]
            best_preset = policy[b]
            best_value = None

            for i in range(npresets):
                value = float(np.dot(costate, operators[(steps, i)] @ state))
                if best_value is None or value > best_value:
                    best_value = value
                    best_preset = i

            if best_preset != policy[b]:
                policy[b] = best_preset
                changed = True

            state = operators[(steps, best_preset)] @ state

        # If we didn't find any improvements, we're done
        if not changed:
            break

    # Return the policy
    return policy, state[0], passes

def simulate_policy_dec(policy, blocks, presets, rates, initial, dt):
    state = [Decimal(0)] + [Decimal(str(x)) for x in initial]
    for b, steps in enumerate(blocks):
        mults = presets[policy[b]][1]
        time  = Decimal(steps) * dt
        old   = state
        state = old[:]
        for i in range(10):
            term = Decimal(1)
            for j in range(i + 1, 11):
                term *= time * rates[j-1] * mults[j-1] / (j - i)
                state[i] += term * old[j]
    return state

def get_switch_times(policy, blocks, dt):
    result = []
    step = 0
    start = 0
    current = policy[0]
    for b in range(len(policy)):
        if policy[b] != current:
            result.append((start * dt, step * dt, current))
            start = step
            current = policy[b]
        step += blocks[b]
    result.append((start * dt, step * dt, current))
    return result

def softcap_tier(pending, threshold):
    if pending < threshold or threshold <= 0:
        return 0
    ratio = pending / threshold
    # floor(log2(ratio))
    tier = (ratio.ln() / Decimal(2).ln()).to_integral_value(rounding=ROUND_FLOOR)
    return max(1, int(tier) + 1)

def softcap_penalty(tier):
    if tier <= 0:
        return 1.0
    tier10 = tier // 10
    mult = max(1.0, SOFTCAP_TIER_MULTIPLIER)
    penalty = 2.0 ** (tier - tier10)
    for x in range(1, tier10 + 1):
        penalty *= max(2.0, x * 10 - SOFTCAP_MILESTONE_REDUCTION)
    penalty *= mult ** tier
    return penalty

def apply_softcap(raw_qe, starting_pending=None):
    remaining = max(Decimal(0), raw_qe)
    current = STARTING_PENDING_QE if starting_pending is None else starting_pending
    effective = Decimal(0)
    if current < SOFTCAP_THRESHOLD:
        used = min(remaining, SOFTCAP_THRESHOLD - current)
        effective += used
        current += used
        remaining -= used
        #print(used, effective)
    tier = softcap_tier(current, SOFTCAP_THRESHOLD)
    while remaining > 0:
        next_boundary = SOFTCAP_THRESHOLD * (Decimal(2) ** tier)
        usable = max(Decimal(0), next_boundary - current)
        if usable == 0:
            tier += 1
            continue
        penalty = softcap_penalty(tier)
        raw_usable = usable * Decimal(str(penalty))
        used = min(remaining, raw_usable)
        effective += used / Decimal(str(penalty))
        remaining -= used
        current += used / Decimal(str(penalty))
        if remaining > 0:
            tier += 1
    return effective, softcap_tier(current, SOFTCAP_THRESHOLD)

def qe_gain(seconds, rates, initial, mults):
    time = Decimal(str(seconds))
    gain = Decimal(0)
    product = Decimal(1)
    for i, amount in enumerate(initial):
        product *= time * rates[i] * mults[i] / Decimal(i+1)
        gain += amount * product
    return gain

def time_to_next_softcap(rates, initial, mults, pending=None):
    pending = STARTING_PENDING_QE if pending is None else pending
    tier = softcap_tier(pending, SOFTCAP_THRESHOLD)
    target = SOFTCAP_THRESHOLD * Decimal(2) ** tier
    needed = target - pending
    if needed <= 0:
        return Decimal(0)
    low, high = Decimal(0), Decimal(1)
    got_needed = False
    for _ in range(40):
        gain, _ = apply_softcap(qe_gain(high, rates, initial, mults), pending)
        if gain >= needed:
            got_needed = True
            break
        high *= 2
    if not got_needed:
        return None
    for _ in range(60):
        mid = (low + high) / 2
        gain, _ = apply_softcap(qe_gain(mid, rates, initial, mults), pending)
        if gain < needed:
            low = mid
        else:
            high = mid
    return high

def format_decimal(d):
    # 4 decimal points seems good enough
    v = to_dec(d)
    if v and (abs(v) >= Decimal("1e6") or abs(v) < Decimal("1e-4")):
        m, e = format(v, ".4E").split("E")
        return m.rstrip("0").rstrip(".") + "e" + e.lstrip("+")
    return format(v, ".4f").rstrip("0").rstrip(".") if v else "0"

def main():
    global SIMULATION_TIME
    parser = argparse.ArgumentParser(description="Rejected Draft Brush Optimizer")
    parser.add_argument("time", type=float, help="Time to optimize over (in minutes)")
    parser.add_argument("-s", "--save", type=str, default=None, help="Path to save file")
    args = parser.parse_args()
    SIMULATION_TIME = args.time * 60.0

    # Find save
    save = args.save
    if save is None:
        # Where is this on non-windows?
        default_save_dir = os.path.join(os.getenv("APPDATA"), "Rejected Draft", "saves", "steam")
        if os.path.exists(os.path.join(default_save_dir, "last-slot.txt")):
            with open(os.path.join(default_save_dir, "last-slot.txt"), "r") as f:
                last_slot = f.read().strip()
            last_save = os.path.join(default_save_dir, "slot-" + last_slot + ".json")
            if os.path.exists(last_save):
                save = last_save
    if save is None or not os.path.exists(save):
        print("Error: Save file not found and unable to locate default.")
        print("Please specify a save file with -s")
        return

    # Parse data for sim from save
    save_state = read_save(save)
    global INITIAL_GENERATORS, BASE_RATES, PRESETS, STARTING_PENDING_QE, STARTING_LIFETIME_QE, SOFTCAP_THRESHOLD, SOFTCAP_TIER_MULTIPLIER, SOFTCAP_MILESTONE_REDUCTION
    INITIAL_GENERATORS, BASE_RATES, PRESETS = build_simulation_model(save_state)
    multiverse                  = save_state.get("multiverse", {})
    effects                     = multiverse.get("resolvedEffects", {})
    STARTING_PENDING_QE         = to_dec(save_state["pending"])
    STARTING_LIFETIME_QE        = to_dec(save_state["totalQuintessenceGained"])
    SOFTCAP_THRESHOLD           = STARTING_LIFETIME_QE if save_state["redrawCount"] else Decimal(1000)
    SOFTCAP_MILESTONE_REDUCTION = int(effects.get("softcapMilestonePenaltyReduction", 0))
    SOFTCAP_TIER_MULTIPLIER     = float(save_state.get("softcapTierPenaltyMultiplier", 1.0))
    print("Successfully read save file.")

    presets     = [(name, [Decimal(str(m)) for m in mults]) for name,mults in PRESETS]
    rates       = [Decimal(str(x)) for x in BASE_RATES]
    init        = [Decimal(str(x)) for x in INITIAL_GENERATORS]

    # Scale to biggest initial generator
    max_init    = max(init)
    search_init = np.asarray([float(x / max_init) for x in init], dtype=np.float64)

    # Build blocks of size 1 minute
    blocks = []
    remaining_steps = int(round(SIMULATION_TIME / STEP_INTERVAL))
    steps_per_block = max(1, int(round(BLOCK_SECONDS / STEP_INTERVAL)))
    while remaining_steps > 0:
        n = min(steps_per_block, remaining_steps)
        blocks.append(n)
        remaining_steps -= n

    dt_d = Decimal(str(STEP_INTERVAL))
    dt_f = float(STEP_INTERVAL)

    # Precompute all block operators
    operators = precompute_block_operators(blocks, presets, [float(r) for r in rates], dt_f)

    print("Optimizer version: %s" % OPTIMIZER_DATE)
    print("Beginning optimization over %d minutes (%d seconds)" % (int(SIMULATION_TIME / 60.0), int(SIMULATION_TIME)))
    print("Using switching time of %d seconds" % int(BLOCK_SECONDS))
    print("Considering %d presets (%d passes each):" % (len(presets), MAX_PASSES))

    # Begin with starting policy of "constant presets"
    policies = [[i] * len(blocks) for i in range(len(presets))]

    # Optimize each start
    best_policy, best_qe, best_passes = None, None, None
    for i,start_policy in enumerate(policies):
        policy, qe, passes = optimize_policy(start_policy, blocks, operators, len(presets), search_init)
        print("    * Policy %d/%d done using %d passes" % (i+1, len(policies), passes))
        if best_qe is None or qe > best_qe:
            best_policy, best_qe, best_passes = policy, qe, passes

    # Print constant-presets for comparison
    constant_best = None
    constant_name = None
    if PRINT_BASELINES:
        print("For comparison, outcomes from using constant-brush policies:")
    for p in range(len(presets)):
        constant_policy = policies[p]
        state = simulate_policy_dec(constant_policy, blocks, presets, rates, init, dt_d)
        qe = state[0]
        effective, tier = apply_softcap(qe)
        eta = time_to_next_softcap(rates, state[1:], presets[p][1], STARTING_PENDING_QE + effective)
        if PRINT_BASELINES:
            print("  %-20s : QE %s (softcap %d); next softcap in %s seconds" % (presets[p][0], format_decimal(STARTING_PENDING_QE + effective), tier, format_decimal(eta) if eta is not None else "inf"))
        if constant_best is None or qe > constant_best:
            constant_best = qe
            constant_name = presets[p][0]

    final_state = simulate_policy_dec(best_policy, blocks, presets, rates, init, dt_d)
    best_qe = final_state[0]
    switch_times = get_switch_times(best_policy, blocks, dt_d)
    effective_qe, tier = apply_softcap(best_qe)
    eta = time_to_next_softcap(rates, final_state[1:], presets[best_policy[-1]][1], STARTING_PENDING_QE + effective_qe)
    constant_eff, _ = apply_softcap(constant_best)

    print("Best Policy:")
    print("    Final QE: %s" % format_decimal(STARTING_PENDING_QE + effective_qe))
    print("    Lifetime: %s" % format_decimal(STARTING_LIFETIME_QE + STARTING_PENDING_QE + effective_qe))
    print("    Softcap:  %d" % tier)
    print("    Next in:  %s seconds" % (format_decimal(eta) if eta is not None else "inf"))
    if constant_best != 0:
        print("    Improvement over best constant: %sx" % format_decimal(effective_qe / constant_eff))
    print("Switching Intervals (minutes from start):")
    for start, end, p in switch_times:
        start_min = format_decimal(Decimal(str(start)) / 60)
        end_min   = format_decimal(Decimal(str(end)) / 60)
        print("    %10s min - %10s min : %s" % (start_min, end_min, presets[p][0]))
    print("Final concept quantities:")
    for i in range(10):
        print("    %-12s %s" % (CONCEPTS[i], format_decimal(final_state[i+1])))

if __name__ == "__main__":
    main()
