"""On GitHub the tests run in several parts at the same time. No test may get lost on the way."""

import pytest
from conftest import share


@pytest.mark.parametrize("parts", [1, 4, 7])
def test_every_test_is_in_exactly_one_part(parts):
    names = [f"tests/test_{n % 3}.py::test_{n}" for n in range(30)]
    shares = [share(names, f"{number}/{parts}") for number in range(1, parts + 1)]
    assert sorted(n for s in shares for n in s) == sorted(names)
    assert max(map(len, shares)) - min(map(len, shares)) <= 1


def test_the_order_does_not_matter():
    assert share(["c", "a", "b"], "1/2") == share(["b", "c", "a"], "1/2") == {"a", "c"}


@pytest.mark.parametrize("part", ["0/4", "5/4"])
def test_a_part_that_does_not_exist_is_refused(part):
    with pytest.raises(pytest.UsageError):
        share(["a"], part)
