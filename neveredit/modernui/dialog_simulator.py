"""wx-free in-game Dialog (DLG) conversation simulator."""

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class DialogChoice:
    reply_index: int
    text: str
    condition_script: str
    action_script: str


@dataclass(frozen=True)
class DialogState:
    entry_index: Optional[int]
    speaker: str
    text: str
    sound: str
    action_script: str
    choices: List[DialogChoice]
    ended: bool = False


class DialogSimulator:
    """Step through an NWN DLG GFF conversation tree like the game engine."""

    def __init__(self, dlg_gff, resolver=None, condition_eval=None):
        self.dlg_gff = dlg_gff
        self.resolver = resolver
        self.condition_eval = condition_eval or (lambda _script: True)
        root = dlg_gff.getRoot()
        self._starts = list(root.entries.get('StartingList', ([],))[0] or [])
        self._entries = list(root.entries.get('EntryList', ([],))[0] or [])
        self._replies = list(root.entries.get('ReplyList', ([],))[0] or [])

    def _fmt(self, val):
        if val is None:
            return ''
        if self.resolver is not None:
            return self.resolver.format_loc_string(val)
        if isinstance(val, tuple) and len(val) == 2 and isinstance(val[1], (list, tuple, dict)):
            d = dict(val[1])
            for k in sorted(d):
                if d[k]:
                    return str(d[k])
        return str(val)

    def start(self):
        """Evaluate ``StartingList`` and return the initial :class:`DialogState`."""
        for link in self._starts:
            cond = str(link.entries.get('Active', ('',))[0] or '')
            if not cond or self.condition_eval(cond):
                idx = int(link.entries.get('Index', (-1,))[0])
                if 0 <= idx < len(self._entries):
                    return self._state_for_entry(idx)
        return DialogState(None, '', '', '', '', [], ended=True)

    def _state_for_entry(self, entry_index):
        st = self._entries[entry_index]
        speaker = str(st.entries.get('Speaker', ('',))[0] or '')
        text = self._fmt(st.entries.get('Text', (None,))[0])
        sound = str(st.entries.get('Sound', ('',))[0] or '')
        action = str(st.entries.get('Script', ('',))[0] or '')
        choices = []
        for link in st.entries.get('RepliesList', ([],))[0] or []:
            cond = str(link.entries.get('Active', ('',))[0] or '')
            if cond and not self.condition_eval(cond):
                continue
            ridx = int(link.entries.get('Index', (-1,))[0])
            if 0 <= ridx < len(self._replies):
                rst = self._replies[ridx]
                choices.append(DialogChoice(
                    reply_index=ridx,
                    text=self._fmt(rst.entries.get('Text', (None,))[0]),
                    condition_script=cond,
                    action_script=str(rst.entries.get('Script', ('',))[0] or ''),
                ))
        return DialogState(entry_index, speaker, text, sound, action, choices, ended=False)

    def choose_reply(self, reply_index):
        """Follow *reply_index* to the first matching NPC entry, or end dialog."""
        if not (0 <= reply_index < len(self._replies)):
            return DialogState(None, '', '', '', '', [], ended=True)
        rst = self._replies[reply_index]
        for link in rst.entries.get('EntriesList', ([],))[0] or []:
            cond = str(link.entries.get('Active', ('',))[0] or '')
            if not cond or self.condition_eval(cond):
                eidx = int(link.entries.get('Index', (-1,))[0])
                if 0 <= eidx < len(self._entries):
                    return self._state_for_entry(eidx)
        return DialogState(None, '', '', '', '', [], ended=True)
