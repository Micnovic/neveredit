"""Helpers for displaying a GFF structure in a wx TreeListCtrl."""

from neveredit.edit.gff_path import GFFPath, resolve_node
from neveredit.file.GFFFile import FIELDTYPENAMES


TYPE_NAMES = {value: name for name, value in FIELDTYPENAMES.items()}
MAX_DEPTH = 32


def _type_name(type_id):
    return TYPE_NAMES.get(type_id, str(type_id))


def _decode_header(val):
    if isinstance(val, bytes):
        return val.decode('latin1', errors='replace')
    return str(val or '')


def _format_value(value, type_name, resolver=None):
    if type_name == 'VOID' or isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        preview = raw[:64].hex()
        return preview + ('...' if len(raw) > 64 else '')
    if type_name == 'CExoLocString' and (
            hasattr(value, 'locStrings') or hasattr(value, 'getString')
            or (isinstance(value, tuple) and len(value) == 2)):
        if resolver is not None:
            return resolver.format_loc_string(value)
        try:
            return value.getString()
        except Exception:
            pass
    if isinstance(value, list):
        return '{} items'.format(len(value))
    return repr(value)


def _format_struct(struct):
    try:
        return 'Struct (id={})'.format(struct.getType())
    except Exception:
        return 'Struct'


def _add_struct(tree, parent, struct, parent_path, path_map, depth=0, resolver=None):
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
        field_path = parent_path.child_field(label)

        if type_name == 'Struct':
            item = tree.AppendItem(parent, label)
            tree.SetItemText(item, 1, 'Struct')
            tree.SetItemText(item, 2, _format_struct(value))
            tree.SetItemData(item, field_path)
            path_map[field_path] = item
            _add_struct(tree, item, value, field_path, path_map, depth + 1, resolver)
        elif type_name == 'List':
            children = value or []
            item = tree.AppendItem(parent, label)
            tree.SetItemText(item, 1, 'List')
            tree.SetItemText(item, 2, '{} items'.format(len(children)))
            tree.SetItemData(item, field_path)
            path_map[field_path] = item
            for index, child in enumerate(children):
                item_path = field_path.child_index(index)
                child_item = tree.AppendItem(item, '[{}]'.format(index))
                tree.SetItemData(child_item, item_path)
                path_map[item_path] = child_item
                if hasattr(child, 'entries'):
                    tree.SetItemText(child_item, 1, 'Struct')
                    tree.SetItemText(child_item, 2, _format_struct(child))
                    _add_struct(tree, child_item, child, item_path, path_map, depth + 1, resolver)
                else:
                    tree.SetItemText(child_item, 1, '')
                    tree.SetItemText(child_item, 2, _format_value(child, '', resolver))
        else:
            item = tree.AppendItem(parent, label)
            tree.SetItemText(item, 1, type_name)
            tree.SetItemText(item, 2, _format_value(value, type_name, resolver))
            tree.SetItemData(item, field_path)
            path_map[field_path] = item


def populate_gff_tree(tree, gff, resolver=None):
    """Replace *tree* contents with *gff* and return ``{GFFPath: TreeListItem}``."""
    tree.DeleteAllItems()
    if tree.GetColumnCount() == 0:
        tree.AppendColumn('Field', width=220)
        tree.AppendColumn('Type', width=110)
        tree.AppendColumn('Value', width=360)

    path_map = {}
    root_path = GFFPath()
    root_struct = gff.getRoot()
    root = tree.AppendItem(tree.GetRootItem(), 'GFF root')
    tree.SetItemText(
        root, 1,
        '{} {}'.format(_decode_header(gff.type).strip(), _decode_header(gff.version).strip()).strip(),
    )
    tree.SetItemText(root, 2, _format_struct(root_struct) if root_struct is not None else '')
    tree.SetItemData(root, root_path)
    path_map[root_path] = root

    _add_struct(tree, root, root_struct, root_path, path_map, resolver=resolver)
    tree.Expand(root)
    return path_map


def update_gff_tree_item(tree, item, gff, path, resolver=None):
    """Refresh a single tree row in-place after an edit or undo/redo."""
    if item is None or not item.IsOk():
        return
    node = resolve_node(gff, path)
    if node.kind in ('root_struct', 'struct_field', 'list_item'):
        tree.SetItemText(item, 2, _format_struct(node.value))
    elif node.kind == 'list_field':
        children = node.value or []
        tree.SetItemText(item, 2, '{} items'.format(len(children)))
    else:
        tree.SetItemText(item, 1, node.type_name)
        tree.SetItemText(item, 2, _format_value(node.value, node.type_name, resolver))
