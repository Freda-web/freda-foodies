

import pytest

from mealapp.views import _chunked


def test_chunked_empty_iterable_returns_no_chunks():
    data = []
    chunks = list(_chunked(data, size=3))
    assert chunks == []


def test_chunked_smaller_than_size_returns_single_chunk():
    data = [1, 2]
    chunks = list(_chunked(data, size=3))
    assert chunks == [[1, 2]]
    assert len(chunks) == 1


def test_chunked_exact_multiple_of_size():
    data = [1, 2, 3, 4, 5, 6]
    chunks = list(_chunked(data, size=3))
    assert chunks == [[1, 2, 3], [4, 5, 6]]
    assert all(len(c) == 3 for c in chunks)


def test_chunked_not_multiple_of_size():
    data = [1, 2, 3, 4, 5]
    chunks = list(_chunked(data, size=2))

    # Expect full chunks plus one smaller chunk at the end
    assert chunks[0] == [1, 2]
    assert chunks[1] == [3, 4]
    assert chunks[2] == [5]
    assert len(chunks) == 3


def test_chunked_works_with_generators():
    data = (i for i in range(5))
    chunks = list(_chunked(data, size=2))

    # Generator input should behave the same as a list
    assert chunks == [[0, 1], [2, 3], [4]]


def test_chunked_uses_default_size_when_not_provided():
    # Small list is enough to check the default behaviour
    data = list(range(10))
    chunks = list(_chunked(data))  # default size is large

    # Everything should end up in a single chunk
    assert len(chunks) == 1
    assert chunks[0] == data
