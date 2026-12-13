"""Sharding must cover every collected file once, fail closed and remain stable."""

import pytest

from scripts.select_integration_shard import partition


def test_partitions_are_disjoint_exhaustive_and_input_order_independent() -> None:
    lines = [
        f"tests/integration/test_{name}.py::test_case[{i}]"
        for name, count in (("a", 40), ("b", 30), ("c", 20), ("d", 10))
        for i in range(count)
    ]
    summary = "\n100 tests collected in 1s"
    buckets = partition("\n".join(lines) + summary, 2)
    assert buckets == partition("\n".join(reversed(lines)) + summary, 2)
    assert set(buckets[0]).isdisjoint(buckets[1])
    assert set(buckets[0] + buckets[1]) == {
        f"tests/integration/test_{name}.py" for name in "abcd"
    }
    assert buckets == [
        ["tests/integration/test_a.py", "tests/integration/test_d.py"],
        ["tests/integration/test_b.py", "tests/integration/test_c.py"],
    ]


@pytest.mark.parametrize(
    "text,count",
    [
        ("", 2),
        ("tests/integration/test_a.py::test_a\n2 tests collected", 1),
        ("tests/integration/test_a.py::test_a\n1 test collected", 2),
        ("tests/integration/test_a.py::test_a\n1 test collected", 0),
    ],
)
def test_invalid_or_incomplete_collection_cannot_drop_tests(
    text: str, count: int
) -> None:
    with pytest.raises(ValueError):
        partition(text, count)
