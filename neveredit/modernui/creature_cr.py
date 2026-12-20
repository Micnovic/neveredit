"""wx-free Challenge Rating (CR) estimator for NWN Creature (UTC) GFF files."""


def calculate_challenge_rating(utc_gff):
    """Estimate a creature's Challenge Rating from its ClassList, HP, AC and abilities.

    Follows the standard NWN heuristic: total class levels adjusted for
    HitPoints, NaturalAC, and ability modifiers, clamped to >= 0.25.
    """
    if utc_gff is None or utc_gff.getRoot() is None:
        return 0.0
    root = utc_gff.getRoot()
    class_list = root.entries.get('ClassList', ([],))[0] or []
    total_levels = sum(
        int(st.entries.get('ClassLevel', (0,))[0] or 0)
        for st in class_list
    )
    if total_levels <= 0:
        return 0.25

    cr = float(total_levels)
    max_hp = int(root.entries.get('MaxHitPoints', (0,))[0] or 0)
    expected_hp = max(1, total_levels * 7)
    if max_hp > expected_hp * 1.5:
        cr += 1.0
    elif max_hp < expected_hp * 0.5:
        cr -= 0.5

    nat_ac = int(root.entries.get('NaturalAC', (0,))[0] or 0)
    if nat_ac >= 6:
        cr += nat_ac / 6.0

    abilities = [
        int(root.entries.get(k, (10,))[0] or 10)
        for k in ('Str', 'Dex', 'Con', 'Int', 'Wis', 'Cha')
    ]
    avg_ab = sum(abilities) / 6.0
    if avg_ab > 14.0:
        cr += (avg_ab - 14.0) * 0.25

    cr_adj = int(root.entries.get('CRAdjust', (0,))[0] or 0)
    cr += cr_adj
    return round(max(0.25, cr), 2)


# Standard NWN class IDs (classes.2da) fallback progressions
_FULL_BAB_CLASSES = {0, 4, 6, 7}       # Barbarian, Fighter, Paladin, Ranger
_LOW_BAB_CLASSES = {9, 10}             # Sorcerer, Wizard
_GOOD_FORT_CLASSES = {0, 2, 3, 4, 5, 6, 7}
_GOOD_REF_CLASSES = {1, 5, 8}
_GOOD_WILL_CLASSES = {1, 2, 3, 5, 9, 10}


def _ability_mod(score):
    return (int(score) - 10) // 2


def compute_creature_derived_stats(gff, twoda=None):
    """Compute D&D 3e / NWN derived stats (AC, BAB, Fort/Ref/Will, ability mods) from a UTC GFF."""
    root = gff.getRoot() if gff is not None and hasattr(gff, 'getRoot') else None
    entries = root.entries if root is not None else {}

    def _int(name, default=0):
        return int(entries.get(name, (default,))[0] or 0)

    mods = {
        'str': _ability_mod(_int('Str', 10)),
        'dex': _ability_mod(_int('Dex', 10)),
        'con': _ability_mod(_int('Con', 10)),
        'int': _ability_mod(_int('Int', 10)),
        'wis': _ability_mod(_int('Wis', 10)),
        'cha': _ability_mod(_int('Cha', 10)),
    }

    total_level = 0
    bab = 0
    fort_base = 0
    ref_base = 0
    will_base = 0

    for cls_st in (entries.get('ClassList', ([],))[0] or []):
        if not hasattr(cls_st, 'entries'):
            continue
        cid = int(cls_st.entries.get('Class', (4,))[0] or 0)
        lvl = max(1, int(cls_st.entries.get('ClassLevel', (1,))[0] or 1))
        total_level += lvl

        c_bab = None
        c_fort = c_ref = c_will = None
        if twoda is not None:
            try:
                atk_tbl = str(twoda.cell('classes', cid, 'AttackBonusTable') or '').strip().lower()
                if atk_tbl and atk_tbl != '****':
                    raw_bab = str(twoda.cell(atk_tbl, lvl - 1, 'BAB') or '').strip()
                    if raw_bab and raw_bab != '****':
                        c_bab = int(raw_bab)
                sav_tbl = str(twoda.cell('classes', cid, 'SavingThrowTable') or '').strip().lower()
                if sav_tbl and sav_tbl != '****':
                    rf = str(twoda.cell(sav_tbl, lvl - 1, 'FortSave') or '').strip()
                    rr = str(twoda.cell(sav_tbl, lvl - 1, 'RefSave') or '').strip()
                    rw = str(twoda.cell(sav_tbl, lvl - 1, 'WillSave') or '').strip()
                    if rf and rf != '****':
                        c_fort = int(rf)
                    if rr and rr != '****':
                        c_ref = int(rr)
                    if rw and rw != '****':
                        c_will = int(rw)
            except Exception:
                pass

        if c_bab is None:
            if cid in _FULL_BAB_CLASSES:
                c_bab = lvl
            elif cid in _LOW_BAB_CLASSES:
                c_bab = lvl // 2
            else:
                c_bab = (lvl * 3) // 4
        if c_fort is None:
            c_fort = (2 + lvl // 2) if cid in _GOOD_FORT_CLASSES else (lvl // 3)
        if c_ref is None:
            c_ref = (2 + lvl // 2) if cid in _GOOD_REF_CLASSES else (lvl // 3)
        if c_will is None:
            c_will = (2 + lvl // 2) if cid in _GOOD_WILL_CLASSES else (lvl // 3)

        bab += c_bab
        fort_base += c_fort
        ref_base += c_ref
        will_base += c_will

    ac = 10 + _int('NaturalAC', 0) + mods['dex']
    fort = fort_base + mods['con'] + _int('fortbonus', 0)
    ref = ref_base + mods['dex'] + _int('refbonus', 0)
    will = will_base + mods['wis'] + _int('willbonus', 0)

    return {
        'total_level': total_level,
        'bab': bab,
        'ac': ac,
        'fort': fort,
        'ref': ref,
        'will': will,
        'mods': mods,
    }
