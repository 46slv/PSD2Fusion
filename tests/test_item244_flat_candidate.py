import tempfile
import unittest
from pathlib import Path
from psd2fusion.practical import PracticalCompiler, SUPPORTED, EXTRA_MODES
from psd2fusion.fusion_comp import FUSION_BLEND_IDS
from psd2fusion.semantic import SemanticDocument, SemanticLayer, SemanticGroup

class FlatCandidateTest(unittest.TestCase):
    def test_readable_names_are_unique_and_preserve_path(self):
        children=[SemanticLayer(id=letter*16,name=name,kind='pixel',parent_id='a'*16,asset_path='x.png') for letter,name in [('b','sky'),('c','sky'),('d','日本語')]]
        folder=SemanticGroup(id='a'*16,name='背景',children=children)
        doc=SemanticDocument('x.psd','e'*64,'test','1',16,16,children=[folder])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'out.comp'; PracticalCompiler(doc,path,'mask',{}).compile();graph=path.read_text(encoding='utf8')
        for name in ('L02_sky','L03_sky','L04','M02_sky','M03_sky','M04'):
            self.assertIn(name+' = ',graph)
        self.assertIn('PSD path: 背景/日本語',graph)
        self.assertNotIn('bbbbbbbbbb',graph)

    def test_hidden_nested_group_and_names(self):
        child=SemanticLayer(id='b'*16, name='日本語 !',kind='pixel',parent_id='a'*16,asset_path='x.png')
        folder=SemanticGroup(id='a'*16,name='フォルダ',visible=False,effective_visible=False,blend='Pass Through',pass_through=True,children=[child])
        doc=SemanticDocument('x.psd','c'*64,'test','1',16,16,children=[folder])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'out.comp'; PracticalCompiler(doc,path,'mask',{}).compile(); graph=path.read_text(encoding='utf8')
        self.assertNotIn('GroupOperator',graph)
        self.assertIn(' = Underlay {',graph)
        self.assertIn('PassThrough = true',graph)
        self.assertIn('フォルダ/日本語 !',graph)
        self.assertIn('PassThroughFolderSource',graph)
        self.assertIn(' = Custom {',graph)

    def test_mode_ids_match_resolve_enumeration(self):
        allowed={'Normal','Screen','Dissolve','Darken','Multiply','Color Burn','LinearBurn','DarkerColor','Lighten','Color Dodge','LinearDodge','LighterColor','Overlay','Soft Light','Hard Light','VividLight','LinearLight','PinLight','HardMix','Difference','Exclusion','Hue','Saturation','Color','Luminosity'}
        doc=SemanticDocument('x','d'*64,'test','1',16,16)
        with tempfile.TemporaryDirectory() as tmp:
            compiler=PracticalCompiler(doc,Path(tmp)/'x.comp','mask',{})
            for mode in SUPPORTED:self.assertIn(compiler._mode_id(mode),allowed,mode)

    def test_all_modes_emit_host_ids_and_approximation_labels(self):
        for mode in sorted(SUPPORTED):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                layer=SemanticLayer(id='e'*16,name='mode layer',kind='pixel',blend=mode,asset_path='x.png')
                doc=SemanticDocument('x','f'*64,'test','1',16,16,children=[layer]);path=Path(tmp)/'out.comp'
                PracticalCompiler(doc,path,'mask',{}).compile();graph=path.read_text(encoding='utf8')
                expected=EXTRA_MODES.get(mode,FUSION_BLEND_IDS.get(mode))
                self.assertIn('FuID { "'+expected+'" }',graph)
                if mode in ('Subtract','Divide'):self.assertIn('APPROXIMATION: PSD '+mode,graph)

