"""Tests for the named background runners used by the modern UI."""

from neveredit.modernui.progress import BackgroundRunner


def _run_and_capture(name):
    runner = BackgroundRunner(object(), name=name) if name else BackgroundRunner(object())
    captured = []
    runner._post = lambda event: captured.append(event.data)

    future = runner.submit(lambda cancel: {'kind': 'ping'})
    future.result(timeout=10)

    return captured[-1]


def test_default_runner_tags_results():
    payload = _run_and_capture(None)

    assert payload['runner'] == 'main'
    assert payload['result'] == {'kind': 'ping'}


def test_named_runner_tags_results():
    assert _run_and_capture('list')['runner'] == 'list'


def test_game_runner_tags_results():
    assert _run_and_capture('game')['runner'] == 'game'
