"""wx-free model for extracting placed GIT objects for Area & Module Tree views."""

from dataclasses import dataclass

from neveredit.edit import normalize_loc_string
from neveredit.file.GFFFile import GFFFile, GFFStruct


AREA_OBJECT_CATEGORIES = (
    ('Creatures', 'Creature List', 'UTC'),
    ('Doors', 'Door List', 'UTD'),
    ('Encounters', 'Encounter List', 'UTE'),
    ('Items', 'List', 'UTI'),
    ('Placeables', 'Placeable List', 'UTP'),
    ('Sounds', 'SoundList', 'UTS'),
    ('Stores', 'StoreList', 'UTM'),
    ('Triggers', 'TriggerList', 'UTT'),
    ('Waypoints', 'WaypointList', 'UTW'),
)


@dataclass(frozen=True)
class AreaObjectRef:
    """Reference to a single placed object instance inside an area's GIT file."""

    area_resref: str
    list_name: str
    list_index: int
    blueprint_ext: str
    template_resref: str
    tag: str
    label: str

    @property
    def display_text(self):
        base = self.label or self.template_resref or '#{}'.format(self.list_index)
        if self.tag and self.tag.casefold() != base.casefold():
            return '{} [{}]'.format(base, self.tag)
        return base


def _resolve_loc_field(entries, field_name, resolver=None):
    if field_name not in entries:
        return ''
    raw = entries[field_name][0]
    strref, pairs = normalize_loc_string(raw)
    if pairs:
        mapping = dict(pairs)
        txt = mapping.get(0) or pairs[0][1]
        if txt:
            return str(txt).strip()
    if strref is not None and int(strref) >= 0 and resolver is not None:
        try:
            resolved = resolver.resolve(int(strref))
            if resolved:
                return str(resolved).strip()
        except Exception:
            pass
    return ''


def _instance_label(struct, list_name, resolver=None):
    entries = getattr(struct, 'entries', None) or {}
    if list_name == 'Creature List':
        first = _resolve_loc_field(entries, 'FirstName', resolver)
        last = _resolve_loc_field(entries, 'LastName', resolver)
        full = ' '.join(p for p in (first, last) if p).strip()
        if full:
            return full
    for fname in ('LocalizedName', 'LocName'):
        txt = _resolve_loc_field(entries, fname, resolver)
        if txt:
            return txt
    return ''


def extract_area_contents(git_gff, area_resref, resolver=None):
    """Return ``[(category_label, [AreaObjectRef, ...]), ...]`` for non-empty GIT lists."""
    if not isinstance(git_gff, GFFFile) or git_gff.getRoot() is None:
        return []
    root = git_gff.getRoot()
    area_ref = str(area_resref or '').strip().lower()
    result = []
    for cat_label, list_name, bp_ext in AREA_OBJECT_CATEGORIES:
        raw_list = root.entries.get(list_name, ([],))[0] or []
        items = []
        for idx, st in enumerate(raw_list):
            if not isinstance(st, GFFStruct):
                continue
            entries = st.entries
            tpl = str(entries.get('TemplateResRef', ('',))[0] or '').strip().lower()
            tag = str(entries.get('Tag', ('',))[0] or '').strip()
            lbl = _instance_label(st, list_name, resolver=resolver)
            items.append(AreaObjectRef(
                area_resref=area_ref,
                list_name=list_name,
                list_index=idx,
                blueprint_ext=bp_ext,
                template_resref=tpl,
                tag=tag,
                label=lbl,
            ))
        if items:
            result.append((cat_label, items))
    return result


def find_object_index(map_objects, list_name, list_index):
    """Return index of the ``MapObject`` matching ``(list_name, list_index)``, or ``-1``."""
    target_idx = int(list_index)
    for idx, obj in enumerate(map_objects or ()):
        if (getattr(obj, 'list_name', '') == list_name
                and int(getattr(obj, 'list_index', -1)) == target_idx):
            return idx
    return -1
