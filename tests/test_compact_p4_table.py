from random import Random

from solver.reduction.center_solver import CenterSolver4
from solver.reduction import center_solver
from solver.reduction.side_table import (
    HEADER, JOINT_MAGIC, PACKED_MAGIC, STATE_COUNT, packed_size, side_rank, table_layout,
)


def test_side_codes_rank_in_numeric_order():
    colours = [0] * 4 + [1] * 4 + [2] * 4 + [3] * 4
    random = Random(20261207)
    ranks = {}
    for _ in range(200):
        random.shuffle(colours)
        code = sum(colour << (2 * i) for i, colour in enumerate(colours))
        rank = side_rank(code)
        assert rank is not None and 0 <= rank < STATE_COUNT
        ranks[code] = rank
    ordered = [ranks[code] for code in sorted(ranks)]
    assert ordered == sorted(set(ordered))
    assert side_rank(0x0055AAFF) == 0
    assert side_rank(0xFFAA5500) == STATE_COUNT - 1
    assert side_rank(0) is None


def test_compact_table_rejects_truncation_and_looks_up_legal_codes():
    header = HEADER.pack(PACKED_MAGIC, STATE_COUNT)
    assert table_layout(header, packed_size(STATE_COUNT) - 1) is None
    solver = CenterSolver4()
    try:
        solver._ensure_table()
        assert solver._side_format == PACKED_MAGIC and solver._count == STATE_COUNT
        assert 0 <= solver._table_lookup(0x0055AAFF) < 12
        assert solver._table_lookup(0) is None
    finally:
        solver.close()


def test_packed_joint_table_reads_both_nibbles(tmp_path, monkeypatch):
    monkeypatch.setattr(center_solver, 'JOINT_STATE_COUNT', 8)
    monkeypatch.setattr(center_solver, '_JOINT_DIST_CACHE', {})
    path = tmp_path / 'joint.bin'
    path.write_bytes(HEADER.pack(JOINT_MAGIC, 8) + bytes((0x10, 0x32, 0x54, 0x76)))
    solver = CenterSolver4(joint_dist_path=path)
    distances = solver._try_load_joint_dist()
    assert distances is solver._try_load_joint_dist()
    assert [distances[i] for i in range(8)] == list(range(8))
