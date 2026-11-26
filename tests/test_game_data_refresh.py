"""The viewer is refreshed only after game data has actually been attached."""

from types import SimpleNamespace

from neveredit.modernui.main_frame import MainFrame


class _FakeFrame:
    def __init__(self, manager):
        self.calls = []
        self.library = SimpleNamespace(manager=manager, strrefs='strrefs')
        self.viewers = SimpleNamespace(
            set_strrefs=lambda value: self.calls.append(('strrefs', value)),
        )

    def _set_status(self, message):
        self.calls.append(('status', message))

    def _populate_list(self):
        self.calls.append(('populate',))

    def _reload_current_entry(self):
        self.calls.append(('reload',))


def test_game_ready_without_manager_keeps_base_colours():
    frame = _FakeFrame(manager=None)

    MainFrame._on_game_ready(frame, {'count': 0})

    assert frame.calls == [(
        'status', 'NWN data not available; showing base tile colours',
    )]


def test_game_ready_refreshes_current_viewer():
    frame = _FakeFrame(manager=object())

    MainFrame._on_game_ready(frame, {'count': 5})

    assert ('strrefs', 'strrefs') in frame.calls
    assert ('populate',) in frame.calls
    assert ('status', 'NWN data attached (5 resources)') in frame.calls
    assert ('reload',) in frame.calls
