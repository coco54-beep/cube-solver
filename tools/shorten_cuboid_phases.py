"""Rebuild cuboid phase paths using the cost of their physical turns."""
import argparse
from array import array
import base64
from heapq import heappop, heappush
from itertools import product
import json
from pathlib import Path
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cube.cuboid import FIXED_SHAPE_KINDS
from cube.polyhedral import Move
from solver.cuboid_extensions import expand
from solver.cuboid_static import PhaseTable, _seed_words, mechanism
from solver.polyhedral import apply_word, compose, inverse, inverse_word, simplify


KINDS = ('cuboid_223', 'cuboid_332', 'cuboid_334', 'cuboid_224', 'cuboid_234', 'cuboid_335', 'cuboid_446')


def weighted_phases(kind, original):
    adapter = mechanism(kind)[0]
    geometry = adapter.geometry
    order = geometry.spec.turn_order
    fixed = kind in FIXED_SHAPE_KINDS
    native = tuple(adapter.moves())
    if fixed:
        native = tuple(dict.fromkeys(Move(m.axis, m.layer, m.amount * k % 4)
                                     for m in native for k in (1, 2, 3) if m.amount * k % 4))

    def cost(word):
        return len(word) if fixed else len(expand(kind, word))

    seeds = [(m,) for m in native] + list(_seed_words(kind))
    seeds.extend((a, b) for a, b in product(native, repeat=2) if a.axis != b.axis and cost((a, b)) <= 8)
    setup_actions = [(m, geometry.permutation(m)) for m in native if cost((m,)) <= 6]
    guards = []
    completed = []
    for record in original:
        table = PhaseTable(record, order)
        local = {p: i for i, p in enumerate(table.points)}
        identity = bytes(range(table.width))
        domain = {table.states[i:i + table.width] for i in range(0, len(table.states), table.width)}
        macros = {}

        def register(action, word):
            if any(action[s] != s for s in guards):
                return
            relevant = tuple(local[action[s]] for s in table.points)
            if bytes(relevant) == identity:
                return
            for effect, candidate in ((relevant, word), (inverse(relevant), inverse_word(word, order))):
                key = bytes(effect)
                if key not in domain:
                    raise ValueError('Cuboid phase generator has an uncertified target')
                weight = cost(candidate)
                if key not in macros or weight < macros[key][0]:
                    macros[key] = weight, candidate

        essential = set()
        for word in table.macros:
            action = apply_word(geometry, word)
            register(action, word)
            essential.add(bytes(local[action[p]] for p in table.points))
        for word in seeds:
            action = apply_word(geometry, word)
            for earlier, coordinates in completed:
                state = bytes(coordinates[action[p]] for p in earlier.points)
                restore = earlier.solve(state)
                if restore is None:
                    break
                if restore:
                    word = simplify(word + restore, order)
                    action = compose(action, apply_word(geometry, restore))
            else:
                register(action, word)
        for _, word in sorted(macros.values(), key=lambda option: option[0])[:16]:
            action = apply_word(geometry, word)
            for m, setup in setup_actions:
                conjugate = compose(compose(setup, action), inverse(setup))
                register(conjugate, simplify((m,) + word + (m.inverse(order),), order))
        ranked = sorted(macros, key=lambda effect: (macros[effect][0], effect))
        keys = list(dict.fromkeys(ranked[:48] + sorted(essential)))
        rules = [(key + bytes(range(table.width, 256)), macros[key][0]) for key in keys]
        paths = {identity: (0, identity, 255)}
        queue = [(0, identity)]
        while queue:
            distance, state = heappop(queue)
            if distance != paths[state][0]:
                continue
            for action_id, (action, weight) in enumerate(rules):
                target = state.translate(action)
                total = distance + weight
                if target not in paths or total < paths[target][0]:
                    paths[target] = total, state, action_id
                    heappush(queue, (total, target))
        if paths.keys() != domain:
            raise ValueError('Cuboid phase refinement changed the reachable states')
        ordered = sorted(paths)
        by_state = {s: i for i, s in enumerate(ordered)}
        parents = array('I', (by_state[paths[s][1]] for s in ordered))
        if sys.byteorder != 'little':
            parents.byteswap()
        output = {
            'points': table.points,
            'macros': [[(m.axis, m.layer, m.amount) for m in macros[key][1]] for key in keys],
            'states': base64.b64encode(b''.join(ordered)).decode(),
            'parents': base64.b64encode(parents.tobytes()).decode(),
            'actions': base64.b64encode(bytes(paths[s][2] for s in ordered)).decode(),
        }
        completed.append((PhaseTable(output, order), local))
        guards.extend(table.points)
        yield output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kinds', nargs='*')
    args = parser.parse_args()
    for kind in args.kinds or KINDS:
        if kind not in KINDS:
            parser.error(f'unsupported cuboid phase model {kind}')
        path = ROOT / 'solver' / 'data' / f'{kind}_phases.bin'
        raw = path.read_bytes()
        if raw[:4] != b'CS01':
            raise ValueError('Cuboid phase data has an unknown format')
        data = json.loads(zlib.decompress(raw[4:]))
        data['tables'] = list(weighted_phases(kind, data['tables']))
        output = path.with_suffix('.tmp')
        output.write_bytes(b'CS01' + zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
        output.replace(path)
        print(kind, 'weighted phases', len(data['tables']), flush=True)


if __name__ == '__main__':
    main()
