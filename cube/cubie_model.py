"""Cubie 与 BaseCube：魔方逻辑状态与转动引擎。

Cubie 数据:
    home:     已还原状态时的 3D 坐标 (tuple[int,int,int])
    pos:      当前 3D 坐标 (tuple[int,int,int])
    stickers: dict[方向向量(tuple) -> 颜色(str)]
              方向向量是该面 sticker 的法线方向 (单位向量)

转动逻辑 (apply_move):
    x/y/z 整体转动: 对所有 cubie 施加 WHOLE_CUBE 旋转。
    面转动: 按 FACE_AXIS_SIGN 选层 (pos[n_axis] in layer_values)，
            对选中 cubie 的 pos 与每个 sticker 方向向量施加 TURNS 旋转。
    180/270 度: 循环 count 次 (每次90度顺时针)。
"""

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from cube.coordinates import (
    FACE_AXIS_SIGN,
    FACE_NORMALS,
    TURNS,
    WHOLE_CUBE,
    coord_values,
    layer_values,
)
from cube.notation import parse_move_full

Coord = Tuple[int, int, int]


@dataclass
class Cubie:
    home: Coord
    pos: Coord
    stickers: Dict[Tuple, str]
    # Optional rigid shell frame for curved/unequal cube variants. Normal
    # cubes leave this unset and keep the original lightweight turn path.
    appearance_frame: tuple = None

    @property
    def piece_type(self) -> str:
        """按 sticker 数量判定: 3=角, 2=棱, 1=中心。"""
        k = len(self.stickers)
        if k == 3:
            return "corner"
        if k == 2:
            return "edge"
        if k == 1:
            return "center"
        return "unknown"

    def clone(self):
        return Cubie(
            home=self.home,
            pos=self.pos,
            stickers=dict(self.stickers),
            appearance_frame=self.appearance_frame,
        )


def build_solved_cube(n: int, colors: Dict[str, str]) -> Dict[Coord, Cubie]:
    """构建已还原魔方。

    遍历所有 3D 坐标，对每个坐标检查 6 个面方向：
    若 pos[axis] == sign*maxc，则贴该面中心颜色。
    无 sticker 的内部块不建 cubie。

    返回 dict: pos -> Cubie (已还原时 home == pos)。
    """
    from cube.coordinates import coord_values, get_d_maxc

    d, maxc = get_d_maxc(n)
    vals = coord_values(n)

    # 面方向检测: (axis, sign, face)
    face_dirs = []
    for face, (n_axis, n_sign) in FACE_AXIS_SIGN.items():
        normal = FACE_NORMALS[face]
        face_dirs.append((n_axis, n_sign, normal, face))

    cubies: Dict[Coord, Cubie] = {}
    for x in vals:
        for y in vals:
            for z in vals:
                pos = (x, y, z)
                stickers: Dict[Tuple, str] = {}
                for axis, sign, normal, face in face_dirs:
                    if pos[axis] == sign * maxc:
                        stickers[normal] = colors[face]
                if stickers:
                    cubies[pos] = Cubie(home=pos, pos=pos, stickers=stickers)
    return cubies


class BaseCube:
    """魔方逻辑状态基类。"""

    size: int = 3
    supports_inner_bands = False

    def __init__(self, cubies: Dict[Coord, Cubie]):
        self.cubies = cubies  # 以当前 pos 为键
        self.n = self.size

    # -- 状态查询 --
    def cubie_at(self, pos: Coord):
        return self.cubies.get(pos)

    def is_solved(self) -> bool:
        """每面方向 sticker 颜色数量 == n*n 且同色。"""
        if getattr(self, 'appearance_kind', None) in ('penrose_2', 'penrose_3', 'penrose_4'):
            from cube.penrose_entry import visibly_solved
            return visibly_solved(self)
        from cube.coordinates import coord_values, get_d_maxc

        d, maxc = get_d_maxc(self.n)
        face_dirs = []
        for face, (axis, sign) in FACE_AXIS_SIGN.items():
            normal = FACE_NORMALS[face]
            face_dirs.append((face, axis, sign, normal))

        for face, axis, sign, normal in face_dirs:
            colors_on_face = set()
            count = 0
            for cubie in self.cubies.values():
                if cubie.pos[axis] == sign * maxc:
                    col = cubie.stickers.get(normal)
                    if col:
                        colors_on_face.add(col)
                        count += 1
            # 每面应有 n*n 个 sticker，且只有一种颜色
            if count != self.n * self.n or len(colors_on_face) != 1:
                return False
        return True

    def clone(self):
        # 逐 cubie 浅复制（Cubie.clone 已复制其 stickers dict），
        # 避免 copy.deepcopy 的递归开销；在配棱/beam 大量克隆时收益明显。
        result = type(self)({k: c.clone() for k, c in self.cubies.items()})
        if hasattr(self, 'appearance_kind'):
            result.appearance_kind = self.appearance_kind
        return result

    # -- 转动引擎 --
    def apply_move(self, move_str: str) -> None:
        """应用单个动作（字符串），就地更新状态。

        支持面转、宽层转、整机转动及物理中央切片 M/E/S。
        普通四阶、五阶还支持独立的非中央内层转动。
        """
        if self.supports_inner_bands and move_str.startswith('@B'):
            from cube.ghost import custom_move

            _, (axis, layers), angle = custom_move(move_str)
            selected = set(layers)
            inner = set(coord_values(self.n)[1:-1]) - {0}
            if not selected <= inner:
                raise ValueError(f'Invalid inner-layer move: {move_str!r}')
            face = ('LDB' if angle > 0 else 'RUF')[axis]
            for _ in range(int(abs(angle) / 90)):
                self._rotate_layers(axis, selected, TURNS[face])
            return
        if move_str and move_str[0] in ("M", "E", "S"):
            from cube.middle_slice import slice_turns
            axis, turns = slice_turns(move_str)
            if turns == 0:
                raise ValueError(f"非法切片后缀: {move_str!r}")
            self.apply_inner_slice(axis, turns)
            return
        label, layers, count = parse_move_full(move_str)
        for _ in range(count):
            self._apply_single_quarter(label, layers)

    def apply_moves(self, moves: List[str]) -> None:
        for m in moves:
            self.apply_move(m)

    def _apply_single_quarter(self, label: str, layers: int) -> None:
        """应用一个顺时针90度转动（layers 为从面向内转动层数）。"""
        if label in ("x", "y", "z"):
            rot = WHOLE_CUBE[label]
            self._rotate_all(rot)
            return

        n_axis, _ = FACE_AXIS_SIGN[label]
        layer_set = set(layer_values(self.n, label, layers=layers))
        self._rotate_layers(n_axis, layer_set, TURNS[label])

    def _rotate_layers(self, axis, layers, rot) -> None:
        new_cubies: Dict[Coord, Cubie] = {}
        for c in self.cubies.values():
            if c.pos[axis] in layers:
                c = c.clone()
                c.pos = rot(*c.pos)
                c.stickers = {rot(*d): col for d, col in c.stickers.items()}
                if getattr(c, 'appearance_frame', None) is not None:
                    c.appearance_frame = tuple(rot(*axis) for axis in c.appearance_frame)
            new_cubies[c.pos] = c
        self.cubies = new_cubies

    def _rotate_all(self, rot) -> None:
        """整体转动：所有 cubie 的 pos 与 sticker 方向同时旋转。"""
        new_cubies: Dict[Coord, Cubie] = {}
        for c in self.cubies.values():
            c = c.clone()
            c.pos = rot(*c.pos)
            c.stickers = {rot(*d): col for d, col in c.stickers.items()}
            if getattr(c, 'appearance_frame', None) is not None:
                c.appearance_frame = tuple(rot(*axis) for axis in c.appearance_frame)
            new_cubies[c.pos] = c
        self.cubies = new_cubies

    # -- 物理中央切片 --
    def apply_inner_slice(self, axis_label: str, turns: int = 1) -> None:
        """物理中央切片：绕 `axis_label`（x/y/z）坐标==0 的平面转动。

        与旧 `3X`（刚性几何平面旋转，会搬走固定面心）不同，这里**排除六个固定面心**：
        只移动该平面上的可动中棱与活动中心。方向与对应面转动一致（x->R, y->U, z->F），
        方向与组合顺序由 `cube/middle_slice.py` 测试按置换验证。
        """
        axis_idx = {"x": 0, "y": 1, "z": 2}[axis_label]
        rot = WHOLE_CUBE[axis_label]
        for _ in range(turns % 4):
            new_cubies: Dict[Coord, Cubie] = {}
            for c in self.cubies.values():
                if c.pos[axis_idx] == 0 and not is_fixed_face_center(c):
                    c = c.clone()
                    c.pos = rot(*c.pos)
                    c.stickers = {rot(*d): col for d, col in c.stickers.items()}
                    if getattr(c, 'appearance_frame', None) is not None:
                        c.appearance_frame = tuple(rot(*axis) for axis in c.appearance_frame)
                new_cubies[c.pos] = c
            self.cubies = new_cubies


def is_fixed_face_center(cubie: Cubie) -> bool:
    """是否为固定面心（不随任何切层转动的 1-sticker 中心块）。

    固定面心 = 恰好 1 个 sticker 且位置只有**一个**非零坐标（如 (0,0,±maxc)）。
    活动中心（同一张面上偏移的中心块）有 2 个非零坐标，故不是固定面心。
    """
    if len(cubie.stickers) != 1:
        return False
    return len([a for a in cubie.pos if a != 0]) == 1
