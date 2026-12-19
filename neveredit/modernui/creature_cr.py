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
