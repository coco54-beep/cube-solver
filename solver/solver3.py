"""Bridge between our cube model and the hkociemba two-phase 3x3 solver.

The real solver lives in kociemba-src/package_src/twophase (GPL-3.0). We wrap
it behind solve_3x3() so the rest of the project only sees SolveResult.

Notes:
- The twophase package stores its ~63 MB lookup tables in a CWD-relative folder
  (defs.FOLDER). We pin it to an absolute path under the bundle root so the
  solver works regardless of where the APK is run from, and so it loads the
  pre-generated tables instead of regenerating them (which takes ~30 min).
"""
import os
import re
import sys
import time
from threading import Event

from solver.result import SolveResult, SolveStage

# --- locate the bundled twophase package + its tables folder -----------------
_BUNDLE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_KOCIEMBA_SRC = os.path.join(_BUNDLE_ROOT, "kociemba-src", "package_src")

sys.path.insert(0, _KOCIEMBA_SRC)

import twophase.defs as defs  # noqa: E402
defs.FOLDER = os.path.join(_BUNDLE_ROOT, "twophase")  # pre-generated tables dir
import twophase.solver as sv  # noqa: E402
from twophase import cubie as _tcubie  # noqa: E402
from twophase import face as _tface  # noqa: E402

# hkociemba reads faces in this order, 9 facelets each, row-major.
_FACES = ("U", "R", "F", "D", "L", "B")

# hkociemba emits "<face><count>" tokens (1=CW, 2=180, 3=CCW); map count to our suffix.
_MOVE_SUFFIX = {"1": "", "2": "2", "3": "'"}
_MOVE_RE = re.compile(r"^([URFDLB])([123])$")


def _build_cubestring(facelets):
    """Flatten our facelets dict into hkociemba's 54-char facelet string.

    Order is U, R, F, D, L, B; within each face, row-major [r][c]. This matches
    hkociemba's Facelet reading order exactly (verified against the core model).

    颜色→面映射以录入的实际中心色为准动态建立：用户把哪种颜色放在哪个面
    中心，就以它作为该面的基准色，从而任意摆放中心色都能正确求解。
    """
    color_to_face = {}
    for face in _FACES:
        center = facelets[face][1][1]
        color_to_face[center] = face
    out = []
    for face in _FACES:
        grid = facelets[face]
        for r in range(3):
            for c in range(3):
                out.append(color_to_face[grid[r][c]])
    return "".join(out)


def _parse_solution(raw):
    """Convert hkociemba's 'U1 R3 F2 (19f)' into (success, our_moves).

    An error string (from bad input / unsolvable) has no valid move tokens and
    is reported as a failure. A solved cube returns a 0-move success.
    """
    if raw.startswith(("Error", "first cube", "second cube")):
        return False, []
    body = raw.split("(", 1)[0].strip()
    moves = []
    for tok in body.split():
        m = _MOVE_RE.match(tok)
        if not m:
            return False, []
        moves.append(m.group(1) + _MOVE_SUFFIX[m.group(2)])
    return True, moves


def verify_3x3(facelets):
    """快速校验 3x3 状态是否可解（不搜索），返回 (ok, message)。

    复用 hkociemba 的 FaceCube/CubieCube.verify()——与 solve() 在启动
    2-phase 搜索前使用的判据完全一致，因此结果权威且等价，但没有搜索开销。
    4x4 parity 检测只需知道「可解 / 翻棱 / 奇偶」，用本函数即可。
    """
    cubestring = _build_cubestring(facelets)
    fc = _tface.FaceCube()
    s = fc.from_string(cubestring)
    if s != _tcubie.CUBE_OK:
        return False, s
    cc = fc.to_cubie_cube()
    s = cc.verify()
    if s != _tcubie.CUBE_OK:
        return False, s
    return True, ""


def short_body_words(facelets, seconds, cancelled, max_length=22):
    """Collect different two-phase solves for models with visible centre twists."""
    face = _tface.FaceCube()
    if face.from_string(_build_cubestring(facelets)) != _tcubie.CUBE_OK:
        return ()
    cubies = face.to_cubie_cube()
    if cubies.verify() != _tcubie.CUBE_OK:
        return ()
    return short_cubie_words(cubies, seconds, cancelled, max_length)


def short_cubie_words(cubies, seconds, cancelled, max_length=22, *, grips=(0, 3, 1, 4, 2, 5)):
    """Collect bounded two-phase routes for a verified cubie-coordinate state."""
    words = set()

    class BodyProbe(sv.SolverThread):
        def search(self, flip, twist, slice_sorted, dist, togo_phase1):
            if cancelled():
                raise InterruptedError()
            if time.monotonic() >= self.start_time + self.timeout or len(words) >= 96:
                self.terminated.set()
                return
            super().search(flip, twist, slice_sorted, dist, togo_phase1)

        def search_phase2(self, corners, ud_edges, slice_sorted, dist, togo_phase2):
            if self.terminated.is_set() or self.phase2_done:
                return
            if togo_phase2 == 0 and slice_sorted == 0:
                self.phase2_done = True
                moves = self.sofar_phase1 + self.sofar_phase2
                if self.inv:
                    moves = [(move // 3) * 3 + (2 - move % 3) for move in reversed(moves)]
                turns = (sv.Move(sv.sy.conj_move[sv.N_MOVE * 16 * self.rot + move]).name
                         for move in moves)
                words.add(tuple(turn[0] + _MOVE_SUFFIX[turn[1]] for turn in turns))
                return
            super().search_phase2(corners, ud_edges, slice_sorted, dist, togo_phase2)

    for grip in grips:
        if len(words) >= 96:
            break
        worker = BodyProbe(cubies, grip % 3, grip // 3, 0, seconds / len(grips), time.monotonic(),
                           [], Event(), [max_length + 1])
        worker.run()
    return words


def solve_3x3(facelets, max_length=20, timeout=3.0, minimize=False):
    """Solve a 3x3 cube given as a facelets dict; return a SolveResult.

    facelets: {face: [[color, color, color], ... 3 rows]} for faces U,R,F,D,L,B.

    hkociemba 在找到「第一个 <= max_length 的解」后即返回，不做最小化，因此
    max_length=20 时常见输出正好 20、且同一状态多次求解长度有抖动。minimize=True
    时改用目标递减 (18 -> 19 -> max_length) 试探：在更小目标下若能命中（长度
    <= 目标），输出更短且更稳定；命中不了的低目标会耗尽短超时后自动升档。
    """
    t0 = time.perf_counter()
    cubestring = _build_cubestring(facelets)

    def _result(raw, success, moves):
        if success and len(moves) > 1:
            from solver.formula_finishes import shorten_3x3
            shorter = shorten_3x3(facelets, moves)
            if len(shorter) < len(moves):
                counts = {'': '1', '2': '2', "'": '3'}
                raw = ' '.join(m[0] + counts[m[1:]] for m in shorter) + f' ({len(shorter)}f)'
                moves = shorter
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return SolveResult(
            success=success,
            moves=moves,
            message=raw,
            elapsed_ms=elapsed_ms,
            move_count=len(moves),
            stages=[SolveStage("twophase", "hkociemba two-phase solver", moves)]
            if success else [],
        )

    if minimize:
        for target in (18, 19):
            if target >= max_length:
                break
            raw = sv.solve(cubestring, target, min(timeout, 0.3))
            success, moves = _parse_solution(raw)
            if success and len(moves) <= target:
                return _result(raw, success, moves)
    raw = sv.solve(cubestring, max_length, timeout)
    success, moves = _parse_solution(raw)
    return _result(raw, success, moves)
