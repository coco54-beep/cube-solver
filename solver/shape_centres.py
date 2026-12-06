"""Two-phase body search that constrains visible fixed-centre orientations."""
from functools import lru_cache
from threading import Event
from time import monotonic


@lru_cache(maxsize=8)
def _distances(allowed):
    return bytes(sum(not (mask & (1 << ((state >> (2 * face)) & 3)))
                     for face, mask in enumerate(allowed))
                 for state in range(4 ** 6))


def centre_body_words(facelets, twists, allowed, seconds, cancelled, *, max_length=25):
    """Collect exact body-and-centre words without a separate orienting macro.

    Phase two cannot change the parity of a side centre in the current grip.
    Within that subgroup, each turn can correct at most one visible centre.
    """
    from solver.solver3 import _MOVE_SUFFIX, _build_cubestring, _tcubie, _tface, sv

    if cancelled():
        raise InterruptedError()
    if seconds <= 0:
        return ()
    face = _tface.FaceCube()
    if face.from_string(_build_cubestring(facelets)) != _tcubie.CUBE_OK:
        return ()
    cubies = face.to_cubie_cube()
    if cubies.verify() != _tcubie.CUBE_OK:
        return ()
    initial = sum(amount << (2 * index) for index, amount in enumerate(twists))
    distances = _distances(tuple(allowed))
    words = []

    class Probe(sv.SolverThread):
        def __init__(self, grip, duration, best):
            start = monotonic()
            super().__init__(cubies, grip % 3, grip // 3, 0, duration, start,
                             [], Event(), [best + 1])
            self.deadline = start + duration
            self.moves = tuple(int(sv.sy.conj_move[sv.N_MOVE * 16 * self.rot + m])
                               for m in range(sv.N_MOVE))
            direction = -1 if self.inv else 1
            self.turns = tuple((2 * (m // 3), direction * (1 + m % 3)) for m in self.moves)
            self.side_centres = tuple((self.turns[m][0], allowed[self.turns[m][0] // 2])
                                      for m in (3, 6, 12, 15))
            self.phases = [initial] * 12
            self.calls = 0

        def available(self):
            self.calls += 1
            if self.calls % 64 == 1:
                if cancelled():
                    raise InterruptedError()
                if monotonic() >= self.deadline:
                    self.terminated.set()
            return not self.terminated.is_set()

        def turn(self, state, move):
            shift, count = self.turns[move]
            current = (state >> shift) & 3
            return state ^ ((current ^ ((current + count) & 3)) << shift)

        def search(self, flip, twist, slice_sorted, dist, togo_phase1):
            if not self.available():
                return
            if togo_phase1 == 0:
                state = initial
                for move in self.sofar_phase1:
                    state = self.turn(state, move)
                # The paired phase-one entries ending in inverse quarter turns
                # have the same centre parities, so each takes the same branch.
                if any(not mask & (5 << ((state >> shift) & 1))
                       for shift, mask in self.side_centres):
                    return
                self.phases[0] = state
            super().search(flip, twist, slice_sorted, dist, togo_phase1)

        def search_phase2(self, corners, ud_edges, slice_sorted, dist, togo_phase2):
            if self.phase2_done or not self.available():
                return
            depth = len(self.sofar_phase2)
            if depth:
                self.phases[depth] = self.turn(self.phases[depth-1], self.sofar_phase2[-1])
            if distances[self.phases[depth]] > togo_phase2:
                return
            if togo_phase2 == 0 and slice_sorted == 0:
                moves = self.sofar_phase1 + self.sofar_phase2
                if self.inv:
                    moves = [(m // 3) * 3 + (2 - m % 3) for m in reversed(moves)]
                names = (sv.Move(self.moves[m]).name for m in moves)
                words.append(tuple(name[0] + _MOVE_SUFFIX[name[1]] for name in names))
                self.phase2_done = True
                self.terminated.set()
                return
            super().search_phase2(corners, ud_edges, slice_sorted, dist, togo_phase2)

    for grip in (0, 3, 1, 4, 2, 5):
        if cancelled():
            raise InterruptedError()
        limit = len(words[-1]) - 1 if words else max_length
        if limit < 18:
            break
        Probe(grip, seconds / 6, limit).run()
    return tuple(words)
