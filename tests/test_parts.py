"""On GitHub the tests run in several parts at the same time. No test may get lost on the way."""

import pytest
from conftest import share


@pytest.mark.parametrize("parts", [1, 4, 7])
def test_every_test_is_in_exactly_one_part(parts):
    names = [f"tests/test_{n % 3}.py::test_{n}" for n in range(30)]
    durations = {name: n % 5 for n, name in enumerate(names) if n % 4}
    shares = [share(names, f"{number}/{parts}", durations) for number in range(1, parts + 1)]
    assert sorted(n for s in shares for n in s) == sorted(names)


def test_parts_take_about_the_same_time():
    durations = {"slow": 10, "a": 4, "b": 3, "c": 3, "d": 2, "e": 1, "f": 1}
    shares = [share(list(durations), f"{number}/2", durations) for number in range(1, 3)]
    assert sorted(sum(durations[n] for n in s) for s in shares) == [12, 12]


def test_new_tests_need_no_entry():
    names = [f"new_{n}" for n in range(9)]
    shares = [share(names, f"{number}/3", {}) for number in range(1, 4)]
    assert [len(s) for s in shares] == [3, 3, 3]


def test_the_order_does_not_matter():
    durations = {"a": 1, "b": 2}
    assert share(["c", "a", "b"], "1/2", durations) == share(["b", "c", "a"], "1/2", durations) == {"b"}


@pytest.mark.parametrize("part", ["0/4", "5/4"])
def test_a_part_that_does_not_exist_is_refused(part):
    with pytest.raises(pytest.UsageError):
        share(["a"], part, {})
