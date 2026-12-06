"""5x5 求解器（降阶还原法：中心还原 → 棱降阶 → 降阶 3x3 → 回放）。

管线（stages）：
1. solve_centers5   —— 中心按颜色归面（冻结的中心求解库）。
2. reduce_edges     —— reference ref5 管线：配翼 + 末段宏级 A* 规划，
                       使 12 条逻辑棱（每条 1 中棱 + 2 翼）全部 complete。
3. fix_middle_orientation —— 消除「中棱相对翼内部翻转」，使 tredge 内部朝向一致
                       （否则虚拟 3x3 会掩盖该缺陷、回放后仍不复原）。
4. build_reduced_facelets —— 把「中心归面 + 12 条配齐 + 朝向一致」的 5x5 折叠为 3x3。
5. solve_3x3        —— hkociemba 两阶段求解该 3x3。
6. 回放 —— 3x3 的 URFDLB 外层动作（与 5x5 同名外层等效）直接施加到 5x5。

棱降阶阶段使用已验证的 reference 宏级规划器（见 `solver/reduction/ref5/`）。
公开接口在快速配棱预算耗尽后，接独立轨道交换子算法；物理中层奇偶差在
真实模型上修复，最终对原始输入回放。旧阶梯重试仅保留给私有参考接口。
"""

from typing import Dict, List

import time

from cube.cube5 import Cube5
from cube.conversion import cubies_to_facelets, facelets_to_cubies
from solver.result import SolveResult, SolveStage

from solver.center5 import solve_centers5, solve_centers5_color
from solver.center5.orbits import kind_of_position
from solver.edge5.state import centers_are_color_solved
from solver.reduction.ref5 import reduce5 as ref5_reduce
from solver.reduction.ref5 import middle_orient_fix as ref5_mof
from solver.reduction.ref5.reduce5 import me as ref5_me
from solver.reduction.ref5.simplify_moves import simplify_moves
from solver.reduction.reduced_cube5 import build_reduced_facelets
from solver.solver3 import solve_3x3


def _replay(cube: Cube5, moves) -> None:
    for mv in moves:
        cube.apply_move(mv)


def _emit(progress_callback, stage=None, progress=None, label=None) -> None:
    """向 UI 上报求解进度（后台线程调用；异常不得影响求解）。"""
    if progress_callback is None:
        return
    payload = {}
    if stage is not None:
        payload["stage"] = stage
    if progress is not None:
        payload["progress"] = progress
    if label is not None:
        payload["label"] = label
    try:
        progress_callback(payload)
    except Exception:
        pass


_SOLVED5: Cube5 = None


def _solved5() -> Cube5:
    global _SOLVED5
    if _SOLVED5 is None:
        _SOLVED5 = Cube5.solved()
    return _SOLVED5


def _center_cubies(cube: Cube5):
    return [(pos, cb) for pos, cb in cube.cubies.items() if len(cb.stickers) == 1]


def _center_homes_consistent(cube: Cube5) -> bool:
    """中心 home 是否可信：home 位置在复原态的贴纸颜色 == 当前贴纸颜色。"""
    solved = _solved5()
    for _pos, cb in _center_cubies(cube):
        scb = solved.cubies.get(cb.home)
        if scb is None or len(scb.stickers) != 1:
            return False
        (col,) = cb.stickers.values()
        if list(scb.stickers.values())[0] != col:
            return False
    return True


def _rebuild_center_homes(cube: Cube5) -> None:
    """为 5x5 中心按 (轨道, 颜色) 分桶赋予互异 home（facelets 重建的 cube 需要）。"""
    buckets = {}
    for pos, cb in _center_cubies(_solved5()):
        (col,) = cb.stickers.values()
        buckets.setdefault((kind_of_position(pos), col), []).append(pos)
    for k in buckets:
        buckets[k].sort()
    for pos, cb in _center_cubies(cube):
        (col,) = cb.stickers.values()
        cb.home = buckets[(kind_of_position(pos), col)].pop()


def _face_center_color_map(cube: Cube5):
    """当前各面中心贴纸色 -> 该面标准色 的映射；已是标准配色时返回 None。

    5x5 若被 3 层转（或切片）打乱，六个固定面心会被置换。此时以「各面中心
    当前的颜色」为目标配色重新贴色，即可把中心面视为已对齐，再用原降阶流程
    求解，最终得到六面纯色（固定面心的位置可能非原位）。
    """
    fx = cubies_to_facelets(cube.cubies, cube.n)
    solved_fx = cubies_to_facelets(_solved5().cubies, cube.n)
    mid = cube.n // 2
    mapping = {fx[f][mid][mid]: solved_fx[f][mid][mid] for f in fx}
    if all(k == v for k, v in mapping.items()):
        return None
    return mapping


def _relabel_centers(cube: Cube5, mapping) -> Cube5:
    """按映射重贴全部颜色，得到「中心已对齐」的等价 cube。"""
    fx = cubies_to_facelets(cube.cubies, cube.n)
    new_fx = {f: [[mapping[c] for c in row] for row in grid]
              for f, grid in fx.items()}
    return Cube5(facelets_to_cubies(new_fx, cube.n))


def _swap_two_center_homes(cube: Cube5) -> bool:
    """交换两个同 (轨道, 颜色) 中心的 home：翻转中心置换奇偶（用于修 odd-d）。"""
    groups = {}
    for pos, cb in _center_cubies(cube):
        (col,) = cb.stickers.values()
        groups.setdefault((kind_of_position(pos), col), []).append(cb)
    for g in groups.values():
        if len(g) >= 2:
            g[0].home, g[1].home = g[1].home, g[0].home
            return True
    return False


# 一次中层 90° 转会把 6 个固定面心的置换奇偶取反（4-cycle）。3 层转/切片打乱
# 使固定面心被置换；若为奇置换，降阶出的虚拟 3x3 会出现「棱角置换奇偶不一致」，
# 而 relabel 只统一颜色、无法消除该奇偶。逐个试这些翻转即可。
_CENTER_PARITY_FLIPS: List[str] = ["M", "M'", "E", "E'", "S", "S'"]


def _with_prefix(prefix: str, result: SolveResult) -> SolveResult:
    """把一步前缀（如中心奇偶翻转 M）并入结果的动作序列。"""
    stages = [SolveStage("center_parity", "中心奇偶翻转", [prefix])] + list(result.stages)
    return SolveResult(
        result.success,
        [prefix] + list(result.moves),
        result.message,
        result.elapsed_ms,
        result.move_count + 1,
        stages,
    )


# 私有参考路线的末段阶梯（公开接口改用轨道算法）：整条回退链全部失败时逐级加大
# 配棱变体数 + 末段 A* 预算，并带硬超时（ensure 不挂死）。正常状态走第一档
# 即完成，其余档位仅在疑难状态兜底，且超时后立即放弃（仍失败则如实上报）。
_REDUCE_ESCALATION: List[dict] = [
    dict(iters=150000, max_candidates=40, pair_variants=25, seed_offset=0),
    dict(iters=400000, max_candidates=60, pair_variants=50, seed_offset=5000003),
    dict(iters=900000, max_candidates=90, pair_variants=80, seed_offset=15000019),
]

# 阶梯总超时（秒）：兜底最多在这个硬上限内尝试，防止低端机/测试挂死。
_REDUCE_FALLBACK_DEADLINE: float = 45.0


def _reduce_edges_escalate(work, cancel_event, progress_callback, deadline: float):
    """阶梯兜底：逐档加大预算对完整管线重试 `_solve_once`，返回首个成功 SolveResult。

    只在本函数内逐档递增，档间共享 `deadline`（超时立即放弃），确保不挂死。
    `work` 为已重贴色/重建 center home 的 cube；每次 `_solve_once` 会克隆，故可复用。
    """
    for eff in _REDUCE_ESCALATION:
        if cancel_event is not None and cancel_event.is_set():
            return None
        if time.monotonic() >= deadline:
            break
        res = _solve_once(work.clone(), cancel_event, progress_callback,
                          reduce_kwargs=eff, reduce_deadline=deadline)
        if res.success:
            return res
    return None


def _moves_in_input_frame(tokens, turn):
    """Express a rotated ordinary 5×5 solution in the user's starting frame."""
    from cube.coordinates import FACE_AXIS_SIGN, FACE_NORMALS, WHOLE_CUBE
    from cube.ghost import band_token, custom_move
    from cube.middle_slice import slice_turns
    from cube.notation import parse_move_full, suffix_for_count

    rotation = WHOLE_CUBE[turn]
    original = {rotation(*normal): face for face, normal in FACE_NORMALS.items()}
    faces = {face: original[normal] for face, normal in FACE_NORMALS.items()}
    axes = [FACE_AXIS_SIGN[faces[face]] for face in 'RUF']
    for token in tokens:
        if token.startswith('@B'):
            _, (axis, layers), angle = custom_move(token)
            original_axis, sign = axes[axis]
            yield band_token(original_axis, tuple(sign * layer for layer in layers), sign * angle)
        elif token[0] in 'MES':
            axis, count = slice_turns(token)
            original_axis, sign = axes['xyz'.index(axis)]
            yield 'MES'[original_axis] + suffix_for_count((sign * count) % 4)
        else:
            face, width, count = parse_move_full(token)
            yield (str(width) if width > 1 else '') + faces[face] + suffix_for_count(count)


def _rotated_orbit_route(cube, turn, cancel_event):
    from solver.solver_n import solve_nxn

    work = cube.clone()
    work.apply_move(turn)
    result = solve_nxn(work, cancel_event, direct_inner_turns=True)
    if result.success:
        result.moves = list(_moves_in_input_frame(result.moves, turn))
        for stage in result.stages:
            stage.moves = list(_moves_in_input_frame(stage.moves, turn))
    return result


_CENTRE_GUIDED_MIN_LENGTH = 165


def solve_5x5(cube: Cube5, cancel_event=None, progress_callback=None, *, inner_turns=False) -> SolveResult:
    started=time.perf_counter()
    def cancelled():
        return cancel_event is not None and cancel_event.is_set()
    def finish(result):
        result.elapsed_ms=int((time.perf_counter()-started)*1000)
        return result
    if cancelled():return finish(SolveResult(False,[],'nxn.cancelled',0,0,[]))
    if cube is None:return _solve_5x5(cube,cancel_event,progress_callback)
    if cube.is_solved():return finish(SolveResult(True,[],'',0,0,[]))
    if inner_turns:
        from solver.normal_shallow import solve_shallow
        try:
            moves = solve_shallow(cube, cancel_event)
        except InterruptedError:
            return finish(SolveResult(False, [], 'nxn.cancelled', 0, 0, [], 'cancelled'))
        if moves is not None:
            return finish(SolveResult(True, moves, '', 0, len(moves), []))
    try:
        baseline=_solve_5x5(cube,cancel_event,progress_callback,fast_only=True)
    except Exception as exc:
        baseline=SolveResult(False,[],str(exc),0,0,[])
    if cancelled():return finish(SolveResult(False,[],'nxn.cancelled',0,0,[]))
    if not baseline.success:
        _emit(progress_callback,label='solver.continuing',progress=0.)
    from solver.solver_n import _compress, solve_nxn

    def solve_by_orbits(direct, *, guide_wings=False):
        try:
            callback = progress_callback if not baseline.success and not guide_wings else None
            return solve_nxn(cube, cancel_event, callback,
                             direct_inner_turns=direct, guide_five_wings=guide_wings)
        except Exception as exc:
            return SolveResult(False, [], str(exc), 0, 0, [])

    candidate = solve_by_orbits(inner_turns)
    if inner_turns and not candidate.success and not cancelled():
        candidate = solve_by_orbits(False)
    if cancelled():return finish(SolveResult(False,[],'nxn.cancelled',0,0,[]))
    plans = []

    def consider(result):
        if not result.success:
            return
        if inner_turns:
            compact = _compress(result.moves, 5, inner_turns=True)
            if len(compact) < len(result.moves):
                plans.append((compact, result))
        plans.append((result.moves, result))

    consider(baseline)
    consider(candidate)
    if inner_turns and plans:
        # Recheck the complete step count after each frame. A route in the
        # 170–174 range can still lose many more turns in the other frame.
        for turn in ('x', 'z'):
            if min(len(word) for word, _ in plans) < 170:
                break
            if cancelled():
                return finish(SolveResult(False, [], 'nxn.cancelled', 0, 0, []))
            _emit(progress_callback, label='solver.continuing', progress=.98)
            consider(_rotated_orbit_route(cube, turn, cancel_event))
        if min(len(word) for word, _ in plans) >= _CENTRE_GUIDED_MIN_LENGTH:
            if cancelled():
                return finish(SolveResult(False, [], 'nxn.cancelled', 0, 0, []))
            _emit(progress_callback, label='solver.continuing', progress=.98)
            consider(solve_by_orbits(True, guide_wings=True))
    for moves, result in sorted(plans, key=lambda plan: len(plan[0])):
        replay=cube.clone()
        try:
            for move in moves:
                if cancelled():return finish(SolveResult(False,[],'nxn.cancelled',0,0,[]))
                replay.apply_move(move)
        except ValueError:
            continue
        if replay.is_solved():
            if moves != result.moves:
                result.moves = moves
                result.move_count = len(moves)
                if result.message:
                    result.message = f"已还原，共 {len(moves)} 步"
            return finish(result)
    if candidate.success or baseline.success:
        return finish(SolveResult(False,[],'nxn.error.replay',0,0,[]))
    return finish(candidate)


def _solve_5x5(cube: Cube5, cancel_event=None, progress_callback=None,
               fast_only=False) -> SolveResult:
    """求解 5x5。返回 SolveResult（moves 为全部阶段动作的拼接）。

    若中心 home 不可信（如由 facelets 重建、home==pos），先按颜色/轨道重建；
    首解失败时交换两个同色中心 home 再解一次（修正中棱朝向 GF(2) 奇偶）。
    """
    if cube is None:
        return SolveResult(False, [], "cube 为 None", 0, 0,
                           [SolveStage("not_implemented", "cube 为 None")])

    work = cube.clone()
    # 先按当前各面中心重贴配色：固定面心被置换（3 层转/切片打乱）时，
    # 等价于「先把中心面对齐」，之后走原降阶流程，最终解成六面纯色。
    mapping = _face_center_color_map(work)
    if mapping is not None:
        work = _relabel_centers(work, mapping)
    if not _center_homes_consistent(work):
        _rebuild_center_homes(work)

    result = _solve_once(work, cancel_event, progress_callback,
                         reduce_deadline=time.monotonic()+5. if fast_only else None)
    if result.success:
        return result
    if fast_only:
        # The public solver continues with independent orbit algorithms.
        # Repeating the same limited pairing search cannot prove no solution.
        return result

    # 同色等价中心求解会改变棱状态，棱降阶 oracle 对部分状态不完整；
    # 失败时用精确 home 中心重解一遍（精确中心的棱状态始终可降阶）。
    result_exact = _solve_once(work.clone(), cancel_event, progress_callback,
                               prefer_exact_centers=True)
    if result_exact.success:
        return result_exact

    trial = work.clone()
    if _swap_two_center_homes(trial):
        result2 = _solve_once(trial, cancel_event, progress_callback,
                              force_center=True, prefer_exact_centers=True)
        if result2.success:
            return result2

    # 中心奇偶回退：3 层转/切片打乱会置换 6 个固定面心；若为奇置换，虚拟 3x3
    # 会「棱角置换奇偶不一致」，relabel 无法消除。施加一次中层 90° 转翻转中心
    # 置换奇偶、重解中心后再降阶即可（实测可解出任意合法 5x5 状态）。
    for flip in _CENTER_PARITY_FLIPS:
        trial = work.clone()
        trial.apply_moves([flip])
        result3 = _solve_once(trial, cancel_event, progress_callback)
        if result3.success:
            return _with_prefix(flip, result3)

    # 末段兜底阶梯：前面整条链全部失败（很罕见）时，逐级加大配棱变体数与
    # 末段 A* 预算，并用硬超时兜底，保证不挂死、尽力可解。
    deadline = time.monotonic() + _REDUCE_FALLBACK_DEADLINE
    res_esc = _reduce_edges_escalate(work, cancel_event, progress_callback, deadline)
    if res_esc is not None:
        return res_esc
    return result


def _solve_once(cube: Cube5, cancel_event=None, progress_callback=None,
                force_center: bool = False,
                prefer_exact_centers: bool = False,
                reduce_kwargs: dict = None,
                reduce_deadline: float = None) -> SolveResult:
    work = cube.clone()
    all_moves: List[str] = []

    # ---- stage 1: 中心还原（仅当中心颜色未归面时才求解，避免无谓拆棱）----
    center_moves: List[str] = []
    center_msg = ""
    _emit(progress_callback, "centers", 0.05, "stage.centers")
    if centers_are_color_solved(work) and not force_center:
        center_msg = "中心颜色已归面，跳过"
        _emit(progress_callback, "centers", 0.45)
    else:
        def _center_prog(payload):
            done = payload.get("done", 0)
            total = max(1, payload.get("total", 2))
            _emit(progress_callback, "centers", 0.05 + 0.40 * done / total,
                  "stage.centers")

        # 优先同色等价求解（更快）；失败或无收益时回退精确 home 求解。
        cr = (None if prefer_exact_centers
              else solve_centers5_color(work, progress_callback=_center_prog))
        if cr is None or not cr.success:
            cr = solve_centers5(work)
        _emit(progress_callback, "centers", 0.45)
        if not cr.success:
            return SolveResult(False, [], "中心还原失败: %s" % cr.message, 0, 0,
                               [SolveStage("solve_centers5", cr.message, list(cr.moves))])
        _replay(work, cr.moves)
        all_moves.extend(cr.moves)
        center_moves = list(cr.moves)
        center_msg = cr.message
        if not centers_are_color_solved(work):
            return SolveResult(False, [], "中心还原后校验失败", 0, len(all_moves),
                               [SolveStage("solve_centers5", cr.message, list(cr.moves))])

    # ---- stage 2: 棱降阶（配翼 + 末段宏级规划；reference ref5 管线）----
    def _reduce_prog(payload):
        vi = payload.get("variant", 0)
        vn = max(1, payload.get("variants", 1))
        _emit(progress_callback, "edge_pairing", 0.45 + 0.45 * vi / vn,
              "stage.edge_pairing")

    emoves, einfo = ref5_reduce.reduce_edges(
        work, progress_callback=_reduce_prog,
        **(reduce_kwargs or {}), deadline=reduce_deadline)
    _emit(progress_callback, "edge_pairing", 0.90, "stage.edge_pairing")
    if emoves is None:
        msg = "棱降阶失败: %s" % einfo.get("note", "未知")
        return SolveResult(
            False, all_moves, msg, 0, len(all_moves),
            [SolveStage("center", center_msg, center_moves),
             SolveStage("reduce_edges", msg, [])],
        )
    ref5_me.apply_macro(work, emoves)
    all_moves.extend(emoves)

    # ---- stage 2b: 中棱朝向修正（消除中棱相对翼的内部翻转）----
    _emit(progress_callback, "orient", 0.92, "stage.orient")
    fix_moves, finfo = ref5_mof.fix_middle_orientation(work)
    if fix_moves is None:
        msg = "中棱朝向修正失败: %s" % finfo.get("error", "未知")
        return SolveResult(
            False, all_moves, msg, 0, len(all_moves),
            [SolveStage("center", center_msg, center_moves),
             SolveStage("reduce_edges", "降阶完成", list(emoves))],
        )
    if fix_moves:
        ref5_me.apply_macro(work, fix_moves)
        all_moves.extend(fix_moves)

    # ---- stage 3: 降阶 3x3 ----
    _emit(progress_callback, "reduced_3x3", 0.95, "stage.reduced_3x3")
    facelets = build_reduced_facelets(work)
    r3 = solve_3x3(facelets)
    if not r3.success:
        return SolveResult(False, all_moves, "降阶 3x3 求解失败: %s" % r3.message,
                           0, len(all_moves),
                           [SolveStage("center", center_msg, center_moves),
                            SolveStage("reduce_edges", "降阶完成", list(emoves)),
                            SolveStage("orient", "朝向修正", list(fix_moves))])

    # ---- stage 4: 回放 3x3 动作到 5x5 ----
    _replay(work, r3.moves)
    all_moves.extend(r3.moves)

    # ---- stage 5: 整段物理层化简（跨阶段抵消），并回放校验 ----
    simplified = simplify_moves(all_moves, cube.n)
    check = cube.clone()
    check.apply_moves(simplified)
    solved = check.is_solved()
    _emit(progress_callback, "reduced_3x3", 1.0, "stage.done")

    return SolveResult(
        solved, simplified,
        "%s，共 %d 步（中心 %d + 棱降阶 %d + 朝向 %d + 3x3 %d，化简前 %d）" % (
            "已还原" if solved else "回放校验未完全还原",
            len(simplified), len(center_moves), len(emoves), len(fix_moves),
            len(r3.moves), len(all_moves)
        ),
        0, len(simplified),
        [SolveStage("center", center_msg, center_moves),
         SolveStage("reduce_edges", "降阶完成", list(emoves)),
         SolveStage("orient", "朝向修正", list(fix_moves)),
         SolveStage("reduce_3x3", "降阶求解", list(r3.moves))],
    )


def solve_5x5_facelets(
    facelets: Dict[str, List[List[str]]],
    cancel_event=None,
    progress_callback=None,
) -> SolveResult:
    """从 facelets 字典求解 5x5（构造 Cube5 后走 solve_5x5）。"""
    from cube.conversion import facelets_to_cubies
    cubies = facelets_to_cubies(facelets, 5)
    cube = Cube5(cubies)
    return solve_5x5(cube, cancel_event=cancel_event, progress_callback=progress_callback)
