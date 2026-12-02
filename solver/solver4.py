"""4x4 完整求解器（降阶法）。

流程：
1. 中心还原（solve_centers）
2. 棱块配对（pair_edges）
3. Parity 检测与修复（apply_parity_fixes）
4. 降阶为 3x3 并调用 3x3 求解器（solve_3x3）

对外入口：solve_4x4(cube) / solve_4x4_facelets(facelets)，返回 SolveResult。
"""

import time
from typing import Dict, List

from cube.appearance import ROTATIONS, transform_frame
from cube.cube4 import Cube4
from cube.conversion import facelets_to_cubies
from cube.coordinates import FACE_NORMALS, WHOLE_CUBE
from cube.notation import parse_move_str, suffix_for_count
from solver.result import SolveResult, SolveStage
from solver.reduction.center_solver import CenterSolveError, solve_centers, solve_centers_variant
from solver.reduction.edge_pairing import pair_edges, edges_paired
from solver.reduction.parity import apply_parity_fixes
from solver.reduction.reduced_cube import build_reduced_facelets
from solver.solver3 import solve_3x3


def _compress_moves(moves: List[str]) -> List[str]:
    """压缩动作序列：合并相邻的同面同宽层动作（如 R R -> R2，R R' -> 空）。

    只做安全等价变换，不改变序列效果。
    """
    stacked = []  # ((label, is_wide), count)
    for m in moves:
        for tok in m.split():
            label, is_wide, count = parse_move_str(tok)
            key = (label, is_wide)
            while stacked and stacked[-1][0] == key:
                prev_count = stacked[-1][1]
                count = (prev_count + count) % 4
                stacked.pop()
            if count != 0:
                stacked.append((key, count))
    out = []
    for (label, is_wide), count in stacked:
        base = label.lower() if is_wide else label
        out.append(base + suffix_for_count(count))
    return out


def _apply_moves(cube, moves) -> None:
    """应用动作列表；兼容形如 "r2 R2"（内层切片组合）的多记号项。"""
    for m in moves:
        for tok in m.split():
            cube.apply_move(tok)


def _expand_moves(moves):
    """把可能含多记号的动作列表展开为单记号列表。

    例如 "r2 R2"（内层切片组合）会被拆成 "r2"、"R2"，
    使下游（播放动画、apply_moves）能逐条解析执行。
    """
    flat = []
    for m in moves:
        flat.extend(m.split())
    return flat


def _inner_parity(moves) -> int:
    """动作序列中内层切片 90° 转动的数量奇偶（决定 OLL parity）。

    4x4 的 OLL parity（单棱翻转）只由"内层切片 1/4 转数量"的奇偶决定；
    宽层转动 r/f/b/l/u/d 各计 1（r2 计 0），外层转动不计。经验验证：
    OLL_status == 该状态固有奇偶 ^ 中心解奇偶，命中 48/48。
    """
    p = 0
    for m in moves:
        for tok in m.split():
            _label, is_wide, count = parse_move_str(tok)
            if is_wide and count % 2 == 1:
                p ^= 1
    return p


def _wing_perm_parity(cube) -> int:
    """24 个翼块的 位置->home 置换奇偶（= 该 4x4 状态的固有 OLL parity）。

    与打乱历史无关，可直接从状态算出。把「当前翼位 p -> 该翼的 home 位」
    视为 24 个位置上的置换，其奇偶即决定配棱完成后是否必然出现单棱翻转。
    经验验证：外层转动恒为偶（位置偶置换），内层/宽层 90° 为奇，与
    _inner_parity 一致；且 OLL == 该奇偶 ^ 中心解内层奇偶（24/24）。
    """
    home_of = {p: c.home for p, c in cube.cubies.items() if len(c.stickers) == 2}
    poss = sorted(home_of)
    idx = {p: i for i, p in enumerate(poss)}
    seen = [False] * len(poss)
    p = 0
    for i in range(len(poss)):
        if seen[i]:
            continue
        j = i
        ln = 0
        while not seen[j]:
            seen[j] = True
            j = idx[home_of[poss[j]]]
            ln += 1
        p ^= (ln - 1) & 1
    return p


def _find_center_solution_with_parity(
    cube, target_parity: int, cancel_event=None, max_tries: int = 40, start: int = 1
):
    """确定性重滚出一条中心解，使 _inner_parity(解) == target_parity。

    OLL parity = 状态固有奇偶 ^ 中心解内层奇偶；配棱阶段不变。因此只要
    找到内层奇偶 == target_parity 的中心解，配棱完成后就不需要 OLL fix。
    Phase A/B 都走 seeded 下降，重滚种子即可覆盖两种奇偶；找不到返回 None。
    种子从 `start` 起尝试，避免重算已作为候选解尝试过的种子。
    """
    for s in range(start, start + max_tries):
        cm = solve_centers_variant(cube, s, cancel_event=cancel_event)
        if _inner_parity(cm) == target_parity:
            return cm
    return None


# 择优时额外尝试的等价最优中心解数量（不含默认解）。
# 默认 10 -> 共 11 条中心解参与择优。OLL parity 在配棱阶段不变，而不同
# 中心解的内层切片奇偶不同，因此更多候选能更大概率命中"OLL 为偶"的解，
# 直接省掉 ~15 步的 OLL parity 修复。
_CENTER_SELECT_EXTRA = 10
# Inner-turn pairing: wide beam is cheap per centre solution, so rank the centre
# candidates with the greedy reducer first and only beam-search the best few.
_PAIR_BEAM_WIDTH = 96
_PAIR_CANDIDATE_LIMIT = 10

# 尾段配棱 beam 参数（贪心只在最后几根易局部最优，仅对最终赢家启用一次）。
_PAIR_TAIL_WIDTH = 8
_PAIR_TAIL_NODES = 500
_PAIR_TAIL_MATCHED = 7

# 只有候选解显著优于默认解（压缩步数差 >= 该值）才切换。
_SELECT_MARGIN = 2


def _final_moves(moves, inner_turns):
    if inner_turns:
        from solver.solver_n import _compress
        return _compress(_expand_moves(moves), 4, inner_turns=True)
    return _compress_moves(moves)


def _rotated_center_routes(cube, cancel_event):
    """Try the other two choices of opposite faces for the centre tables."""
    by_normal = {normal: face for face, normal in FACE_NORMALS.items()}
    for turn in ('x', 'z'):
        rotate = WHOLE_CUBE[turn]
        work = cube.clone()
        work.apply_move(turn)
        for piece in work.cubies.values():
            piece.home = rotate(*piece.home)
        to_original = {by_normal[rotate(*normal)]: face for face, normal in FACE_NORMALS.items()}
        to_original.update({face.lower(): original.lower() for face, original in tuple(to_original.items())})
        for seed in range(1, 4):
            try:
                moves = solve_centers_variant(work, seed, cancel_event=cancel_event)
            except CenterSolveError:
                if cancel_event is not None and cancel_event.is_set():
                    raise
                break
            yield [to_original[move[0]] + move[1:] for move in moves]


def _select_reduction(cube, cancel_event=None, *, inner_turns=False):
    """在若干条等价最优中心解中，选「中心 + 配棱 + parity」最短的一条，并缓存结果。

    比较原配棱算法、尾段精搜和不同朝向的翼块交换。按降阶步数排序，
    从最短候选开始求三阶收尾，找到一个有效的收尾就停止。

    OLL parity 在配棱阶段不变、且由「状态固有奇偶 ^ 中心解内层奇偶」决定，
    因此在展开每条中心解前就能低成本预判：OLL 为偶的解优先（无需 15 步 OLL
    fix），OLL 为奇的解仅作兜底候选。配棱（含 PLL parity）仍以实际求解为准。

    返回 (center_moves, edge_moves, parity_moves_flat, solve3_moves)。
    """
    from solver.reduction.rotated_pairing import pairing_routes

    def _finish_pairing(c2, center_moves, edge_moves):
        c3 = c2.clone()
        c3.apply_moves(edge_moves)
        if not edges_paired(c3):
            raise ValueError("棱块配对失败")
        parity_moves = apply_parity_fixes(c3, cancel_event=cancel_event)
        parity_flat = _expand_moves(parity_moves)
        c3.apply_moves(parity_flat)
        red_score = len(_final_moves(
            list(center_moves) + list(edge_moves) + parity_flat, inner_turns
        ))
        return (red_score, center_moves, edge_moves, parity_flat, c3)

    def _reduce(center_moves, tail=False):
        c2 = cube.clone()
        c2.apply_moves(center_moves)
        edge_moves = pair_edges(c2, cancel_event=cancel_event,
                                tail_width=_PAIR_TAIL_WIDTH if tail else 0,
                                tail_max_nodes=_PAIR_TAIL_NODES, tail_matched=_PAIR_TAIL_MATCHED)
        return _finish_pairing(c2, center_moves, edge_moves)

    base = _wing_perm_parity(cube)
    det_cm = solve_centers(cube, cancel_event=cancel_event)
    candidates = [det_cm] + [
        solve_centers_variant(cube, seed, cancel_event=cancel_event)
        for seed in range(1, _CENTER_SELECT_EXTRA + 1)
    ]
    rotated_centres = list(_rotated_center_routes(cube, cancel_event)) if inner_turns else []
    # 若常规变体没覆盖 OLL 为偶，定向重滚一条（Phase A/B 均已 seeded，可跨越奇偶）。
    if not any((base ^ _inner_parity(cm)) == 0 for cm in candidates + rotated_centres):
        cm = _find_center_solution_with_parity(
            cube, base, cancel_event=cancel_event,
            start=_CENTER_SELECT_EXTRA + 1,
            max_tries=40 - _CENTER_SELECT_EXTRA,
        )
        if cm is not None:
            candidates.append(cm)

    # 逐条完整评分（中心 + 配棱 + parity，均已由确定性算法复现）。OLL 为奇的
    # 候选自带 ~22 步 OLL fix，评分会自然淘汰；即使全部为奇，也在其中取最优，
    # 而不是退回任意一条。
    det = _reduce(det_cm)
    best = det
    greedy = {tuple(det_cm): det[0]}
    for cm in candidates[1:]:
        cand = _reduce(cm)
        greedy[tuple(cm)] = cand[0]
        if cand[0] < best[0]:
            best = cand
    if not (best[0] < det[0] - _SELECT_MARGIN):
        best = det
    pool = [det, best]
    if _PAIR_TAIL_WIDTH > 0:
        # 尾段 beam 只对默认解与贪心最优解各重配对一次，结果加入竞争池；
        # 即使某条 beam 结果更差，贪心版本仍在池内兜底。
        pool.append(_reduce(det[1], tail=True))
        if best is not det:
            pool.append(_reduce(best[1], tail=True))
    # The short commutators and rotated swaps can leave different parity.
    # Keep both pairing paths available for each distinct centre solution.
    original_centres = set(map(tuple, candidates))
    sequences = list(dict.fromkeys(map(tuple, candidates + rotated_centres)))
    if inner_turns:
        # Rotated routes were not scored yet; rank them with the greedy reducer
        # (cheap) and only beam-search the most promising centre solutions.
        for sequence in sequences:
            if sequence not in greedy:
                try:
                    greedy[sequence] = _reduce(list(sequence))[0]
                except ValueError:
                    if cancel_event is not None and cancel_event.is_set():
                        raise
        sequences = [sequence for sequence, _ in
                     sorted(greedy.items(), key=lambda item: item[1])[:_PAIR_CANDIDATE_LIMIT]]
    for sequence in sequences:
        center_moves = list(sequence)
        c2 = cube.clone()
        c2.apply_moves(center_moves)
        short_modes = (False,) if sequence in original_centres and not inner_turns else ()
        if inner_turns:
            short_modes += (True,)
        for short in short_modes:
            routes = pairing_routes(
                c2, cancel_event, width=_PAIR_BEAM_WIDTH if inner_turns else 24,
                short_exchanges=short, limit=4 if short else 1,
            )
            for edge_moves in routes:
                try:
                    pool.append(_finish_pairing(c2, center_moves, edge_moves))
                except ValueError:
                    if cancel_event is not None and cancel_event.is_set():
                        raise

    seen = set()
    for _, cm, em, parity, reduced in sorted(pool, key=lambda route: route[0]):
        if cancel_event is not None and cancel_event.is_set():
            raise ValueError("3x3 stage cancelled")
        facelets = build_reduced_facelets(reduced)
        state = tuple(color for grid in facelets.values() for row in grid for color in row)
        if state in seen:
            continue
        seen.add(state)
        res = solve_3x3(facelets, minimize=True)
        if res.success:
            return cm, em, parity, list(res.moves)
    raise ValueError("3x3 阶段失败")


def solve_4x4(cube, cancel_event=None, progress_callback=None, *, inner_turns=False) -> SolveResult:
    """求解一个 4x4 魔方（Cube4 实例），返回带分阶段的 SolveResult。

    支持 cancel_event（threading.Event，设置后中止求解并返回失败结果）与
    progress_callback（每个阶段完成时回调 dict，含 stage / moves 等）。
    """
    t0 = time.perf_counter()
    work = cube.clone()
    stages: List[SolveStage] = []
    all_moves: List[str] = []

    def _report(stage_name: str, stage_moves: List[str]) -> None:
        if progress_callback is None:
            return
        progress_callback({
            "stage": stage_name,
            "moves": len(stage_moves),
            "total_moves": len(all_moves),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        })

    # 选择较短的降阶路线并求解剩余的三阶状态。
    try:
        if inner_turns:
            from solver.normal_shallow import solve_shallow
            moves = solve_shallow(cube, cancel_event)
            if moves is not None:
                elapsed = int((time.perf_counter() - t0) * 1000)
                return SolveResult(True, moves, 'solved', elapsed, len(moves), [])
        center_moves, edge_moves, parity_flat, solve3_moves = _select_reduction(
            cube, cancel_event=cancel_event, inner_turns=inner_turns
        )
    except InterruptedError as exc:
        return SolveResult(False, [], str(exc), int((time.perf_counter() - t0) * 1000), 0, [], 'cancelled')
    except Exception as exc:
        return SolveResult(False, [], str(exc),
                           int((time.perf_counter() - t0) * 1000), 0, stages)
    _apply_moves(work, center_moves)
    all_moves.extend(center_moves)
    stages.append(SolveStage("centers", "中心还原", center_moves))
    _report("centers", center_moves)

    _apply_moves(work, edge_moves)
    all_moves.extend(edge_moves)
    stages.append(SolveStage("edge_pairing", "棱块配对", edge_moves))
    _report("edge_pairing", edge_moves)
    if not edges_paired(work):
        return SolveResult(False, all_moves, "棱块配对失败",
                           int((time.perf_counter() - t0) * 1000),
                           len(all_moves), stages)

    _apply_moves(work, parity_flat)
    all_moves.extend(parity_flat)
    stages.append(SolveStage("parity", "OLL/PLL 特殊处理", parity_flat))
    _report("parity", parity_flat)

    _apply_moves(work, solve3_moves)
    all_moves.extend(solve3_moves)
    stages.append(SolveStage("reduced_3x3", "按3阶方式还原", solve3_moves))
    _report("reduced_3x3", solve3_moves)

    # 校验
    ok = work.is_solved()
    if ok:
        compact = _final_moves(all_moves, inner_turns)
        replay = cube.clone()
        _apply_moves(replay, compact)
        all_moves = compact if replay.is_solved() else _expand_moves(all_moves)
    elapsed = int((time.perf_counter() - t0) * 1000)
    message = "solved" if ok else "求解结果未通过最终校验"
    return SolveResult(ok, all_moves, message, elapsed, len(all_moves), stages)


def _rebuild_center_homes(cubies, color_to_face=None) -> None:
    """修正中心块 home 面。

    facelets_to_cubies 生成 cubie 时 home=pos，但中心还原求解器按 home 的
    面判定中心归属。中心块只有一个 sticker，按「颜色→面」映射反查该颜色
    所属面，并把 home 设在该面的任一标准槽位（求解器只使用 home 的面）。

    color_to_face: 若给定（dict 颜色->面字母），用该动态映射（支持中心色
    整体换面/随机配色）；否则回退到 DEFAULT_COLORS 标准配色。
    """
    from cube.colors import DEFAULT_COLORS
    from primitives import CENTER_HOMES
    if color_to_face is None:
        color_to_face = {c: f for f, c in DEFAULT_COLORS.items()}
    for cub in cubies.values():
        if len(cub.stickers) != 1:
            continue
        (color,) = cub.stickers.values()
        face = color_to_face[color]
        cub.home = CENTER_HOMES[face][0]


def _face_color_map(facelets) -> dict:
    """Use the standard scheme or a complete, legal rotation of all six faces."""
    from cube.colors import DEFAULT_COLORS
    standard = {color: face for face, color in DEFAULT_COLORS.items()}
    observed = {}
    for face, grid in facelets.items():
        m = len(grid) // 2
        cells = {grid[m - 1][m - 1], grid[m - 1][m], grid[m][m - 1], grid[m][m]}
        if len(cells) == 1:
            observed[cells.pop()] = face
    if observed.keys() == standard.keys():
        if any(all(transform_frame(rotation, FACE_NORMALS[face]) == FACE_NORMALS[observed[color]]
                   for color, face in standard.items()) for rotation in ROTATIONS):
            return observed
    return standard


def _cube_from_facelets(facelets) -> Cube4:
    """从 facelets 构造 Cube4，并按录入中心色（可整体换面）修正 home 面。"""
    cubies = facelets_to_cubies(facelets, 4)
    _rebuild_center_homes(cubies, _face_color_map(facelets))
    return Cube4(cubies)


def solve_4x4_facelets(
    facelets: Dict[str, List[List[str]]],
    cancel_event=None,
    progress_callback=None,
) -> SolveResult:
    """从 facelets 字典求解 4x4（用户录入接口）。

    支持 cancel_event 与 progress_callback（透传给 solve_4x4）。
    """
    cube = _cube_from_facelets(facelets)
    return solve_4x4(
        cube,
        cancel_event=cancel_event,
        progress_callback=progress_callback,
    )
