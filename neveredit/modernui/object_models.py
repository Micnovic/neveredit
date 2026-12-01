"""wx-free resolution of placed GIT objects to NWN MDL resources.

The legacy ``game.*.getModel()`` helpers depend on a global ResourceManager and
an OpenGL window. Viewers only need the MDL resref: the existing
:mod:`~neveredit.modernui.model_loader` and :mod:`~neveredit.modernui.gl_renderer`
already turn that into renderable geometry. This module reads the GFF instance
and its template plus the relevant 2DA table, then caches the answer. Results
are tuples of MDL resrefs: most objects use one model, while part-based
creatures are intended to resolve to several body-part MDLs in the future.
"""

import logging
from typing import Optional

logger = logging.getLogger('neveredit.modernui')

TEMPLATE_EXTENSIONS = {
    'creature': 'UTC',
    'door': 'UTD',
    'placeable': 'UTP',
    'waypoint': 'UTW',
}


def _resref(value):
    """Return a lower-case resref without suffix, or ``None``."""
    text = str(value or '').rstrip('\0').strip().casefold()
    if '.' in text:
        text = text.rsplit('.', 1)[0]
    return text or None


def _usable_resref(value):
    text = _resref(value)
    if not text or set(text) == {'*'} or text in ('null', 'none', '0'):
        return None
    return text


def _field(struct, label, default=None):
    if struct is None:
        return default
    try:
        value = struct.getInterpretedEntry(label)
    except Exception:
        try:
            value = struct[label]
        except Exception:
            return default
    return default if value is None else value


def _integer(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _column(table, name):
    """Find a 2DA column case-insensitively."""
    labels = getattr(table, 'columnLabels', ()) or ()
    wanted = name.casefold()
    for label in labels:
        if str(label).casefold() == wanted:
            return label
    return None


def _entry(table, index, *names):
    """Read a 2DA cell by row index and one of several column spellings."""
    row_index = _integer(index)
    if table is None or row_index is None or row_index < 0:
        return None
    for name in names:
        label = _column(table, name)
        if label is None:
            continue
        try:
            return table.getEntry(row_index, label)
        except Exception:
            continue
    return None


def _cache_value(value):
    """Make a GFF field value safe to use in a cache key."""
    return value if isinstance(value, (str, int, float, bool)) else str(value)


class ObjectModelResolver:
    """Resolve ``(kind, template, GFF instance)`` to an MDL resref."""

    def __init__(self, resources=None):
        self.resources = resources
        self._tables = {}
        self._templates = {}
        self._cache = {}

    def clear(self):
        """Forget cached lookups (call when game data changes)."""
        self._tables.clear()
        self._templates.clear()
        self._cache.clear()

    def _table(self, name):
        # ResourceLibrary indexes 2DA files by bare resref plus extension, so
        # "placeables.2da" must be looked up as ("placeables", "2DA").
        resref = _resref(name) or str(name).casefold()
        key = resref
        if key not in self._tables:
            table = None
            if self.resources is not None:
                try:
                    table = self.resources.get_parsed_resource(resref, '2DA')
                except Exception:
                    logger.warning('could not load table %s', name, exc_info=True)
            self._tables[key] = table
        return self._tables[key]

    def _template(self, resref, kind):
        key = (kind, _resref(resref))
        if not key[1]:
            return None
        if key not in self._templates:
            template = None
            if self.resources is not None:
                try:
                    template = self.resources.get_parsed_resource(
                        key[1], TEMPLATE_EXTENSIONS[kind],
                    )
                except Exception:
                    logger.warning('could not load template %s', key[1], exc_info=True)
            self._templates[key] = template
        return self._templates[key]

    def _model_from_table(self, table_name, column, index):
        value = _entry(self._table(table_name), index, column)
        model = _usable_resref(value)
        if model is None:
            return None
        return model

    def _has_model(self, resref):
        if self.resources is None or not resref:
            return False
        try:
            return self.resources.find_entry(resref, 'MDL') is not None
        except Exception:
            return False

    def _cache_key(self, kind, struct, template):
        fields = {
            'creature': ('Appearance_Type',),
            'door': ('Appearance', 'GenericType'),
            'placeable': ('Appearance',),
            'waypoint': ('Appearance',),
        }.get(kind, ())
        values = tuple(_cache_value(_field(struct, label)) for label in fields)
        return (kind, _resref(template), values)

    def resolve_models(self, kind, struct=None, template=None):
        """Return MDL resrefs for one placed object.

        Fields on the GIT instance win over the template's blueprint values;
        missing or invalid entries never raise. Results, including failures,
        are cached so large areas do not reparse the same 2DA/GFF files.

        ``MODELTYPE=P`` creatures are recognised but intentionally return an
        empty tuple for now. The tuple result is the seam for future body-part
        composition: once ``body.2da`` parts are expanded here the scene and
        renderer will draw every returned MDL at the object's transform.
        """
        kind = str(kind or '').casefold()
        if kind not in TEMPLATE_EXTENSIONS:
            return ()
        key = self._cache_key(kind, struct, template)
        if key in self._cache:
            return self._cache[key]

        blueprint = self._template(template, kind) if _resref(template) else None

        def field(label):
            value = _field(struct, label)
            return value if value is not None else _field(blueprint, label)

        models = ()
        try:
            if kind == 'creature':
                appearance = _integer(field('Appearance_Type'))
                model_type = _entry(
                    self._table('appearance.2da'), appearance, 'MODELTYPE',
                )
                if model_type and str(model_type).strip().upper() == 'P':
                    # Part-based creatures need body.2da composition. Keeping
                    # this branch explicit makes that a resolver-only change.
                    models = ()
                else:
                    model = self._model_from_table(
                        'appearance.2da', 'RACE', appearance,
                    )
                    models = (model,) if model else ()
            elif kind == 'door':
                appearance = _integer(field('Appearance'))
                model = None
                if appearance is not None and appearance > 0:
                    model = self._model_from_table(
                        'doortypes.2da', 'Model', appearance,
                    )
                if model is None:
                    model = self._model_from_table(
                        'genericdoors.2da', 'ModelName', field('GenericType'),
                    )
                models = (model,) if model else ()
            elif kind == 'placeable':
                model = self._model_from_table(
                    'placeables.2da', 'ModelName', field('Appearance'),
                )
                models = (model,) if model else ()
            elif kind == 'waypoint':
                appearance = _integer(field('Appearance'))
                if appearance is None or appearance < 0:
                    appearance = 0
                model = self._model_from_table(
                    'waypoint.2da', 'RESREF', appearance,
                )
                if model is None and appearance == 0:
                    model = self._model_from_table('waypoint.2da', 'RESREF', 1)
                models = (model,) if model else ()
        except Exception:
            logger.warning('could not resolve model for %s', kind, exc_info=True)
            models = ()

        available = tuple(
            model for model in models if self._has_model(model)
        )
        if len(available) != len(models):
            logger.debug('some %s MDL resources are missing: %s', kind, models)
        self._cache[key] = available
        return available

    def resolve(self, kind, struct=None, template=None):
        """Compatibility helper returning the first resolved MDL resref."""
        models = self.resolve_models(kind, struct=struct, template=template)
        return models[0] if models else None
