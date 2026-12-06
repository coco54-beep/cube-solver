"""Short pairing plans for flattened Mixup shells that reduce to 3×3."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from time import monotonic

import numpy as np

from cube.appearance import ROTATIONS, transform_frame
from cube.coordinates import pos_from_rc
from cube.polyhedral import CUBE
from solver.mixup_group import compact, load_group


@dataclass(frozen=True)
class PairingLevel:
    base: int
    anchor: int | None
    sources: np.ndarray
    permutations: np.ndarray
    words: tuple
    lengths: np.ndarray
    centres: tuple
    cubies: tuple


class PairingSearch:
    def __init__(self, group):
        from solver.mixup import FACES

        self.group = group
        colour_bits = np.array([1 << colour for colour in range(6)], dtype=np.uint8)
        self.colour_bits = colour_bits
        atom_groups = {atom: location for location, atoms in group.groups.items() for atom in atoms}
        positions = defaultdict(list)
        for face, row, col in group.groups:
            positions[pos_from_rc(3, FACES[face], row, col)].append((face, row, col))
        cubies = tuple(locations for locations in positions.values() if len(locations) > 1)
        home_masks = {size: {sum(1 << face for face, _, _ in locations)
                             for locations in cubies if len(locations) == size}
                      for size in (2, 3)}
        allowed = {(size, known): np.array([
            mask.bit_count() == known and any(mask & home == mask for home in masks)
            for mask in range(64)], dtype=bool)
            for size, masks in home_masks.items() for known in range(2, size + 1)}
        self.centre_rotations = np.asarray([
            [CUBE.index(tuple(round(value) for value in transform_frame(rotation, normal)))
             for normal in CUBE]
            for rotation in ROTATIONS], dtype=np.uint8)

        pairs = [(first, second, 4 if len(atoms) == 2 else 2)
                 for atoms in group.groups.values() for i, first in enumerate(atoms)
                 for second in atoms[i + 1:]]
        self.left, self.right, self.weights = np.asarray(pairs, dtype=np.int16).reshape(-1, 3).T
        self.levels = []
        anchors = {}
        for base, orbit in zip(group.base, group.transversals):
            location = atom_groups[base]
            anchor = anchors.get(location)
            anchors.setdefault(location, base)
            sources = np.array(list(orbit))
            permutations = np.asarray([np.argsort(inverse) for inverse, _ in orbit.values()], dtype=np.int16)
            words = tuple(compact(move for ref in product for move in group.strong_word(-(ref + 1)))
                          for _, product in orbit.values())
            checks = []
            for locations in cubies:
                known = tuple(anchors[where] for where in locations if where in anchors)
                size = len(locations)
                if len(known) > 1:
                    checks.append((size, known, allowed[size, len(known)]))
            centres = tuple((face, anchors[face, 1, 1])
                            for face in range(6) if (face, 1, 1) in anchors)
            self.levels.append(PairingLevel(base, anchor, sources, permutations, words,
                                           np.asarray(list(map(len, words))), centres, tuple(checks)))

    def viable(self, level, colours):
        """Check the colours already fixed by the stabilizer chain."""
        keep = np.ones(len(colours), dtype=bool)
        if len(level.centres) > 1:
            faces, atoms = zip(*level.centres)
            rotations = self.centre_rotations[:, faces]
            keep &= np.any(np.all(colours[:, None, atoms] == rotations, axis=-1), axis=1)

        placed = {2: [], 3: []}
        for size, known, allowed in level.cubies:
            masks = np.bitwise_or.reduce(self.colour_bits[colours[:, known]], axis=1)
            keep &= allowed[masks]
            if len(known) == size:
                for other in placed[size]:
                    keep &= masks != other
                placed[size].append(masks)
        return keep

    def plan(self, colours, width, weight, flexible, cancel, deadline):
        """Keep the cheapest promising partial assignments at each level."""
        states = colours[None, :]
        costs = np.zeros(1, dtype=np.int32)
        links = []
        for level in self.levels:
            if cancel and cancel():
                raise InterruptedError()
            if monotonic() >= deadline:
                return None

            parents = np.repeat(np.arange(len(states)), len(level.words))
            choices = np.tile(np.arange(len(level.words)), len(states))
            available = states[parents, level.sources[choices]]
            if level.anchor is not None or not flexible:
                wanted = (states[parents, level.anchor] if level.anchor is not None
                          else self.group.desired[level.base])
                keep = available == wanted
                parents, choices = parents[keep], choices[keep]
            children = states[parents[:, None], level.permutations[choices]]
            keep = self.viable(level, children)
            if not np.any(keep):
                return None
            children, parents, choices = children[keep], parents[keep], choices[keep]
            lengths = costs[parents] + level.lengths[choices]
            splits = (children[:, self.left] != children[:, self.right]) @ self.weights
            finished = np.flatnonzero(splits == 0)
            for index in finished[np.argsort(lengths[finished], kind='stable')]:
                if self.group.coherent(children[index]):
                    history = links + [(parents, choices)]
                    word = []
                    for step, (ancestors, actions) in reversed(list(enumerate(history))):
                        word.append(self.levels[step].words[actions[index]])
                        index = ancestors[index]
                    return compact(move for turns in reversed(word) for move in turns)

            ranks = lengths + weight * splits
            selected = []
            seen = set()
            for index in np.lexsort((lengths, splits, ranks)):
                state = children[index].tobytes()
                if state not in seen:
                    seen.add(state)
                    selected.append(index)
                    if len(selected) == width:
                        break
            states, costs = children[selected], lengths[selected]
            links.append((parents[selected], choices[selected]))
        return None


@lru_cache(maxsize=2)
def pairing_search(kind='mixup_plus_344'):
    return PairingSearch(load_group(kind))


def pairing_plans(cube, cancel=None, seconds=2.):
    group = load_group(cube.puzzle_kind)
    element = group.element(cube.frames)
    if element is None:
        return
    search = pairing_search(cube.puzzle_kind)
    colours = np.empty(search.group.degree, dtype=np.uint8)
    colours[np.asarray(element)] = search.group.desired
    deadline = monotonic() + seconds if seconds is not None else float('inf')
    seen = set()
    # Keep different trade-offs between turn cost and split groups. Flexible
    # runs may anchor a whole cell to any colour consistent with its cubie.
    for width, weight, flexible in ((200, 2, True), (200, 4, True), (128, 2, False), (64, 1, False)):
        if monotonic() >= deadline:
            break
        word = search.plan(colours, width, weight, flexible, cancel, deadline)
        if word is not None and word not in seen:
            seen.add(word)
            yield word
