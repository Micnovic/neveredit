"""Tests for Phase 4A: 3D doors, creature equipment/wings/tails, water, weather, grass."""

from types import SimpleNamespace

from neveredit.file.GFFFile import GFFFile, GFFStruct
from neveredit.modernui.area_map_model import MapObject, AreaMapModel, TileCell, build_area_map_model
from neveredit.modernui.area_scene_model import build_area_scene_model
from neveredit.modernui.gl_renderer import is_water_mesh
from neveredit.modernui.object_models import ObjectModelResolver


class _Fake2DA:
    def __init__(self, columns, rows):
        self.columnLabels = list(columns)
        self.rows = rows

    def getEntry(self, row, col):
        return self.rows[row][col]


class _FakeResources:
    def __init__(self, tables=None, models=None, items=None):
        self._tables = tables or {}
        self._models = set(models or ())
        self._items = items or {}

    def get_parsed_resource(self, resref, ext):
        ext = ext.upper()
        if ext == '2DA':
            return self._tables.get(resref.lower())
        if ext == 'UTI':
            return self._items.get(resref.lower())
        return None

    def find_entry(self, resref, ext):
        if ext.upper() == 'MDL' and resref.lower() in self._models:
            return SimpleNamespace(resref=resref.lower(), ext='MDL')
        return None


def test_door_animation_state_propagates_to_scene_model():
    area = AreaMapModel(
        name='Test',
        width=1,
        height=1,
        tiles=[TileCell(tile_id=0)],
        objects=[
            MapObject(
                kind='door', label='Gate', tag='door_1', template='nw_door',
                x=5.0, y=5.0, z=0.0, bearing=90.0,
                model_resrefs=('door_wood',), animation_state=1,
            ),
        ],
    )
    scene = build_area_scene_model(area)
    assert len(scene.objects) == 1
    assert scene.objects[0].animation_state == 1
    door_instances = [m for m in scene.models if m.is_door]
    assert len(door_instances) == 1
    assert door_instances[0].door_state == 1


def test_creature_equipment_armor_weapons_cloak_wings_and_tail():
    tables = {
        'appearance': _Fake2DA(
            ['MODELTYPE', 'RACE', 'HEAD_NAME'],
            {0: {'MODELTYPE': 'P', 'RACE': 'h', 'HEAD_NAME': 'head_g'}},
        ),
        'baseitems': _Fake2DA(
            ['ItemClass'],
            {
                1: {'ItemClass': 'wswls'},  # longsword (3-part)
                14: {'ItemClass': 'wshsm'},  # small shield (single-part)
                17: {'ItemClass': 'helm'},   # helmet
                80: {'ItemClass': 'cloak'},  # cloak
            },
        ),
        'wingmodel': _Fake2DA(['MODEL'], {1: {'MODEL': 'w_angel'}}),
        'tailmodel': _Fake2DA(['MODEL'], {1: {'MODEL': 't_lizard'}}),
    }

    ar = GFFStruct(0)
    ar.add('BaseItem', 16, 'INT')
    ar.add('ArmorPart_Torso', 5, 'BYTE')
    ar.add('Metal1Color', 12, 'BYTE')

    sr = GFFStruct(0)
    sr.add('BaseItem', 1, 'INT')
    sr.add('ModelPart1', 1, 'BYTE')
    sr.add('ModelPart2', 2, 'BYTE')
    sr.add('ModelPart3', 1, 'BYTE')

    shr = GFFStruct(0)
    shr.add('BaseItem', 14, 'INT')
    shr.add('ModelPart1', 1, 'BYTE')

    clr = GFFStruct(0)
    clr.add('BaseItem', 80, 'INT')
    clr.add('ModelPart1', 1, 'BYTE')

    models = {
        'pmh0', 'pmh0_chest005', 'pmh0_head001',
        'wswls_t_001', 'wswls_m_002', 'wswls_b_001',
        'wshsm_001', 'cloak_001', 'w_angel', 't_lizard',
    }
    res = _FakeResources(
        tables=tables,
        models=models,
        items={
            'my_armor': ar,
            'my_sword': sr,
            'my_shield': shr,
            'my_cloak': clr,
        },
    )

    utc = GFFStruct(0)
    utc.add('Appearance_Type', 0, 'WORD')
    utc.add('Gender', 0, 'BYTE')
    utc.add('Phenotype', 0, 'INT')
    utc.add('BodyPart_Torso', 1, 'BYTE')
    utc.add('Appearance_Head', 1, 'BYTE')
    utc.add('Wings_New', 1, 'DWORD')
    utc.add('Tail_New', 1, 'DWORD')

    eq_armor = GFFStruct(2)
    eq_armor.add('EquippedRes', 'my_armor', 'ResRef')
    eq_sword = GFFStruct(16)
    eq_sword.add('EquippedRes', 'my_sword', 'ResRef')
    eq_shield = GFFStruct(32)
    eq_shield.add('EquippedRes', 'my_shield', 'ResRef')
    eq_cloak = GFFStruct(64)
    eq_cloak.add('EquippedRes', 'my_cloak', 'ResRef')
    utc.add('Equip_ItemList', [eq_armor, eq_sword, eq_shield, eq_cloak], 'List')

    resolver = ObjectModelResolver(resources=res)
    cm = resolver.resolve_creature(utc)
    assert cm is not None
    part_map = {(p.resref, p.node) for p in cm.parts}
    assert ('pmh0_chest005', 'torso_g') in part_map
    assert ('wswls_t_001', 'rhand') in part_map
    assert ('wswls_m_002', 'rhand') in part_map
    assert ('wswls_b_001', 'rhand') in part_map
    assert ('wshsm_001', 'lhand') in part_map
    assert ('cloak_001', 'torso_g') in part_map
    assert ('w_angel', 'torso_g') in part_map
    assert ('t_lizard', 'pelvis_g') in part_map
    assert cm.palette[2] == 12  # Metal1Color overridden from armor


def test_is_water_mesh_detection():
    assert is_water_mesh(SimpleNamespace(name='ttr01_water01', texture=''))
    assert is_water_mesh(SimpleNamespace(name='mesh01', texture='wat_river01'))
    assert not is_water_mesh(SimpleNamespace(name='stone_floor', texture='ttr01_grass'))
