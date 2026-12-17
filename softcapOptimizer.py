"""Search for softcap arrival times and retain the winning brush schedules."""

import argparse
import json
import time
from decimal import Decimal

import numpy as np
import rd_brush_optimizer as engine

earlyExit = True
# (minutes elapsed, search tolerance in seconds)
precisionThresholds = [(0, 1), (10, 10), (30, 30), (60, 60), (120, 120), (240, 300), (480, 600)]


def precisionSeconds(seconds):
    for minutes, tolerance in reversed(precisionThresholds):
        if seconds >= minutes * 60:
            return tolerance
    raise ValueError("Start the precision thresholds at 0 minutes")

def softcapThreshold(state):
    if state["redrawCount"]:
        return Decimal(str(state["totalQuintessenceGained"]))

    effects = state.get("multiverse", {}).get("resolvedEffects", {})
    bonus = effects.get("firstSoftcapAndRedrawQuintessenceBonus", 0)

    return Decimal(1000) + Decimal(str(bonus))

def estimateSoftcaps(path, maxSoftcap, maxRunHours, maxGapHours, *, includePlans=False):
    """Search in ticks. The time budget and gap limit are both specified in hours."""
    saveState = engine.read_save(path)
    origin = time.time()
    pending = engine.STARTING_PENDING_QE = engine.to_dec(saveState["pending"])
    threshold = engine.SOFTCAP_THRESHOLD = softcapThreshold(saveState)

    if threshold <= 0:
        raise ValueError("Invalid softcap threshold")
    effects = saveState.get("multiverse", {}).get("resolvedEffects", {})
    engine.SOFTCAP_MILESTONE_REDUCTION = int(effects.get("softcapMilestonePenaltyReduction", 0))
    engine.SOFTCAP_TIER_MULTIPLIER = saveState["softcapTierPenaltyMultiplier"]
    current = engine.softcap_tier(pending, threshold)
    print(f"Current SC {current} | Estimated times from this save")

    if current >= maxSoftcap:
        print(f"Already at or above SC {maxSoftcap}.")
        return
    initial, rates, presets = engine.build_simulation_model(saveState)
    scale = max(initial) or Decimal(1)
    start = np.array([float(x / scale) for x in initial])
    decRates = list(map(engine.to_dec, rates))
    decPresets = [(name, list(map(engine.to_dec, m))) for name, m in presets]
    dt = engine.to_dec(engine.STEP_INTERVAL)
    block = round(engine.BLOCK_SECONDS / engine.STEP_INTERVAL)
    limit = int(Decimal(str(maxGapHours)) * 3600 / dt)

    if limit < 1:
        raise ValueError("Maximum gap is shorter than one simulation tick")
    maxTicks = int(Decimal(str(maxRunHours)) * 3600 / dt)
    count = len(presets)
    calls = 0

    def candidates(ticks):
        nonlocal calls
        n, tail = divmod(ticks, block)
        blocks = [block] * n + ([tail] if tail else [])
        ops = engine.precompute_block_operators(blocks, presets, rates, engine.STEP_INTERVAL)
        seen = set()
        best = None

        for i in range(count):
            seed = [i] * len(blocks)
            calls += 1
            policy, score, _ = engine.optimize_policy(seed, blocks, ops, count, start)

            if not np.isfinite(score):
                raise ArithmeticError("Optimizer exceeded floating-point range")

            for candidate in (policy, seed):
                runs = tuple(engine.get_switch_times(candidate, blocks, 1))

                if runs in seen:
                    continue
                seen.add(runs)
                # Run each segment once, retaining its starting state for plotting.
                state, raw, checkpoints = initial, Decimal(0), []

                for a, b, p in runs:
                    checkpoints.append((a, b, p, raw, state))
                    result = engine.simulate_policy_dec(
                        [p], [b - a], decPresets, decRates, state, dt
                    )
                    raw += result[0]
                    state = result[1:]
                gain, _ = engine.apply_softcap(raw, pending)
                total = pending + gain

                if best is None or total > best:
                    best = total
                    yield total, checkpoints

    def forecast(ticks, goal):
        """Pause at the first successful preset until the search settles on a duration."""
        remaining = candidates(ticks)
        result = None

        for total, runs in remaining:
            if total >= goal:
                result = (total, runs, remaining)

                if earlyExit:
                    break
        return result

    def clock(ticks):
        minutes, seconds = divmod(dt * ticks, 60)
        hours, minutes = divmod(int(minutes), 60)
        return f"{hours:02}:{minutes:02}:{seconds:04.1f}"

    def formatQe(value):
        mantissa, exponent = f"{value:.3E}".split("E")
        return f"{mantissa}e{int(exponent)}"

    def sendProjection(sc, checkpoints, reached):
        if not includePlans:
            return
        plan = {
            "sc": sc,
            "origin": origin,
            "redraw": int(saveState["redrawCount"]),
            "pending": pending,
            "total": reached,
            "threshold": threshold,
            "reduction": engine.SOFTCAP_MILESTONE_REDUCTION,
            "multiplier": engine.SOFTCAP_TIER_MULTIPLIER,
            "rates": decRates,
            "segments": [
                [a * dt, b * dt, presets[p][0], raw, state, decPresets[p][1]]
                for a, b, p, raw, state in checkpoints
            ],
        }
        print("PLAN " + json.dumps(plan, default=str), flush=True)

    print("Target    ETA from save     Extra time         Total QE")
    print("-" * 55)
    previous, reached, gap = 0, pending, 1
    bestSchedule = ()

    for sc in range(current + 1, maxSoftcap + 1):
        precision = max(1, int(Decimal(str(precisionSeconds(previous * dt))) / dt))
        goal = threshold * 2 ** (sc - 1)
        lo = hi = previous

        if reached < goal:
            budget = min(limit, maxTicks - previous)

            if budget <= 0:
                print("Maximum run time reached.")
                return
            step = max(precision, gap)

            while True:
                hi = previous + min(step, budget)
                winner = forecast(hi, goal)

                if winner is not None:
                    break

                if hi - previous == budget:
                    print(f"SC {sc}: No schedule found within the selected limits.")
                    print(f"Optimizer calls: {calls:,}")
                    return
                lo = hi
                step *= 2

            while hi - lo > precision:
                mid = (lo + hi) // 2
                trial = forecast(mid, goal)

                if trial is None:
                    lo = mid
                else:
                    hi, winner = mid, trial
            # Resume only the final duration. Each yield improves the result.
            reached, bestSchedule, remaining = winner

            for total, runs in remaining:
                reached, bestSchedule = total, runs
        gap = hi - previous
        sendProjection(sc, bestSchedule, reached)
        print(f"SC {sc:2}   {clock(hi):>14} {clock(gap):>14} {formatQe(reached):>16}", flush=True)
        previous = hi

        if gap >= limit:
            break
    print(f"Optimizer calls: {calls:,}")


def main(arguments=None, *, includePlans=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("savePath")
    parser.add_argument("maxSoftcap", nargs="?", type=int, default=20)
    parser.add_argument("maxRunHours", nargs="?", type=Decimal, default=Decimal(12))
    parser.add_argument("maxGapHours", nargs="?", type=Decimal, default=Decimal(3))
    args = parser.parse_args(arguments)

    if args.maxSoftcap < 1 or any(
        not x.is_finite() or x <= 0 for x in (args.maxRunHours, args.maxGapHours)
    ):
        parser.error("Enter a positive softcap and positive hours.")
    started = time.perf_counter()
    estimateSoftcaps(
        args.savePath,
        args.maxSoftcap,
        args.maxRunHours,
        args.maxGapHours,
        includePlans=includePlans,
    )
    print(f"Execution time: {time.perf_counter() - started:.3f} seconds")


if __name__ == "__main__":
    main()
