"""Helpers for displaying a GFF structure in a wx TreeListCtrl."""

from neveredit.file.GFFFile import FIELDTYPENAMES


TYPE_NAMES = {value: name for name, value in FIELDTYPENAMES.items()}
MAX_DEPTH = 32


def _type_name(type_id):
    return TYPE_NAMES.get(type_id, str(type_id))


def _format_value(value, type_name, resolver=None):
    if type_name == 'VOID' or isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        preview = raw[:64].hex()
        return preview + ('...' if len(raw) > 64 else '')
    if type_name == 'CExoLocString' and (
            hasattr(value, 'locStrings') or hasattr(value, 'getString')):
        if resolver is not None:
            return resolver.format_loc_string(value)
        try:
            return value.getString()
        except Exception:
            pass
    if isinstance(value, list):
        return '[{} items]'.format(len(value))
    return repr(value)


def _add_struct(tree, parent, struct, depth=0, resolver=None):
    if struct is None or depth > MAX_DEPTH:
        return
    try:
        labels = sorted(struct.getEntryNames())
    except Exception:
        return

    for label in labels:
        try:
            value, type_id = struct.getEntry(label)
        except Exception:
            continue
        type_name = _type_name(type_id)

        if type_name == 'Struct':
            item = tree.AppendItem(parent, label)
            tree.SetItemText(item, 1, 'Struct')
            _add_struct(tree, item, value, depth + 1, resolver)
        elif type_name == 'List':
            children = value or []
            item = tree.AppendItem(parent, label)
            tree.SetItemText(item, 1, 'List ({} items)'.format(len(children)))
            for index, child in enumerate(children):
                child_item = tree.AppendItem(item, '[{}]'.format(index))
                if hasattr(child, 'entries'):
                    tree.SetItemText(child_item, 1, 'Struct')
                    _add_struct(tree, child_item, child, depth + 1, resolver)
                else:
                    tree.SetItemText(child_item, 1, _format_value(child, '', resolver))
        else:
            item = tree.AppendItem(parent, label)
            tree.SetItemText(item, 1, _format_value(value, type_name, resolver))


def populate_gff_tree(tree, gff, resolver=None):
    """Replace *tree* contents with the parsed GFF file *gff*."""
    tree.DeleteAllItems()
    if tree.GetColumnCount() == 0:
        tree.AppendColumn('Field')
        tree.AppendColumn('Value')
    root = tree.AppendItem(tree.GetRootItem(), 'GFF root')
    tree.SetItemText(root, 1, '{} {}'.format(gff.type, gff.version))
    _add_struct(tree, root, gff.getRoot(), resolver=resolver)
    tree.Expand(root)
