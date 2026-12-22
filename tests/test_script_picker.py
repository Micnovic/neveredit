"""Tests for ScriptPickerDialog and Scripts tab browse button in InstancePropertiesView."""

from types import SimpleNamespace

import pytest

wx = pytest.importorskip('wx')


@pytest.fixture(scope='module')
def wx_app():
    app = wx.App.Get() or wx.App(False)
    yield app


class _FakeLibrary:
    def __init__(self, entries):
        self._entries = entries

    def list_entries(self, filter_text='', extension=None, source=None):
        wanted_ext = extension.upper() if extension else None
        wanted_src = str(source).casefold() if source else None
        out = []
        for e in self._entries:
            if wanted_ext and e.ext.upper() != wanted_ext:
                continue
            if wanted_src and str(e.source).casefold() != wanted_src:
                continue
            out.append(e)
        return out


    def find_entry(self, resref, ext):
        wanted_resref = str(resref or '').strip().lower()
        wanted_ext = str(ext or '').strip().upper()
        for e in self._entries:
            if e.resref.lower() == wanted_resref and e.ext.upper() == wanted_ext:
                return e
        return None


def _make_entry(resref, ext, source):
    return SimpleNamespace(resref=resref, ext=ext, source=source)


def test_script_picker_lists_search_and_single_selection(wx_app):
    from neveredit.modernui.script_picker_dialog import ScriptPickerDialog

    lib = _FakeLibrary([
        _make_entry('mod_alpha', 'NSS', 'module'),
        _make_entry('mod_alpha', 'NCS', 'module'),
        _make_entry('mod_beta', 'NSS', 'module'),
        _make_entry('hak_door', 'NSS', 'hak'),
        _make_entry('nw_c2_default1', 'NCS', 'game'),
        _make_entry('nw_o0_door', 'NSS', 'game'),
        _make_entry('ignored_area', 'ARE', 'module'),
    ])

    frame = wx.Frame(None)
    dlg = ScriptPickerDialog(frame, library=lib)
    try:
        assert list(dlg.picker.module_list.GetItems()) == ['mod_alpha', 'mod_beta']
        assert list(dlg.picker.hak_list.GetItems()) == ['hak_door']
        assert list(dlg.picker.game_list.GetItems()) == ['nw_c2_default1', 'nw_o0_door']
        assert not dlg.ok_btn.IsEnabled()

        # Select in Module list
        dlg.picker.module_list.SetSelection(0)
        dlg.picker._on_list_select('module', None)
        assert dlg.get_selected_script() == 'mod_alpha'
        assert dlg.ok_btn.IsEnabled()

        # Selecting in Hak list clears Module selection
        dlg.picker.hak_list.SetSelection(0)
        dlg.picker._on_list_select('hak', None)
        assert dlg.get_selected_script() == 'hak_door'
        assert dlg.picker.module_list.GetSelection() == wx.NOT_FOUND

        # Search filters all three lists
        dlg.picker.search_ctrl.SetValue('door')
        dlg.picker._on_search_changed(None)
        assert list(dlg.picker.module_list.GetItems()) == []
        assert list(dlg.picker.hak_list.GetItems()) == ['hak_door']
        assert list(dlg.picker.game_list.GetItems()) == ['nw_o0_door']
        assert dlg.get_selected_script() == 'hak_door'

        # Search with no match clears selection and disables Ok
        dlg.picker.search_ctrl.SetValue('zzz_none')
        dlg.picker._on_search_changed(None)
        assert dlg.get_selected_script() == ''
        assert not dlg.ok_btn.IsEnabled()
    finally:
        dlg.Destroy()
        frame.Destroy()


def test_instance_props_scripts_browse_button_sets_field(wx_app, monkeypatch):
    from neveredit.file.GFFFile import GFFFile, GFFStruct
    from neveredit.modernui import script_picker_dialog as spd
    from neveredit.modernui.instance_props_dialog import InstancePropertiesDialog

    gff = GFFFile()
    root = GFFStruct()
    door = GFFStruct()
    door.add('Tag', 'DOOR_1', 'CExoString')
    door.add('TemplateResRef', 'nw_door', 'ResRef')
    door.add('X', 0.0, 'FLOAT')
    door.add('Y', 0.0, 'FLOAT')
    door.add('Z', 0.0, 'FLOAT')
    door.add('Bearing', 0.0, 'FLOAT')
    door.add('OnOpen', '', 'ResRef')
    root.add('Door List', [door], 'List')
    gff.rootStructure = root

    lib = _FakeLibrary([_make_entry('my_open_sc', 'NSS', 'module')])
    opened = []
    frame = wx.Frame(None)
    frame.library = lib
    frame._open_resource_entry = lambda entry, new_tab=False, force_reload=False: opened.append((entry.resref, entry.ext, new_tab))

    class _FakePickerDialog:
        def __init__(self, parent, library=None, initial_script='', title='Select Script'):
            self.library = library
            self.initial_script = initial_script

        def ShowModal(self):
            return wx.ID_OK

        def get_selected_script(self):
            return 'my_open_sc'

        def Destroy(self):
            pass

    monkeypatch.setattr(spd, 'ScriptPickerDialog', _FakePickerDialog)

    idlg = InstancePropertiesDialog(frame, gff, 'Door List', 0)
    try:
        assert 'OnOpen' in idlg._script_browse_btns
        assert 'OnOpen' in idlg._script_btns
        idlg.view._on_browse_script(idlg._script_ctrls['OnOpen'])
        assert idlg._script_ctrls['OnOpen'].GetValue() == 'my_open_sc'
        assert opened == [('my_open_sc', 'NSS', True)]
    finally:
        idlg.Destroy()
        frame.Destroy()


def test_new_script_name_dialog_live_validation(wx_app):
    from neveredit.modernui.script_picker_dialog import NewScriptNameDialog

    frame = wx.Frame(None)
    dlg = NewScriptNameDialog(frame, existing_names=['mod_alpha', 'nw_o0_door'])
    try:
        assert not dlg.ok_btn.IsEnabled()
        assert dlg.warning_label.GetLabel() == ''

        # Duplicate name shows warning immediately and keeps Ok disabled
        dlg.name_ctrl.SetValue('MOD_ALPHA')
        dlg._on_text_changed()
        assert not dlg.ok_btn.IsEnabled()
        assert 'already exists' in dlg.warning_label.GetLabel().lower()

        # Invalid characters show warning and keep Ok disabled
        dlg.name_ctrl.SetValue('bad name!')
        dlg._on_text_changed()
        assert not dlg.ok_btn.IsEnabled()
        assert dlg.warning_label.GetLabel() != ''

        # Valid unique name clears warning and enables Ok
        dlg.name_ctrl.SetValue('my_new_script')
        dlg._on_text_changed()
        assert dlg.ok_btn.IsEnabled()
        assert dlg.warning_label.GetLabel() == ''
        assert dlg.get_script_name() == 'my_new_script'
    finally:
        dlg.Destroy()
        frame.Destroy()


def test_script_picker_new_script_button_creates_and_selects(wx_app, monkeypatch):
    from neveredit.modernui import script_picker_dialog as spd

    class _WritableLibrary(_FakeLibrary):
        def add_module_resource(self, resref, ext, raw_bytes, source=None):
            entry = _make_entry(resref, ext, 'module')
            self._entries.append(entry)
            return entry

    lib = _WritableLibrary([_make_entry('existing_one', 'NSS', 'module')])
    frame = wx.Frame(None)
    dlg = spd.ScriptPickerDialog(frame, library=lib)

    class _FakeNameDlg:
        def __init__(self, parent, existing_names=(), title='New Script'):
            self.existing_names = set(existing_names)

        def ShowModal(self):
            return wx.ID_OK

        def get_script_name(self):
            return 'brand_new_sc'

        def Destroy(self):
            pass

    monkeypatch.setattr(spd, 'NewScriptNameDialog', _FakeNameDlg)
    ended = []
    monkeypatch.setattr(dlg, 'IsModal', lambda: True)
    monkeypatch.setattr(dlg, 'EndModal', lambda code: ended.append(code))
    try:
        assert dlg.new_script_btn.IsEnabled()
        dlg._on_new_script()
        assert 'brand_new_sc' in list(dlg.picker.module_list.GetItems())
        assert dlg.get_selected_script() == 'brand_new_sc'
        assert dlg.ok_btn.IsEnabled()
        assert ended == [wx.ID_OK]
    finally:
        dlg.Destroy()
        frame.Destroy()
