"""Compact orientation search agrees with exhaustive small problems."""
from itertools import combinations
import random

import pytest

from cube.polyhedral import Move
from solver import icosahedron


def test_packed_edge_search_preserves_minimum_cost(monkeypatch):
    rng=random.Random(12345)
    vectors=rng.sample(range(1,256),8)
    words=[(Move(i,0,1),)*rng.randrange(1,6) for i in range(8)]
    generators={v:(len(word),word) for v,word in zip(vectors,words)}
    monkeypatch.setattr(icosahedron,'_edge_generators',lambda order:generators)
    for goal in rng.sample(range(1,256),40):
        costs=[]
        for count in range(1,5):
            for indices in combinations(range(8),count):
                value=0
                for index in indices: value^=vectors[index]
                if value==goal: costs.append(sum(len(words[i]) for i in indices))
        result=icosahedron._sparse_edge_orientation(tuple((goal>>i)&1 for i in range(8)),5)
        if not costs:
            assert result is None
        else:
            assert result is not None
            assert sum(map(len,result))==min(costs)
            value=0
            for word in result: value^=vectors[word[0].axis]
            assert value==goal


def test_extended_edge_search_completes_a_six_generator_residual(monkeypatch):
    generators = {1 << axis: (1, (Move(axis, 0, 1),)) for axis in range(8)}
    monkeypatch.setattr(icosahedron, '_edge_generators', lambda order: generators)
    target = (1, 1, 1, 1, 1, 1, 0, 0)
    assert icosahedron._sparse_edge_orientation(target, 5) is None
    result = icosahedron._sparse_edge_orientation(target, 5, extended=True)
    assert len(result) == 6
    assert {word[0].axis for word in result} == set(range(6))


def test_packed_twist_search_combines_positive_negative_and_sum_changing_words(monkeypatch):
    vectors = [(1, 4, 0, 0, 0, 0, 0), (0, 0, 1, 4, 0, 0, 0),
               (0, 0, 0, 0, 1, 4, 0), (0, 0, 0, 0, 0, 0, 1)]
    generators = [(v, (Move(i, 0, 1),)) for i, v in enumerate(vectors)]
    monkeypatch.setattr(icosahedron, '_twist_generators', lambda order: (generators[:3], generators[3:]))
    target = (2, 3, 4, 1, 3, 2, 1)
    result = icosahedron._sparse_twist_orientation(target, 5)
    assert sum(map(len, result)) == 6
    moves = [move for word in result for move in word]
    assert tuple(sum(m.amount * vectors[m.axis][i] for m in moves) % 5
                 for i in range(len(target))) == target


@pytest.mark.parametrize('name', ['_sparse_edge_orientation','_sparse_twist_orientation'])
def test_solved_orientations_do_not_build_search_tables(monkeypatch,name):
    def unexpected(*args): raise AssertionError('An already solved stage loaded tables')
    monkeypatch.setattr(icosahedron,'_edge_generators',unexpected)
    monkeypatch.setattr(icosahedron,'_twist_generators',unexpected)
    assert getattr(icosahedron,name)((0,)*12,5)==[]
