import tempfile
import unittest
from pathlib import Path

from psd2fusion.practical import PracticalCompiler
from psd2fusion.practical import convert
from psd2fusion.semantic import SemanticDocument, SemanticLayer
from PIL import Image
from psd_tools import PSDImage


class NormalFillCandidateTest(unittest.TestCase):
    def test_normal_layer_combines_fill_and_opacity(self):
        layer = SemanticLayer(id='a' * 16, name='Layer', kind='pixel', opacity=0.5, fill_opacity=0.4, asset_path='layer.png')
        doc = SemanticDocument(source_path='test.psd', source_sha256='b' * 64, parser='test', parser_version='1', width=16, height=16, children=[layer])
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'test.comp'
            PracticalCompiler(doc, output, 'mask', {}).compile()
            graph = output.read_text(encoding='utf8')
        self.assertIn('Blend = Input { Value = 0.200000, },', graph)

    def test_psd_fill_and_opacity_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); psd=PSDImage.new('RGB',(8,8))
            layer=psd.create_pixel_layer(Image.new('RGB',(8,8),'red'),name='fill')
            layer.opacity=128; layer.fill_opacity=64; path=root/'fill.psd'; psd.save(path)
            result=convert(path,root/'out'); graph=(Path(result['output'])/'PSD2Fusion.comp').read_text(encoding='utf8')
            self.assertIn('["Layer1.Blend"] = Input { Value = %.6f, },' % (128/255*64/255),graph)

    def test_vector_mask_rasterization(self):
        from psd_tools.constants import Tag
        from psd_tools.psd.vector import VectorMaskSetting, Path as VectorPath, ClosedPath, ClosedKnotLinked
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); psd=PSDImage.new('RGB',(16,16))
            layer=psd.create_pixel_layer(Image.new('RGB',(16,16),'red'),name='vector')
            points=[(.25,.25),(.25,.75),(.75,.75),(.75,.25)]
            knots=[ClosedKnotLinked(preceding=p,anchor=p,leaving=p) for p in points]
            layer.tagged_blocks.set_data(Tag.VECTOR_MASK_SETTING1,path=VectorPath([ClosedPath(items=knots)]))
            path=root/'vector.psd';psd.save(path)
            result=convert(path,root/'out'); out=Path(result['output']); masks=list((out/'assets').glob('mask-*.png'))
            self.assertEqual(len(masks),1)
            alpha=Image.open(masks[0]).getchannel('A')
            self.assertEqual(alpha.getpixel((0,0)),0)
            self.assertEqual(alpha.getpixel((8,8)),255)

    def test_clipping_base_fill_applies_before_matte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); psd=PSDImage.new('RGB',(8,8))
            base=psd.create_pixel_layer(Image.new('RGB',(8,8),'red'),name='base');base.fill_opacity=64
            member=psd.create_pixel_layer(Image.new('RGB',(8,8),'blue'),name='member');member.clipping=True
            path=root/'clip.psd';psd.save(path);result=convert(path,root/'out')
            graph=(Path(result['output'])/'PSD2Fusion.comp').read_text(encoding='utf8')
            self.assertIn('ClipBaseFill',graph)
            self.assertIn('Blend = Input { Value = %.6f, },' % (64/255),graph)

