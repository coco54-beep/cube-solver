"""Recover a flat Mixup 3×4×4 shell with incompatible subdivisions."""
from array import array
from heapq import nsmallest
from functools import lru_cache
from time import monotonic

import numpy as np

from solver.mixup_344_shape import INVALID, ShapeSearchLimit, cut, tables
from solver.mixup_group import load_group
from solver.mixup_reduction import (composite_counts, geometry, greedy_geometry,
                                    restore_composite_layout, restore_plus_layout)


@lru_cache(maxsize=1)
def _composite_slots():
    search = tables()
    group = load_group('mixup_plus_333')
    reference = group.model.cube
    bounds = [(np.min(polygon, axis=0), np.max(polygon, axis=0))
              for home in range(len(reference.solids))
              for polygon, color in reference.placed_faces(home) if color >= 0]
    lower, upper = np.asarray(bounds).transpose(1, 0, 2)
    size = len(bounds)
    slots = np.full((int(search.shapes.max()) + 1, 3), size, dtype=np.int32)
    seen = set()
    for home, pose in zip(*np.nonzero(search.penalties == 0)):
        shape = int(search.shapes[home, pose])
        if shape in seen:
            continue
        seen.add(shape)
        panels = [polygon for polygon, color in search.model.cube.placed_faces(home, pose) if color >= 0]
        for i, polygon in enumerate(panels):
            low, high = np.min(polygon, axis=0), np.max(polygon, axis=0)
            contained = np.flatnonzero(np.all((low >= lower - 1e-7) & (high <= upper + 1e-7), axis=1))
            slots[shape, i] = contained[0] if len(contained) == 1 else size + 1
    expected = np.asarray(composite_counts(search.model.cube, group))
    return slots, expected, np.sort(expected)


def _rank_flat(shapes):
    slots, expected, distribution = _composite_slots()
    states = slots[shapes]
    size = len(expected)
    offsets = np.arange(len(shapes), dtype=np.int32)[:, None, None] * (size + 2)
    counts = np.bincount((offsets + states).ravel(), minlength=len(shapes) * (size + 2))
    counts = counts.reshape(len(shapes), size + 2)
    incorrect = np.count_nonzero(counts[:, :size] != expected, axis=1)
    imbalance = np.count_nonzero(np.sort(counts[:, :size], axis=1) != distribution, axis=1)
    return imbalance + 4 * counts[:, -1], incorrect


def restore_compatible_layout(source, prefix, flat, cancel=None):
    """Try a different route from the observed shape before widening the flat search."""
    if prefix and geometry(source.puzzle_kind).state_features(source.frames).bad:
        deadline = monotonic() + 12.

        def check():
            if cancel and cancel():
                raise InterruptedError()
            if monotonic() >= deadline:
                raise TimeoutError()
            return False

        try:
            turns, alternate, _ = greedy_geometry(source, check, seconds=10.)
            try:
                layout, work, _ = restore_composite_layout(alternate, check)
            except ValueError:
                layout, work, _ = restore_plus_layout(alternate, check)
            return turns + layout, work
        except (ValueError, TimeoutError):
            pass
    layout, work, _ = recover_flat_layout(flat, cancel)
    return prefix + layout, work


def recover_flat_layout(cube, cancel=None, *, seconds=35.):
    """Try legal shape changes until a flat candidate can be reduced."""
    search = tables()
    if search.model.state_features(cube.frames).bad:
        raise ValueError('mixup.shape_limit')
    deadline = monotonic() + seconds

    def guard():
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            raise ShapeSearchLimit()

    # A packed set keeps millions of shell hashes bounded to 32 MiB.
    slots = array('Q', [0]) * (1 << 22)
    mask = len(slots) - 1
    visits = 0

    def remember(signature):
        nonlocal visits
        signature = int(signature) or 1
        slot = signature & mask
        while slots[slot] and slots[slot] != signature:
            slot = (slot + 1) & mask
        if slots[slot]:
            return False
        slots[slot] = signature
        visits += 1
        return True

    beam = [(tuple(cube.frames), None, ())]
    try:
        for _ in range(110):
            flat, tilted = [], []
            for frames, previous, path in beam:
                guard()
                candidates = list(search.repair_candidates(frames, previous, False))
                transposed = search.transport[search.homes, frames]
                legal = np.flatnonzero(np.all(transposed != INVALID, axis=0))
                states = np.asarray([state for state, *_ in candidates], dtype=np.uint8).reshape(-1, len(frames))
                states = np.concatenate((states, transposed[:, legal].T))
                words = [word for _, word, *_ in candidates] + [search.words[i] for i in legal]
                shapes = search.shapes[search.homes, states]
                penalties = search.tilt[search.homes, states].sum(axis=1)
                hashes = search.signatures[search.homes, states].sum(axis=1)
                aligned = np.flatnonzero(penalties == 0)
                if len(aligned):
                    imbalance, incorrect = _rank_flat(shapes[aligned])
                    for i, strain, wrong in zip(aligned, imbalance, incorrect):
                        if not remember(hashes[i]):
                            continue
                        word = words[i]
                        if strain == 0:
                            guard()
                            try:
                                trial = cube.clone().apply_moves(path + word)
                                if trial.frames == tuple(states[i].tolist()):
                                    finish, work, _ = restore_composite_layout(trial, guard)
                                    return path + word + finish, work, 0
                            except ValueError:
                                pass
                        flat.append(((int(strain), int(wrong)), np.sort(shapes[i]).tobytes(), states[i], word, path))
                for i in np.flatnonzero((penalties > 0) & (penalties <= 18)):
                    if not remember(hashes[i]):
                        continue
                    rank = int(penalties[i]), int(search.mismatches[search.homes, states[i]].sum())
                    tilted.append((rank, np.sort(shapes[i]).tobytes(), states[i], words[i], path))
                if visits >= 2_200_000:
                    raise ShapeSearchLimit()
            key = lambda entry: entry[:2]
            chosen = nsmallest(10, flat, key=key) + nsmallest(24, tilted, key=key)
            if not chosen:
                break
            beam = [(tuple(row.tolist()), cut(word[-1]), prefix + word)
                    for _, _, row, word, prefix in chosen]
    except ShapeSearchLimit:
        pass
    raise ValueError('mixup.shape_limit')
