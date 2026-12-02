"""Bounded geometry-only recovery for the Mixup Plus 3×4×4."""

from collections import defaultdict
from functools import lru_cache
from heapq import nsmallest
import json
from pathlib import Path
import random
from time import monotonic
import zlib

import numpy as np

from cube.mixup import MixupSliceMove
from solver.mixup_group import geometry_fingerprint
from solver.mixup_reduction import ReductionGeometry, geometry

KIND = 'mixup_plus_344'
TABLE_VERSION = 1
INVALID = 255


class ShapeSearchLimit(Exception):
    """The bounded search did not reach a flat shell."""


class ShapeTableUnavailable(Exception):
    """The app cannot load the optional recovery table."""


class SearchTables:
    def __init__(self):
        data = Path(__file__).with_name('data') / 'mixup_plus_344_shape.bin'
        try:
            bank = json.loads(zlib.decompress(data.read_bytes()))
        except (OSError, ValueError, zlib.error) as error:
            raise ShapeTableUnavailable() from error
        if bank.get('version') != TABLE_VERSION or bank.get('geometry') != geometry_fingerprint(KIND):
            raise ShapeTableUnavailable('Mixup shape table does not match the model')

        self.model = ReductionGeometry(KIND)
        count = len(self.model.cube.solids)
        poses = len(self.model.cube.orientations)
        self.homes = np.arange(count)
        self.shapes = np.empty((count, poses), dtype=np.uint16)
        self.tilt = np.empty((count, poses), dtype=np.uint8)
        self.penalties = np.empty((count, poses), dtype=np.uint8)
        self.mismatches = np.empty((count, poses), dtype=bool)
        self.signatures = np.empty((count, poses), dtype=np.uint64)
        random_keys = np.random.default_rng(1344).bit_generator
        keys = {}
        for home in range(count):
            for pose in range(poses):
                shape, penalty, _, _ = self.model.feature(home, pose)
                self.shapes[home, pose] = shape
                self.tilt[home, pose] = penalty // 100 * 5 + penalty % 100
                self.penalties[home, pose] = penalty
                self.mismatches[home, pose] = shape not in self.model.goals
                if shape not in keys:
                    keys[shape] = random_keys.random_raw()
                self.signatures[home, pose] = keys[shape]
        choices = [(cut, move) for cut, group in enumerate(self.model._moves) for _, move in group]
        self.moves = tuple(move for _, move in choices)
        self.move_cuts = np.asarray([cut for cut, _ in choices], dtype=np.int16)
        self.single = np.full((len(choices), count, INVALID + 1), INVALID, dtype=np.uint8)
        # Identity row is used to pad the shorter recipes in a batch.
        self.identity = len(choices)
        identity = np.full_like(self.single[:1], INVALID)
        identity[:, :, :poses] = np.arange(poses, dtype=np.uint8)
        for i, (cut, move) in enumerate(choices):
            ordinary, corners = self.model.turn_tables(move.axis, move.amount)
            for home, features in enumerate(self.model.features):
                targets = corners if self.model._corners[home] else ordinary
                self.single[i, home, :poses] = [
                    (targets[pose] if selected >> cut & 1 else pose) if allowed >> cut & 1 else INVALID
                    for pose, (_, _, allowed, selected) in enumerate(features)
                ]
        self.single = np.concatenate((self.single, identity))
        rules = bank['rules']
        self.rules = tuple(tuple(word) for _, word, _ in rules)
        self.rule_words = tuple(self.decode(word) for word in self.rules)
        self.motif_sizes = np.asarray([len(motif) for motif, _, _ in rules], dtype=np.int16)
        self.word_sizes = np.asarray(list(map(len, self.rules)), dtype=np.int16)
        self.gains = np.asarray([gain for _, _, gain in rules], dtype=np.int16)
        by_shape = defaultdict(list)
        for index, (motif, _, _) in enumerate(rules):
            for shape in motif:
                by_shape[shape].append(index)
        self.index = {shape: np.asarray(indices, dtype=np.int32) for shape, indices in by_shape.items()}
        self.coarse_count = bank['coarse_count']
        self.coarse_index = {shape: indices[indices < self.coarse_count]
                             for shape, indices in self.index.items()}
        self.recipes = self.pad(self.rules)
        self.exits = tuple(self.decode(word) for word in bank['exits'])

        transport = bank['transport']
        even = [[i] for i, move in enumerate(self.moves) if move.amount % 2 == 0]
        actions = even + transport
        self.words = tuple(self.decode(word) for word in actions)
        self.even_count = len(even)
        lookup = {word: i for i, word in enumerate(self.words)}
        self.reverse = np.asarray([lookup[invert(word)] for word in self.words])
        # Compile each transport into a per-piece transition. An invalid
        # intermediate cut propagates through every subsequent turn.
        states = np.broadcast_to(np.arange(poses, dtype=np.uint8), (len(actions), count, poses))
        for step in self.pad(actions).T:
            states = self.single[step[:, None, None], self.homes[:, None], states]
        # All actions for a piece pose are adjacent. A frontier batch can
        # reject illegal recipes before gathering the surviving whole poses.
        self.transport = np.ascontiguousarray(states.transpose(1, 2, 0))

    def pad(self, words):
        table = np.full((len(words), max(map(len, words))), self.identity, dtype=np.int16)
        for i, word in enumerate(words):
            table[i, :len(word)] = word
        return table

    def decode(self, word):
        return tuple(self.moves[i] for i in word)

    @lru_cache(maxsize=1024)
    def shortlist(self, tilted, coarse, wide=False):
        lookup = self.coarse_index if coarse else self.index
        lists = [lookup[shape] for shape in tilted if shape in lookup]
        if not lists:
            return []
        size = self.coarse_count if coarse else len(self.rules)
        counts = np.bincount(np.concatenate(lists), minlength=size)
        found = np.flatnonzero(counts)
        overlaps = counts[found]
        # Lists are already sorted by rule index. Recording the first list
        # preserves the discovery order without sorting every occurrence.
        first_list = np.empty(size, dtype=np.int16)
        for i in range(len(lists) - 1, -1, -1):
            first_list[lists[i]] = i
        limit = 96 if coarse else 1800 if wide else 480
        fit = self.motif_sizes[found] - 2 * overlaps
        if len(found) > limit:
            threshold = np.partition(fit, limit - 1)[limit - 1]
            keep = fit <= threshold
            found, overlaps, fit = found[keep], overlaps[keep], fit[keep]
        tie_order = found if wide and not coarse else first_list[found]
        order = np.lexsort((tie_order, -self.gains[found], self.word_sizes[found], -overlaps,
                            fit))
        if coarse:
            return found[order[:limit]].tolist()
        unique = {}
        for index in found[order[:limit]].tolist():
            unique.setdefault(self.rules[index], index)
        return list(unique.values())[:900 if wide else 180]

    def repair_candidates(self, frames, last, coarse, wide=False):
        """Apply the repair words and single turns as pose transitions."""
        state = np.asarray(frames, dtype=np.uint8)
        shapes = self.shapes[self.homes, state]
        tilted = tuple(shapes[self.penalties[self.homes, state] != 0].tolist())
        rules = np.asarray(self.shortlist(tilted, coarse, wide), dtype=np.intp)
        repaired = np.broadcast_to(state, (len(rules), len(state)))
        for step in self.recipes.T:
            actions = step[rules]
            if np.all(actions == self.identity):
                break
            repaired = self.single[actions[:, None], self.homes, repaired]
            valid = np.all(repaired != INVALID, axis=1)
            rules, repaired = rules[valid], repaired[valid]
            if not len(rules):
                break
        direct = self.single[:self.identity, self.homes, state]
        legal = np.all(direct != INVALID, axis=1) & np.any(direct != state, axis=1)
        if last is not None:
            legal &= self.move_cuts != self.model._range_at[last]
        states = np.concatenate((repaired, direct[legal]))
        words = [self.rule_words[i] for i in rules] + [(self.moves[i],) for i in np.flatnonzero(legal)]
        signatures = np.sort(self.shapes[self.homes, states], axis=1)
        penalties = self.penalties[self.homes, states].sum(axis=1)
        mismatches = self.mismatches[self.homes, states].sum(axis=1)
        return zip(states, words, map(bytes, signatures), penalties.tolist(), mismatches.tolist())


@lru_cache(maxsize=1)
def tables():
    return SearchTables()


def invert(word):
    return tuple(move.inverse(8) for move in reversed(word))


def cut(move):
    return move.axis, getattr(move, 'layers', ()) or (move.layer,)


def reduce_tilt(search, frames, initial, coarse, guard, checkpoint, *, wide=False, coarse_target=208):
    """Keep alternate repairs at each depth, including temporary setbacks."""
    model = search.model
    mode = 2 if coarse else 3
    rng = random.Random(109313 + mode)
    score = model.state_features(frames).bad
    signature = np.sort(search.shapes[search.homes, frames]).tobytes()
    best = (frames, None, initial)
    beam, visited = [best], {signature}
    best_at = 0
    threshold = coarse_target if coarse else 1
    if score <= threshold:
        return

    def assemble(proposal):
        child, word, prefix = proposal
        return tuple(child.tolist()), cut(word[-1]), prefix + word

    for depth in range(1200):
        following = []
        for state, last, path in beam:
            guard()
            for child, word, signature, bad, mismatches in search.repair_candidates(state, last, coarse, wide):
                if signature in visited:
                    continue
                visited.add(signature)
                if bad < score:
                    best, score, best_at = assemble((child, word, path)), bad, depth
                    checkpoint(best[2], best[0])
                    if score <= threshold:
                        return
                major, inner = divmod(bad, 100)
                rank = ((major * 4 + inner + mismatches, major * 5 + inner, mismatches)
                        if wide else (major * 5 + inner, mismatches))
                following.append((rank, rng.random(), (child, word, path)))
        if not following or depth - best_at >= 95:
            if not following and len(beam) == 1 and beam[0] == best:
                break
            best_at = depth
            visited.clear()
            beam = [best] + [assemble(item[2]) for item in nsmallest(20, following, key=lambda item: item[:2])]
        else:
            beam = [assemble(item[2]) for item in nsmallest(44 if wide else 32, following,
                                                            key=lambda item: item[:2])]
        if len(visited) > 160000:
            visited.clear()


def expand(search, frontier, previous, costs, guard):
    """Apply batches of legal transport words to the one-tilt frontier."""
    action_count = len(search.words)
    for start in range(0, len(frontier), 8):
        guard()
        end = min(start + 8, len(frontier))
        limit = action_count if start < 96 else search.even_count
        transitions = search.transport[search.homes, frontier[start:end], :limit]
        legal = np.all(transitions != INVALID, axis=1)
        legal &= search.reverse[:limit] != previous[start:end, None]
        parents, actions = np.nonzero(legal)
        if not len(actions):
            continue
        states = transitions[parents, :, actions]
        one_tilt = search.tilt[search.homes, states].sum(axis=1) == 1
        parents, actions, states = parents[one_tilt], actions[one_tilt], states[one_tilt]
        signatures = search.signatures[search.homes, states].sum(axis=1)
        scores = costs[search.homes, states].sum(axis=1) * 2048 + ((signatures >> 27) & 2047)
        yield parents + start, actions, states, signatures.tolist(), scores.tolist()


def last_tilt_repairs(search, frames, guard):
    """Meet the current shell with shells one repair away from flat."""
    model = search.model
    start = model.cube.frames
    seen = [{}, {}]
    roots, exits = [], []
    for word in search.exits:
        guard()
        state, features = start, model.state_features(start)
        for move in invert(word):
            result = model.apply(state, features, move)
            if result is None:
                break
            state, features = result
        else:
            if features.bad == 1:
                signature = int(search.signatures[search.homes, state].sum())
                if signature not in seen[1]:
                    seen[1][signature] = len(roots)
                    roots.append(state)
                    exits.append(word)
    if not roots:
        return None

    seen[0][int(search.signatures[search.homes, frames].sum())] = 0
    source_shapes = frozenset(search.shapes[search.homes, frames])
    root_shapes = [frozenset(search.shapes[search.homes, state]) for state in roots]
    nearest = sorted(root_shapes, key=lambda shapes: len(shapes - source_shapes))[:14]
    target_shapes = set().union(*nearest)
    costs = [~np.isin(search.shapes, tuple(target_shapes)), ~np.isin(search.shapes, tuple(source_shapes))]
    frontier = [np.asarray([frames], dtype=np.uint8), np.asarray(roots, dtype=np.uint8)]
    indices = [np.arange(len(rows), dtype=np.int32) for rows in frontier]
    previous = [np.full(len(rows), -1, dtype=np.int32) for rows in frontier]
    layers = [[], []]
    offsets = [1, len(roots)]

    def trace(side, index):
        words = []
        for offset, parents, actions in reversed(layers[side]):
            if index >= offset:
                position = index - offset
                words.append(search.words[actions[position]])
                index = parents[position]
        return tuple(move for word in reversed(words) for move in word), index

    for depth in range(250):
        side = depth % 2
        other = 1 - side
        states, parents, actions, scores = [], [], [], []
        offset = offsets[side]
        for batch in expand(search, frontier[side], previous[side], costs[side], guard):
            batch_parents, batch_actions, batch_states, signatures, batch_scores = batch
            for p, action, state, signature, score in zip(
                    batch_parents, batch_actions, batch_states, signatures, batch_scores):
                if signature in seen[side]:
                    continue
                ident = offset + len(actions)
                seen[side][signature] = ident
                parents.append(indices[side][p])
                actions.append(action)
                if signature in seen[other]:
                    layers[side].append((offset, parents, actions))
                    match = seen[other][signature]
                    forward, _ = trace(0, ident if side == 0 else match)
                    backward, root = trace(1, match if side == 0 else ident)
                    layers[side].pop()
                    yield forward + invert(backward) + exits[root]
                states.append(state)
                scores.append(score)
        if not states or sum(map(len, seen)) > 620000:
            break
        actions = np.asarray(actions, dtype=np.int16)
        layers[side].append((offset, np.asarray(parents, dtype=np.int32), actions))
        offsets[side] += len(actions)
        take = np.argsort(scores)[:256]
        frontier[side] = np.asarray(states)[take]
        indices[side] = (offset + take).astype(np.int32)
        previous[side] = actions[take]
def restore(cube, cancel=None, seconds=50., checkpoint=None, alternatives=None,
            *, wide=False, coarse_target=208):
    """Find a flat shell from the current pose, within the recovery budget."""
    deadline = monotonic() + seconds

    def guard():
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            raise ShapeSearchLimit()

    best_path, best_frames = (), tuple(cube.frames)
    first_flat = None

    def retain(path, frames):
        nonlocal best_path, best_frames
        best_path, best_frames = path, frames

    def replay(path):
        try:
            return cube.clone().apply_moves(path)
        except ValueError:
            return None

    try:
        guard()
        search = tables()
        if search.model.state_features(best_frames).bad > coarse_target:
            reduce_tilt(search, best_frames, best_path, True, guard, retain,
                        wide=wide, coarse_target=coarse_target)
        if search.model.state_features(best_frames).bad > 1:
            reduce_tilt(search, best_frames, best_path, False, guard, retain, wide=wide)
        if search.model.state_features(best_frames).bad == 1:
            near_flat = replay(best_path)
            if near_flat is not None and near_flat.frames == best_frames:
                seen = set()
                for path in last_tilt_repairs(search, best_frames, guard):
                    try:
                        work = near_flat.clone().apply_moves(path)
                    except ValueError:
                        continue
                    if search.model.state_features(work.frames).bad or work.frames in seen:
                        continue
                    seen.add(work.frames)
                    word = best_path + path
                    if first_flat is None:
                        first_flat = word, work, True
                        if alternatives is None:
                            return first_flat
                        deadline = min(deadline, monotonic() + 2.75)
                    else:
                        alternatives.append((word, work))
                        if len(alternatives) >= 6:
                            break
    except InterruptedError:
        if checkpoint is not None:
            if first_flat is not None:
                word, work, _ = first_flat
                checkpoint(word, work.frames)
            else:
                work = replay(best_path)
                if work is not None and work.frames == best_frames:
                    checkpoint(best_path, best_frames)
                else:
                    checkpoint((), cube.frames)
        raise
    except ShapeSearchLimit:
        pass
    if first_flat is not None:
        return first_flat
    work = replay(best_path)
    if work is None or work.frames != best_frames:
        return (), cube.clone(), False
    # A timeout can occur before the optional tables have been loaded.
    return best_path, work, not geometry(KIND).state_features(work.frames).bad


def restore_adaptive(cube, cancel, seconds, checkpoint, alternatives):
    """Try alternate ways to reach the last few tilted pieces."""
    deadline = monotonic() + seconds
    first = restore(cube, cancel, seconds=min(16., seconds), checkpoint=checkpoint,
                    alternatives=alternatives)
    if first[2] or monotonic() >= deadline:
        return first
    if checkpoint is not None:
        checkpoint(first[0], first[1].frames)

    prefix, work, _ = first
    model = tables().model

    def compare(entry, setup, trials):
        nonlocal prefix, work
        word, candidate, flat = entry
        if model.state_features(candidate.frames).bad < model.state_features(work.frames).bad:
            prefix, work = setup + word, candidate
            if checkpoint is not None:
                checkpoint(prefix, work.frames)
        if flat:
            alternatives.extend((setup + tail, shell) for tail, shell in trials)
            return setup + word, candidate, True
        return None

    # Restart near the first substantial improvement, before the narrow
    # search has committed to a hard-to-repair layout.
    short_prefix, anchor, _ = restore(cube, cancel, seconds=min(4., deadline - monotonic()))
    if monotonic() < deadline:
        trials = []
        wide = restore(anchor, cancel, seconds=min(8., deadline - monotonic()),
                       alternatives=trials, wide=True)
        result = compare(wide, short_prefix, trials)
        if result is not None:
            return result

    if monotonic() < deadline:
        trials = []
        # The coarse catalogue sometimes has a route past a cluster the
        # fine search cannot move. Let it clear all large tilts first.
        coarse = restore(cube, cancel, seconds=deadline - monotonic(),
                         alternatives=trials, coarse_target=20)
        result = compare(coarse, (), trials)
        if result is not None:
            return result

    remaining = deadline - monotonic()
    if remaining <= 0:
        return prefix, work, False

    def retain(tail, frames):
        if checkpoint is not None:
            checkpoint(prefix + tail, frames)

    trials = []
    tail, work, flat = restore(work, cancel, seconds=remaining, checkpoint=retain, alternatives=trials)
    alternatives.extend((prefix + turns, shell) for turns, shell in trials)
    return prefix + tail, work, flat


def restore_regripped(cube, cancel=None, *, seconds=16.):
    """Try repair words from the opposite orientation of a split face."""
    axis = 2
    layers = tuple(range(len(tables().model.cuts[axis]) + 1))
    setup = (MixupSliceMove(axis, 0, 4, layers),)
    start = cube.clone().apply_moves(setup)
    deadline = monotonic() + seconds
    prefix, work, flat = restore(start, cancel, seconds=min(7., seconds), coarse_target=20)
    remaining = deadline - monotonic()
    if not flat and remaining > 0:
        tail, work, flat = restore(work, cancel, seconds=remaining, wide=True)
        prefix += tail
    return setup + prefix, work, flat
