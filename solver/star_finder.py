"""History-independent staged solving of closed Star Finder positions.

The offline certificate covers all directed triples in each of the four
piece orbits and all pairs in the thirty-edge flip orbit. No entered state
uses the scramble sequence as a witness.
"""
from functools import lru_cache

from cube.polyhedral import Move, PolyhedralPuzzle
from solver.polyhedral import piece_orbits
from solver.polyhedral_cycle_symmetry import _turn_rotations
from solver.rex_dodecahedron import _solve, certified_cycle, cycle_data, solve as solve_staged, validate
from solver.solution_loops import shorten_polyhedral_word


@lru_cache(maxsize=1)
def _centre_roots():
    kind = 'kairis_star_finder'
    cube = PolyhedralPuzzle(kind, 3)
    geometry = cube.geometry
    data = cycle_data(cube)
    orbits = piece_orbits(kind, 3)
    rotations = _turn_rotations(kind, 3)
    prior = set()
    banks = {}
    for index in data['order']:
        orbit = orbits[index]
        rows = data.get('centre_cycles', {}).get(str(index), ())
        if rows:
            if len(geometry.pieces[orbit[0]]) != 1:
                raise ValueError('Star Finder centre formula targets another piece type')
            roots, seen = [], set()
            for row in rows:
                word, base = certified_cycle(geometry, orbit, prior, row)
                if roots and len(word) != len(roots[0][1]):
                    raise ValueError('Star Finder centre formulas have different lengths')
                roots.append((base, word))
                seen.add(tuple(sorted(base)))
                for axes, pieces in rotations:
                    rotated = tuple(pieces[p] for p in base)
                    support = tuple(sorted(rotated))
                    if support not in seen:
                        seen.add(support)
                        roots.append((rotated, tuple(Move(axes[m.axis], m.layer, m.amount) for m in word)))
            banks[index] = tuple(roots)
        prior.update(s for p in orbit for s in geometry.pieces[p])
    return banks


def solve(cube,cancel=None,progress=None):
    if cube.puzzle_kind!='kairis_star_finder' or cube.n!=3:
        raise ValueError('Unsupported Star Finder mechanism')
    best = solve_staged(cube, cancel, progress)
    if len(best) < 96:
        return best
    try:
        roots = _centre_roots()
        if roots:
            candidate = _solve(cube, cancel, None, optimize=True, cycle_roots=roots)
            best = min(best, shorten_polyhedral_word(cube, candidate, cancel), key=len)
    except ValueError:
        pass
    return best
