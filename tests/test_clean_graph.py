import re
import tempfile
import unittest
from pathlib import Path
from psd2fusion.clean_graph import CleanCompiler
from psd2fusion.practical import PracticalCompiler, materialize
from psd2fusion.arrange_layout import arrange_text
from psd2fusion.semantic import ClippingChain, SemanticDocument, SemanticGroup, SemanticLayer
from PIL import Image

class CleanGraphTests(unittest.TestCase):
    def compile(self, children, chains=(), masks=None):
        doc=SemanticDocument('test.psd','f'*64,'test','1',64,64,children=children,clipping_chains=list(chains))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.comp';CleanCompiler(doc,path,masks or {}).compile();return path.read_text(encoding='utf8')
    def test_order_visibility_opacity_and_alpha(self):
        a=SemanticLayer('a'*16,'下',kind='pixel',asset_path='a.png')
        b=SemanticLayer('b'*16,'top',kind='pixel',asset_path='b.png',visible=False,opacity=.5,fill_opacity=.4)
        graph=self.compile([a,b])
        self.assertIn('LayerOrder = Input { Value = ScriptVal { { [0] = 1, 2 } }, }',graph)
        self.assertIn('LayerName1 = Input { Value = "下"',graph)
        self.assertIn('LayerEnabled2 = Input { Value = 0',graph)
        self.assertIn('["Layer2.Blend"] = Input { Value = 0.200000',graph)
        self.assertEqual(graph.count('["Clip1.PNGFormat.PostMultiply"] = Input { Value = 1'),2)
        for bad in (' = ChangeDepth {',' = AlphaDivide {',' = ChannelBoolean {',' = AlphaMultiply {',' = GroupOperator {'):self.assertNotIn(bad,graph)
    def test_clipping_uses_original_base_matte_once(self):
        a=SemanticLayer('a'*16,'base',kind='pixel',asset_path='a.png',clipping_members=['b'*16])
        b=SemanticLayer('b'*16,'clip',kind='pixel',asset_path='b.png',clipping_base_id=a.id)
        graph=self.compile([a,b],[ClippingChain(a.id,[b.id])])
        self.assertIn('ClipStraight01_base = Custom {',graph)
        self.assertIn('r1/max(a1,0.000001)',graph)
        self.assertIn('Operator = Input { Value = FuID { "In" }',graph)
        self.assertIn('PSD clipping base matte: base',graph)
    def test_folder_mask_and_top_level_underlays(self):
        a=SemanticLayer('a'*16,'sky',kind='pixel',asset_path='a.png',parent_id='c'*16)
        b=SemanticLayer('b'*16,'山',kind='pixel',asset_path='b.png',parent_id='d'*16)
        c=SemanticGroup('c'*16,'空',children=[a]);d=SemanticGroup('d'*16,'山',children=[b])
        graph=self.compile([c,d],masks={c.id:'mask.png'})
        self.assertIn(' = BitmapMask {',graph)
        self.assertIn('EffectMask = Input { SourceOp = "Mask',graph)
        self.assertIn('PSD folder: 空',graph)
        boxes=[tuple(map(float,x)) for x in re.findall(r'UnderlayInfo \{ Pos = \{ ([-.0-9]+), ([-.0-9]+) \}, Size = \{ ([-.0-9]+), ([-.0-9]+)',graph)]
        self.assertEqual(len(boxes),2)
        x1,y1,w1,h1=boxes[0];x2,y2,w2,h2=boxes[1]
        self.assertLess(x1+w1/2,x2-w2/2)
        positions=re.findall(r'(?:OperatorInfo|UnderlayInfo) \{ Pos = \{ ([-.0-9]+), ([-.0-9]+)',graph)
        self.assertEqual(len(positions),len(set(positions)))
    def test_arranger_reduces_nested_underlays_without_changing_processing(self):
        leaf=SemanticLayer('a'*16,'leaf',kind='pixel',asset_path='a.png',parent_id='b'*16)
        child=SemanticGroup('b'*16,'child',parent_id='c'*16,children=[leaf])
        root=SemanticGroup('c'*16,'root',children=[child])
        doc=SemanticDocument('x','f'*64,'test','1',64,64,children=[root])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'strict.comp';PracticalCompiler(doc,path,'mask',{}).compile();before=path.read_text(encoding='utf8')
        after,receipt=arrange_text(before)
        self.assertEqual(before.count(' = Underlay {'),2)
        self.assertEqual(after.count(' = Underlay {'),1)
        self.assertEqual(receipt['removed_nested_underlays'],1)
        for name in ('Loader',' = Merge {',' = MediaOut {'):
            self.assertEqual(before.count(name),after.count(name))
    def test_pass_through_folder_mask_keeps_a_switch_and_bitmap(self):
        leaf=SemanticLayer('a'*16,'leaf',kind='pixel',asset_path='a.png',parent_id='b'*16)
        folder=SemanticGroup('b'*16,'masked',blend='Pass Through',pass_through=True,visible=False,children=[leaf])
        graph=self.compile([folder],masks={folder.id:'mask.png'})
        self.assertIn(' = BitmapMask {',graph)
        self.assertIn('PSD folder switch: masked',graph)
        self.assertIn('PassThrough = true',graph)
        self.assertIn('EffectMask = Input { SourceOp = "FolderBitmap',graph)
    def test_cropped_assets_centers_and_int8_background(self):
        class Raw:
            def topil(self):return Image.new('RGBA',(13,11),(255,0,0,255))
            def has_pixels(self):return True
        layer=SemanticLayer('a'*16,'odd',kind='pixel',bbox=(7,19,20,30))
        doc=SemanticDocument('x','f'*64,'test','1',64,64,children=[layer])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);assets,masks=materialize(doc,{layer.id:Raw()},{},root,'clean')
            with Image.open(root/assets[layer.id]['path']) as im:self.assertEqual(im.size,(17,17))
            # padded right/bottom to Resolve-safe minimum, parity-preserving (odd->17)
            self.assertEqual(layer.asset_bbox,(7,19,24,36))
            path=root/'out.comp';CleanCompiler(doc,path,masks).compile();graph=path.read_text(encoding='utf8')
        self.assertIn('["Layer1.Center"] = Input { Value = { 0.242187500000, 0.570312500000 }',graph)
        self.assertIn('Depth = Input { Value = 1, }',graph)
        self.assertNotIn(' = Transform {',graph)
    def test_crop_clamps_to_document_and_uses_alpha_bounds(self):
        class Raw:
            def topil(self):
                im=Image.new('RGBA',(10,10));im.paste((255,0,0,255),(2,3,9,9));return im
            def has_pixels(self):return True
        layer=SemanticLayer('a'*16,'cut',kind='pixel',bbox=(-4,-2,6,8))
        doc=SemanticDocument('x','f'*64,'test','1',64,64,children=[layer])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);assets,_=materialize(doc,{layer.id:Raw()},{},root,'clean')
            with Image.open(root/assets[layer.id]['path']) as im:self.assertEqual(im.size,(17,16))
        self.assertEqual(layer.asset_bbox,(0,1,17,17))

    def test_hidden_clip_base_disables_members(self):
        a=SemanticLayer('a'*16,'hiddenbase',kind='pixel',asset_path='a.png',visible=False,effective_visible=False,clipping_members=['b'*16])
        b=SemanticLayer('b'*16,'member',kind='pixel',asset_path='b.png',clipping_base_id='a'*16)
        graph=self.compile([a,b],[ClippingChain('a'*16,['b'*16])])
        matte=re.search(r'ClipMatte01_hiddenbase = Merge \{(.*?)\n\t\},',graph,re.S)
        self.assertIsNotNone(matte);self.assertIn('PassThrough = true',matte.group(1))
    def test_clipped_nonnormal_member_blends_in_straight_rgb(self):
        a=SemanticLayer('a'*16,'base',kind='pixel',asset_path='a.png',clipping_members=['b'*16])
        b=SemanticLayer('b'*16,'burn',kind='pixel',asset_path='b.png',blend='Linear Burn',clipping_base_id='a'*16)
        graph=self.compile([a,b],[ClippingChain('a'*16,['b'*16])])
        self.assertIn('ClipMemberSt',graph);self.assertIn('ClipMemberCo',graph)
        self.assertIn('"LinearBurn"',graph);self.assertNotIn('ProcessAlpha = Input { Value = 0',graph)
    def test_clipped_normal_member_keeps_alpha_compositing(self):
        a=SemanticLayer('a'*16,'base',kind='pixel',asset_path='a.png',clipping_members=['b'*16])
        b=SemanticLayer('b'*16,'soft',kind='pixel',asset_path='b.png',clipping_base_id='a'*16)
        graph=self.compile([a,b],[ClippingChain('a'*16,['b'*16])])
        self.assertNotIn('ProcessAlpha = Input { Value = 0',graph);self.assertNotIn('ClipMemberSt',graph)

    def test_group_clip_base_after_pixel_uses_accumulated_matte(self):
        p=SemanticLayer('p'*16,'pix',kind='pixel',asset_path='p.png')
        e=SemanticLayer('e'*16,'eye',kind='pixel',asset_path='e.png',parent_id='g'*16)
        g=SemanticGroup('g'*16,'grp',children=[e],clipping_members=['m'*16])
        m=SemanticLayer('m'*16,'member',kind='pixel',asset_path='m.png',clipping_base_id='g'*16)
        graph=self.compile([p,g,m],[ClippingChain('g'*16,['m'*16])])
        matte=re.search(r'ClipMatte\w* = Merge \{(.*?)\n\t\},',graph,re.S)
        self.assertIsNotNone(matte)
        bg=re.search(r'Background = Input \{ SourceOp = "(\w+)"',matte.group(1)).group(1)
        stack=re.search(re.escape(bg)+r' = MultiMerge \{(.*?)\n\t\},',graph,re.S)
        self.assertIsNotNone(stack);self.assertIn('LayerName1 = Input { Value = "grp"',stack.group(1));self.assertIn('SourceOp = "MM01_pix"',stack.group(1))
    def test_group_clip_base_after_group_keeps_group_matte(self):
        e1=SemanticLayer('e'*16,'eye',kind='pixel',asset_path='e.png',parent_id='h'*16)
        h=SemanticGroup('h'*16,'prev',children=[e1])
        e=SemanticLayer('f'*16,'eye2',kind='pixel',asset_path='f.png',parent_id='g'*16)
        g=SemanticGroup('g'*16,'grp',children=[e],clipping_members=['m'*16])
        m=SemanticLayer('m'*16,'member',kind='pixel',asset_path='m.png',clipping_base_id='g'*16)
        graph=self.compile([h,g,m],[ClippingChain('g'*16,['m'*16])])
        matte=re.search(r'ClipMatte\w* = Merge \{(.*?)\n\t\},',graph,re.S)
        self.assertIsNotNone(matte)
        bg=re.search(r'Background = Input \{ SourceOp = "(\w+)"',matte.group(1)).group(1)
        self.assertTrue(bg.endswith('_eye2'),bg)

if __name__=='__main__':unittest.main()
