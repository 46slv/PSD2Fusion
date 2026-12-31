import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.constants import BlendMode, Clipping, CompatibilityMode

from psd2fusion.parse_psd import parse_psd
from psd2fusion.practical import VERSION, convert, sha
from psd2fusion.semantic import walk_layers


def make_group_clip_fixture(path):
    psd = PSDImage.new("RGB", (96, 96))
    psd.compatibility_mode = CompatibilityMode.CLIP_STUDIO_PAINT

    def layer(parent, title, color, top=0, left=0):
        return PixelLayer.frompil(Image.new('RGBA', (32, 32), color), parent, title, top, left)

    layer(psd, 'outer base', (65, 90, 150, 255))
    # Its content does not overlap the later sibling. The sibling must still
    # be clipped by outer base instead of mistakenly by this small folder.
    group = Group.new(psd, 'clipped folder')
    group.blend_mode = BlendMode.NORMAL
    group.clipping = True
    layer(group, 'inner base', (170, 80, 120, 180), 18, 12)
    layer(group, 'inner clip', (230, 180, 50, 110), 20, 11).clipping = True
    layer(psd, 'outer sibling clip', (200, 30, 140, 220), 1, 0).clipping = True
    regular = Group.new(psd, 'normal folder')
    regular.blend_mode = BlendMode.NORMAL
    layer(regular, 'regular child', (11, 52, 29, 128), 44, 39)
    layer(psd, 'clip on normal folder', (15, 128, 100, 92), 48, 45).clipping = True
    psd.save(path)


class RawGroupClippingTests(unittest.TestCase):
    def test_serialized_group_flag_is_not_filtered_by_psdtools(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'fixture.psd'
            make_group_clip_fixture(source)
            reopened = PSDImage.open(source)
            self.assertEqual(reopened.compatibility_mode, CompatibilityMode.PHOTOSHOP)
            self.assertFalse(reopened[1].clipping)
            self.assertEqual(reopened[1]._record.clipping, Clipping.NON_BASE)
            doc = parse_psd(str(source))
            names = {node.name: node for node in walk_layers(doc.children)}
            chains = {chain.base_id: chain.member_ids for chain in doc.clipping_chains}
            self.assertEqual(chains[names['outer base'].id],
                             [names['clipped folder'].id, names['outer sibling clip'].id])
            self.assertEqual(chains[names['inner base'].id], [names['inner clip'].id])
            self.assertEqual(chains[names['normal folder'].id], [names['clip on normal folder'].id])
            self.assertNotIn(names['clipped folder'].id, chains)
            self.assertEqual(names['outer sibling clip'].clipping_base_id, names['outer base'].id)
            self.assertEqual(names['inner clip'].parent_id, names['clipped folder'].id)
            self.assertFalse(reopened[3]._record.clipping)

    def test_clean_graph_uses_distinct_outer_and_inner_clipping_mattes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'fixture.psd'
            make_group_clip_fixture(src)
            result = convert(src, root / 'out')
            comp = (Path(result['output']) / 'PSD2Fusion.comp').read_text(encoding='utf8')
            self.assertIn('PSD clipped layer: clipped folder', comp)
            self.assertIn('PSD clipped layer: outer sibling clip', comp)
            self.assertIn('PSD clipping base matte: outer base', comp)
            self.assertIn('PSD clipping base matte: clipped folder/inner base', comp)
            self.assertIn('PSD clipping base matte: normal folder', comp)
            self.assertNotIn('PSD clipping base matte: clipped folder"', comp)
            self.assertNotIn(' = GroupOperator {', comp)

    def test_upgrade_uses_sibling_output_without_breaking_existing_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'fixture.psd'
            make_group_clip_fixture(src)
            old = Path(convert(src, root / 'out')['output'])
            manifest_path = old / 'manifest.json'
            manifest = json.loads(manifest_path.read_text(encoding='utf8'))
            manifest['practical_version'] = '0.5.0-practical-bbox'
            manifest_path.write_text(json.dumps(manifest), encoding='utf8')
            before = {path.relative_to(old): sha(path) for path in old.rglob('*') if path.is_file()}
            result = convert(src, root / 'out')
            new = Path(result['output'])
            self.assertEqual(result['status'], 'converted')
            self.assertEqual(new.parent, old.parent)
            self.assertNotEqual(new, old)
            self.assertIn(VERSION, new.name)
            self.assertEqual(convert(src, root / 'out')['status'], 'reused')
            self.assertEqual(before, {path.relative_to(old): sha(path) for path in old.rglob('*') if path.is_file()})
