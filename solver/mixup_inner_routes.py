"""Pair both narrow pieces in a Plus 4×4 edge with shared short turns."""
import numpy as np

from solver.mixup_group import compact, lift_middle_turn, load_group


def _inner_macros(group, cancel):
    if hasattr(group, '_inner_macros'):
        return group._inner_macros
    coarse = load_group('mixup_plus_333')
    _, tree = coarse.inner_cycles(cancel)
    indices, _ = group.inner_cycles(cancel)
    model = group.model
    inner = np.asarray(indices)
    outer = np.asarray(sorted(set(range(group.degree)) - set(indices)))
    local = np.full(group.degree, -1, dtype=np.int16)
    local[inner] = np.arange(len(inner))
    choices = {}

    def add(pull, word):
        key = pull.astype(np.uint8).tobytes()
        if key not in choices or len(word) < len(choices[key]):
            choices[key] = word

    root = (0,) * len(model.cube.solids)
    for parent, word in tree.values():
        if parent is not None:
            continue
        if cancel and cancel():
            raise InterruptedError()
        lifted = tuple(lift_middle_turn(move, 4) for move in word)
        state = root, model.state_features(root)
        for move in lifted:
            state = model.apply(*state, move)
            if state is None:
                break
        if state is None:
            continue
        effect = group.element(state[0])
        if effect is None:
            continue
        permutation = np.asarray(effect)
        if not np.array_equal(permutation[outer], outer) or np.array_equal(permutation[inner], inner):
            continue
        pullback = np.argsort(local[permutation[inner]])
        add(pullback, lifted)
        add(np.argsort(pullback), tuple(move.inverse(8) for move in reversed(lifted)))

    seeds = tuple(choices.items())
    for record in group.records:
        original = record['original']
        if original is None or len(group.words[original]) != 1:
            continue
        if cancel and cancel():
            raise InterruptedError()
        move, = group.words[original]
        destination = local[np.asarray(record['permutation'])[inner]]
        if np.any(destination < 0):
            continue
        setup = np.argsort(destination)
        for effect, word in seeds:
            pullback = setup[np.frombuffer(effect, dtype=np.uint8)[destination]]
            add(pullback, compact((move,) + word + (move.inverse(8),)))
    pulls = np.frombuffer(b''.join(choices), dtype=np.uint8).reshape(-1, len(inner))
    words = tuple(choices.values())
    group._inner_macros = inner, pulls, words, np.asarray(list(map(len, words)))
    return group._inner_macros


def inner_pairing_words(group, colours, desired, cancel):
    """Compare direct coupled exchanges followed by an independent cycle finish."""
    baseline = group.inner_pattern_word(colours, desired, cancel)
    if not baseline:
        yield baseline
        return
    slots, pulls, words, costs = _inner_macros(group, cancel)
    target = np.asarray(desired)[slots]
    original = np.asarray(colours)
    candidates = {baseline: None}
    for gain_weight in (4, 10):
        state = original[slots]
        prefix = ()
        while len(prefix) < len(baseline):
            if cancel and cancel():
                raise InterruptedError()
            children = state[pulls]
            gains = np.count_nonzero(state != target) - np.count_nonzero(children != target, axis=1)
            improving = np.flatnonzero(gains > 0)
            if not improving.size:
                full = original.copy()
                full[slots] = state
                try:
                    tail = group.inner_pattern_word(full.tolist(), desired, cancel)
                except ValueError:
                    break
                word = compact(prefix + tail)
                if len(word) < len(baseline):
                    candidates[word] = None
                break
            best = min(improving, key=lambda i: (costs[i] - gain_weight * gains[i], -gains[i], costs[i]))
            state = children[best]
            prefix = compact(prefix + words[best])
    yield from sorted(candidates, key=len)
