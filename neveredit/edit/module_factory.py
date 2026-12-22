"""wx-free factories for creating new NWN modules and template resources."""

import io
import os
import re
import tempfile

from neveredit.file.ERFFile import ERFFile
from neveredit.file.GFFFile import GFFFile, GFFStruct


_RESREF_RE = re.compile(r'^[a-z0-9_]{1,16}$')

MODULE_EVENT_FIELDS = (
    'Mod_OnAcquirItem',
    'Mod_OnActvtItem',
    'Mod_OnClientEntr',
    'Mod_OnClientLeav',
    'Mod_OnCutsnAbort',
    'Mod_OnHeartbeat',
    'Mod_OnModLoad',
    'Mod_OnModStart',
    'Mod_OnPlrDeath',
    'Mod_OnPlrDying',
    'Mod_OnPlrEqItm',
    'Mod_OnPlrLvlUp',
    'Mod_OnPlrRest',
    'Mod_OnPlrUnEqItm',
    'Mod_OnSpawnBtnDn',
    'Mod_OnUnAqreItem',
    'Mod_OnUsrDefined',
)

CREATABLE_RESOURCE_TYPES = (
    ('NSS', 'NWScript Source (.nss)'),
    ('DLG', 'Conversation (.dlg)'),
    ('2DA', '2DA Table (.2da)'),
    ('UTC', 'Creature Blueprint (.utc)'),
    ('UTI', 'Item Blueprint (.uti)'),
    ('UTP', 'Placeable Blueprint (.utp)'),
    ('UTD', 'Door Blueprint (.utd)'),
    ('UTW', 'Waypoint Blueprint (.utw)'),
    ('UTT', 'Trigger Blueprint (.utt)'),
    ('UTS', 'Sound Blueprint (.uts)'),
    ('UTE', 'Encounter Blueprint (.ute)'),
    ('UTM', 'Store Blueprint (.utm)'),
    ('JRL', 'Journal (.jrl)'),
    ('FAC', 'Faction Table (.fac)'),
    ('TXT', 'Text File (.txt)'),
    ('INI', 'INI File (.ini)'),
)

DEFAULT_RESREF_FOR_EXT = {
    'NSS': 'new_script',
    'DLG': 'new_dialog',
    '2DA': 'new_table',
    'UTC': 'new_creature',
    'UTI': 'new_item',
    'UTP': 'new_placeable',
    'UTD': 'new_door',
    'UTW': 'new_waypoint',
    'UTT': 'new_trigger',
    'UTS': 'new_sound',
    'UTE': 'new_encounter',
    'UTM': 'new_store',
    'JRL': 'new_journal',
    'FAC': 'repute',
    'TXT': 'new_text',
    'INI': 'new_ini',
}


def default_resref_for_type(ext):
    """Return the default ResRef name for a newly created resource of type *ext*."""
    return DEFAULT_RESREF_FOR_EXT.get(str(ext or '').strip().upper(), 'new_resource')


def validate_resref(resref):
    """Validate and normalize an NWN ResRef (1..16 lowercase ASCII [a-z0-9_])."""
    text = str(resref or '').strip().lower()
    if not text:
        raise ValueError('ResRef cannot be empty')
    if len(text) > 16:
        raise ValueError('ResRef must be at most 16 characters (got {})'.format(len(text)))
    if not _RESREF_RE.match(text):
        raise ValueError(
            'ResRef may only contain ASCII letters, digits, and underscores: {!r}'.format(text)
        )
    return text


def _serialize_gff(gff):
    buf = io.BytesIO()
    gff.toFile(buf, 0)
    return buf.getvalue()


def create_blank_module_ifo(name='New Module', tag='module', description=''):
    """Create a valid minimal NWN ``module.ifo`` GFFFile."""
    gff = GFFFile()
    gff.type = 'IFO '
    gff.version = 'V3.2'
    root = GFFStruct(0xFFFFFFFF)
    gff.rootStructure = root

    root.add('Mod_ID', os.urandom(16), 'VOID')
    root.add('Mod_Creator_ID', 2, 'INT')
    root.add('Mod_Version', 3, 'DWORD')
    root.add('Mod_Name', (-1, [(0, str(name or 'New Module'))]), 'CExoLocString')
    root.add('Mod_Tag', str(tag or 'module'), 'CExoString')
    root.add('Mod_Description', (-1, [(0, str(description or ''))]), 'CExoLocString')
    root.add('Mod_Entry_Area', '', 'ResRef')
    root.add('Mod_Entry_X', 0.0, 'FLOAT')
    root.add('Mod_Entry_Y', 0.0, 'FLOAT')
    root.add('Mod_Entry_Z', 0.0, 'FLOAT')
    root.add('Mod_Entry_Dir_X', 0.0, 'FLOAT')
    root.add('Mod_Entry_Dir_Y', 1.0, 'FLOAT')
    root.add('Mod_DawnHour', 6, 'BYTE')
    root.add('Mod_DuskHour', 18, 'BYTE')
    root.add('Mod_MinPerHour', 2, 'BYTE')
    root.add('Mod_StartYear', 1372, 'DWORD')
    root.add('Mod_StartMonth', 6, 'BYTE')
    root.add('Mod_StartDay', 1, 'BYTE')
    root.add('Mod_StartHour', 13, 'BYTE')
    root.add('Mod_XPScale', 10, 'BYTE')
    root.add('Mod_CustomTlk', '', 'CExoString')
    root.add('Mod_HakList', [], 'List')
    root.add('Mod_Area_list', [], 'List')
    root.add('Mod_GVar_List', [], 'List')
    root.add('Mod_Cache_NSSList', [], 'List')
    root.add('Mod_IsSaveGame', 0, 'BYTE')
    root.add('Mod_MinGameVer', '1.69', 'CExoString')
    root.add('Expansion_Pack', 3, 'WORD')
    root.add('VarTable', [], 'List')

    for field in MODULE_EVENT_FIELDS:
        root.add(field, '', 'ResRef')

    return gff


def create_new_module_file(target_path, name='New Module', tag='module', description=''):
    """Atomically write a new valid ``.mod`` ERF archive containing ``module.ifo``."""
    dest = os.path.abspath(os.fspath(target_path))
    dest_dir = os.path.dirname(dest) or '.'
    os.makedirs(dest_dir, exist_ok=True)

    ifo_bytes = _serialize_gff(create_blank_module_ifo(name=name, tag=tag, description=description))
    erf = ERFFile('MOD')
    erf.addRawResourceByName('module.ifo', ifo_bytes)

    fd, tmp_path = tempfile.mkstemp(prefix='.neveredit_newmod_', suffix='.mod', dir=dest_dir)
    os.close(fd)
    try:
        erf.toFile(tmp_path)
        os.replace(tmp_path, dest)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
    return dest


def create_template_resource(resref, ext):
    """Return minimal valid serialized bytes for a new resource of type *ext*."""
    resref = validate_resref(resref)
    ext = str(ext or '').strip().upper().lstrip('.')

    if ext == 'NSS':
        return 'void main()\n{\n    \n}\n'.encode('latin1')
    if ext == '2DA':
        return '2DA V2.0\r\n\r\n    Label\r\n0   ****\r\n'.encode('latin1')
    if ext in ('TXT', 'INI'):
        return b''

    if ext == 'DLG':
        gff = GFFFile()
        gff.type = 'DLG '
        gff.version = 'V3.2'
        root = GFFStruct(0xFFFFFFFF)
        gff.rootStructure = root
        root.add('DelayEntry', 0, 'DWORD')
        root.add('DelayReply', 0, 'DWORD')
        root.add('NumWords', 0, 'DWORD')
        root.add('EndConversation', '', 'ResRef')
        root.add('EndConverAbort', '', 'ResRef')
        root.add('PreventZoomIn', 0, 'BYTE')
        root.add('EntryList', [], 'List')
        root.add('ReplyList', [], 'List')
        root.add('StartingList', [], 'List')
        return _serialize_gff(gff)

    if ext == 'JRL':
        gff = GFFFile()
        gff.type = 'JRL '
        gff.version = 'V3.2'
        root = GFFStruct(0xFFFFFFFF)
        gff.rootStructure = root
        root.add('Categories', [], 'List')
        return _serialize_gff(gff)

    if ext == 'FAC':
        gff = GFFFile()
        gff.type = 'FAC '
        gff.version = 'V3.2'
        root = GFFStruct(0xFFFFFFFF)
        gff.rootStructure = root
        default_factions = []
        for name in ('Hostile', 'Commoner', 'Merchant', 'Defender'):
            st = GFFStruct(0)
            st.add('FactionName', name, 'CExoString')
            st.add('FactionGlobal', 1, 'WORD')
            st.add('FactionParentID', 0xFFFFFFFF, 'DWORD')
            default_factions.append(st)
        root.add('FactionList', default_factions, 'List')
        root.add('RepList', [], 'List')
        return _serialize_gff(gff)

    if ext in ('UTC', 'UTI', 'UTP', 'UTD', 'UTW', 'UTT', 'UTS', 'UTE', 'UTM'):
        gff = GFFFile()
        gff.type = ext.ljust(4)
        gff.version = 'V3.2'
        root = GFFStruct(0xFFFFFFFF)
        gff.rootStructure = root
        root.add('TemplateResRef', resref, 'ResRef')
        root.add('Tag', resref.upper(), 'CExoString')
        root.add('LocalizedName', (-1, [(0, resref)]), 'CExoLocString')
        root.add('Comment', '', 'CExoString')
        if ext == 'UTC':
            root.add('Appearance_Type', 6, 'WORD')
            root.add('Race', 6, 'BYTE')
            root.add('Gender', 0, 'BYTE')
            root.add('Phenotype', 0, 'INT')
            root.add('Appearance_Head', 1, 'BYTE')
            for part_field in (
                'BodyPart_Torso', 'BodyPart_Pelvis', 'BodyPart_Neck',
                'BodyPart_RBicep', 'BodyPart_LBicep', 'BodyPart_RFArm', 'BodyPart_LFArm',
                'BodyPart_RHand', 'BodyPart_LHand', 'BodyPart_RThigh', 'BodyPart_LThigh',
                'BodyPart_RShin', 'BodyPart_LShin', 'BodyPart_RFoot', 'BodyPart_LFoot',
            ):
                root.add(part_field, 1, 'BYTE')
        return _serialize_gff(gff)

    raise ValueError('Unsupported template resource extension: {!r}'.format(ext))


def create_new_hak_file(path, initial_files=None):
    """Create a valid empty (or pre-populated) ``.hak`` (HAK V1.0) ERF archive."""
    dest = os.path.abspath(os.fspath(path))
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)
    erf = ERFFile('HAK')
    for item in (initial_files or ()):
        if isinstance(item, (tuple, list)) and len(item) == 3:
            resref, ext, raw = item
            clean_res = validate_resref(resref)
            clean_ext = str(ext or '').strip().upper().lstrip('.')
            erf.addRawResourceByName('{}.{}'.format(clean_res, clean_ext), raw)
        else:
            fpath = os.fspath(item)
            base = os.path.basename(fpath)
            stem, dot_ext = os.path.splitext(base)
            clean_res = validate_resref(stem[:16])
            clean_ext = dot_ext.lstrip('.').upper()
            with open(fpath, 'rb') as fh:
                erf.addRawResourceByName('{}.{}'.format(clean_res, clean_ext), fh.read())
    erf.toFile(dest)
    return dest


def add_files_to_archive(library, file_paths, source=None):
    """Import raw files from disk into the currently open archive (MOD/HAK/ERF)."""
    if library is None or library.erf is None:
        raise IOError('No archive is currently open')
    added = []
    for fpath in (file_paths or ()):
        full = os.fspath(fpath)
        base = os.path.basename(full)
        stem, dot_ext = os.path.splitext(base)
        clean_res = validate_resref(stem.lower()[:16])
        clean_ext = dot_ext.lstrip('.').upper()
        if not clean_ext:
            continue
        with open(full, 'rb') as fh:
            raw = fh.read()
        entry = library.add_module_resource(clean_res, clean_ext, raw, source=source)
        added.append(entry)
    return added
