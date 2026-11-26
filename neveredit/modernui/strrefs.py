"""Localized string lookup for the modern viewers.

The legacy :class:`~neveredit.file.CExoLocString.CExoLocString` resolves
strrefs through a global ResourceManager. That is inconvenient for read-only
viewers, which may be attached to a different archive at any time. This module
keeps resolution explicit and wx-free so it can be injected into the viewer
registry.
"""


class StrRefResolver:
    """Resolve strrefs from a main ``dialog.tlk`` and an optional custom TLK."""

    def __init__(self, main_tlk=None, custom_tlk=None, lang_id=0, gender=0):
        self.main_tlk = main_tlk
        self.custom_tlk = custom_tlk
        self.lang_id = lang_id
        self.gender = gender

    @classmethod
    def from_manager(cls, manager, lang_id=0, gender=0):
        """Build a resolver from an initialized ResourceManager."""
        if manager is None:
            return cls(lang_id=lang_id, gender=gender)
        return cls(
            getattr(manager, 'mainDialogFile', None),
            getattr(manager, 'customTlkFile', None),
            lang_id,
            gender,
        )

    @staticmethod
    def is_valid_strref(strref):
        return (
            isinstance(strref, int)
            and strref >= 0
            and strref != 0xFFFFFFFF
        )

    def lookup(self, strref):
        """Return the text for *strref*, or ``None`` when unavailable.

        The high byte follows the NWN convention: bit 0 marks a string from
        the module's custom TLK, with the main TLK as fallback.
        """
        if not self.is_valid_strref(strref):
            return None

        base = strref & 0x00FFFFFF
        alternate = bool((strref & 0xFF000000) >> 24 & 0x01)

        if alternate and self.custom_tlk is not None:
            text = self.custom_tlk.getString(base)
            if text:
                return text

        if self.main_tlk is not None:
            text = self.main_tlk.getString(base if alternate else strref)
            if text is not None:
                return text

        if self.custom_tlk is not None:
            return self.custom_tlk.getString(base)

        return None

    def format_loc_string(self, value):
        """Return readable text for a CExoLocString-like *value*.

        Embedded strings for the selected language/gender take precedence.
        If only another embedded language exists, show it rather than a blank
        field; unresolved strrefs are shown explicitly.
        """
        if value is None:
            return ''

        strref = getattr(value, 'strref', -1)
        strings = getattr(value, 'locStrings', None) or {}
        # GFFStruct.__getitem__ exposes CExoLocString as a raw tuple, while
        # getInterpretedEntry() returns an object. Accept both forms.
        if isinstance(value, tuple) and len(value) == 2:
            strref = value[0]
            if isinstance(value[1], (list, tuple)):
                strings = dict(value[1])
        if strings and not isinstance(strings, dict):
            try:
                strings = dict(strings)
            except (TypeError, ValueError):
                strings = {}

        if isinstance(strings, dict) and strings:
            key = self.lang_id * 2 + self.gender
            text = strings.get(key)
            if text:
                return text
            for index in sorted(strings):
                if strings[index]:
                    return strings[index]

        text = self.lookup(strref)
        if text is not None:
            return text

        if self.is_valid_strref(strref):
            return '<strref {}>'.format(strref)

        return ''
