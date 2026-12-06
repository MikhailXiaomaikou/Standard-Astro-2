"""The Union3 reconcile scan must reach every active task, not only the first N."""

from app.services.research_tasks.coordinator import _rotating_window


def test_small_sets_are_scanned_whole():
    assert _rotating_window([1, 2, 3], 10, 7) == ([1, 2, 3], 0)
    assert _rotating_window([], 10, 3) == ([], 0)


def test_every_task_is_visited_when_there_are_more_than_one_window():
    ids = list(range(25))
    cursor, seen, scans = 0, [], 0
    while len(set(seen)) < len(ids):
        window, cursor = _rotating_window(ids, 10, cursor)
        assert len(window) == 10
        seen.extend(window)
        scans += 1
        assert scans <= 3, "a 25-task queue must be covered within three scans of ten"
    assert set(seen) == set(ids)


def test_window_wraps_and_stays_bounded():
    window, cursor = _rotating_window(list(range(12)), 10, 10)
    assert window == [10, 11, 0, 1, 2, 3, 4, 5, 6, 7]
    assert cursor == 8


def test_cursor_survives_a_shrinking_queue():
    window, cursor = _rotating_window(list(range(11)), 10, 40)
    assert len(window) == 10 and len(set(window)) == 10
    assert 0 <= cursor < 11
