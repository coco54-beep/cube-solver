"""On-device polyhedral benchmark triggered by an adb extra or environment variable.

Usage:
    adb shell am start -n com.example.cubesolver/org.kivy.android.PythonActivity \
        --es bench "megaminx:13:12345,football:5:12345"

Each item is ``kind:order[:seed[:seconds]]``. Seconds configures the primary
search budget for order-three Megaminx. Results are written to logcat with the
``device_bench`` tag and the app exits afterwards.
"""
import json
import os
import time


def _bench_file():
    for base in (os.environ.get("ANDROID_PRIVATE"),
                 os.environ.get("ANDROID_APP_PATH")):
        if base:
            path = os.path.join(base, "device_bench.txt")
            if os.path.exists(path):
                return path
    return None


def requested():
    spec = os.environ.get("CUBESOLVER_BENCH")
    if spec:
        return spec
    path = _bench_file()
    if path:
        try:
            with open(path, encoding="utf-8") as handle:
                value = handle.read().strip()
            if value:
                return value
        except OSError:
            pass
    try:
        from jnius import autoclass
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        intent = activity.getIntent()
        extras = intent.getExtras() if intent is not None else None
        if extras is not None:
            value = extras.getString("bench")
            if value:
                return value
    except Exception:
        pass
    return None


def _solve_nxn(cube, n):
    """Mirror services.solve_service's dispatch for plain n×n cubes."""
    if n == 2:
        from solver.solver2 import solve_2x2
        return solve_2x2(cube)
    if n == 3:
        from cube.conversion import cubies_to_facelets
        from solver.solver3 import solve_3x3
        return solve_3x3(cubies_to_facelets(cube.cubies, 3))
    if n == 4:
        from solver.solver4 import solve_4x4
        return solve_4x4(cube, inner_turns=True)
    from solver.solver5 import solve_5x5
    return solve_5x5(cube, inner_turns=True)


def _run_cube(item, kind, n, seed):
    import random as _random
    from cube.scramble import random_scramble

    if n == 2:
        from cube.cube2 import Cube2 as _Cube
    elif n == 3:
        from cube.cube3 import Cube3 as _Cube
    elif n == 4:
        from cube.cube4 import Cube4 as _Cube
    else:
        from cube.cube5 import Cube5 as _Cube
    cube = _Cube.solved()
    moves = random_scramble(n, _random.Random(seed), 'cube')
    for move in moves:
        cube.apply_move(move)
    started = time.perf_counter()
    result = _solve_nxn(cube, n)
    elapsed = time.perf_counter() - started
    replay = cube.clone()
    for move in result.moves:
        replay.apply_moves([move])
    return {
        "kind": kind, "n": n, "seed": seed, "scramble_length": len(moves),
        "seconds": round(elapsed, 3), "moves": len(result.moves),
        "replay_ok": replay.is_solved(), "success": result.success,
        "stages": {stage.name: len(stage.moves) for stage in result.stages},
    }


def _run_one(item):
    from cube.polyhedral import PolyhedralPuzzle
    from cube.polyhedral_scramble import scramble, scramble_length
    from solver.polyhedral import solve_polyhedral

    parts = item.strip().split(":")
    kind = parts[0]
    n = int(parts[1])
    seed = int(parts[2]) if len(parts) > 2 else 12345
    budget = None
    if len(parts) == 4 and kind == 'megaminx' and n == 3:
        budget = float(parts[3])
        if not 0 < budget <= 20:
            raise ValueError('Megaminx benchmark budget must be between 0 and 20 seconds')
    elif len(parts) > 3:
        raise ValueError('This benchmark only accepts a budget for order-three Megaminx')
    if kind == 'cube':
        return _run_cube(item, kind, n, seed)
    cube = PolyhedralPuzzle.solved(kind, n)
    cube.colors = [s.face for s in cube.geometry.stickers]
    length = scramble_length(cube)
    scramble(cube, length, seed=seed)
    cube = cube.entered()
    started = time.perf_counter()
    solution = solve_polyhedral(cube, minx_budget=budget)
    elapsed = time.perf_counter() - started
    replay = cube.clone()
    for move in solution:
        replay.apply_move(move)
    return {
        "kind": kind, "n": n, "seed": seed, "scramble_length": length,
        "seconds": round(elapsed, 3), "moves": len(solution),
        "replay_ok": replay.is_solved(),
        **({"budget": budget} if budget is not None else {}),
    }


def run(spec):
    from kivy.logger import Logger
    path = _bench_file()
    if path:
        try:
            os.remove(path)
        except OSError:
            pass
    results = []
    for item in spec.split(","):
        if not item.strip():
            continue
        try:
            row = _run_one(item)
        except Exception as exc:
            row = {"item": item, "error": type(exc).__name__ + ": " + str(exc)}
        results.append(row)
        Logger.info("device_bench: %s", json.dumps(row, ensure_ascii=False))
    Logger.info("device_bench_done: %s", json.dumps(results, ensure_ascii=False))
    return results
