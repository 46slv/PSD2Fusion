"""Native grouped sections: test graph boundaries without private artwork."""
import tempfile
import unittest
from pathlib import Path
from psd2fusion.arrange_layout import arrange_text, parse, _normal_layout_bytes
from psd2fusion.clean_graph import CleanCompiler
from psd2fusion.semantic import ClippingChain, SemanticDocument, SemanticGroup, SemanticLayer

def leaf(key, name, **values):
    return SemanticLayer(key * 16, name, kind='pixel', asset_path=key+'.png', **values)

def graph(children, chains=(), grouped=True, sectioned=True):
    doc=SemanticDocument('fixture.psd','f'*64,'test','1',64,64,children=children,clipping_chains=list(chains))
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/'test.comp'
        CleanCompiler(doc,out,{},group_folders=grouped,section_rail=sectioned).compile()
        return out.read_text(encoding='utf8')

class GroupedSectionTests(unittest.TestCase):
    def test_nested_folder_and_clipping_sections_keep_real_hierarchy(self):
        inner=SemanticGroup('c'*16,'nested',parent_id='d'*16,children=[
            leaf('a','child',parent_id='c'*16),leaf('b','locally-off',parent_id='c'*16,visible=False,effective_visible=False)])
        outer=SemanticGroup('d'*16,'outer',children=[inner],clipping_members=['e'*16],visible=False,effective_visible=False)
        inner.effective_visible=False
        for l in inner.children: l.effective_visible=False
        clip=leaf('e','clip',clipping_base_id=outer.id)
        s=graph([leaf('z','backdrop'),outer,clip],[ClippingChain(outer.id,[clip.id])])
        nodes,scopes=parse(s)
        outer_node=next(n for n,x in nodes.items() if x.reg=='GroupOperator' and x.parent is None)
        nested_node=next(n for n,x in nodes.items() if x.reg=='GroupOperator' and x.parent==outer_node)
        self.assertEqual(len([n for n,x in nodes.items() if x.reg=='GroupOperator']),2)
        self.assertIn(nested_node,scopes[outer_node])
        self.assertEqual(nodes[nested_node].parent,outer_node)
        matte=next(n for n in nodes if n.startswith('ClipMatte'))
        section=next(n for n in nodes if n.startswith('SectionClip'))
        self.assertEqual(nodes[section].parent,None)
        self.assertIn((matte,'Foreground'),nodes[section].inputs)
        self.assertIn(f'{section} = Merge {{\n\t\t\tPassThrough = true',s)
        self.assertEqual(s.count('PassThrough = true'),1)
        self.assertIn('LayerEnabled1 = Input { Value = 1',s)
        self.assertIn('LayerEnabled2 = Input { Value = 0',s)
        self.assertNotIn(' = Underlay {',s)
        arranged,receipt=arrange_text(s)
        self.assertEqual(_normal_layout_bytes(s),_normal_layout_bytes(arranged))
        self.assertTrue(all(g['main_rail_same_y'] and not g['overlapping_positions'] for g in receipt['scopes']))
        self.assertEqual(receipt['nodes'],len(nodes)+4) # clipping Custom expands four hidden polynomials
        self.assertTrue(all(nodes[n].reg=='Merge' for n in receipt['scopes'][0]['main_rail'][1:-1]))

    def test_passthrough_one_router_per_group_no_double_switch(self):
        outer_id='c'*16; inner_id='b'*16
        inner=SemanticGroup(inner_id,'nested',parent_id=outer_id,blend='Pass Through',pass_through=True,
            children=[leaf('a','layer',parent_id=inner_id,blend='Multiply',effective_visible=False)])
        outer=SemanticGroup(outer_id,'hidden pass',blend='Pass Through',pass_through=True,
            children=[inner],visible=False,effective_visible=False)
        inner.effective_visible=False
        s=graph([leaf('z','backdrop'),outer])
        nodes,scopes=parse(s)
        groups=[n for n,x in nodes.items() if x.reg=='GroupOperator']
        self.assertEqual(len(groups),2)
        for n in groups:
            child=[nodes[t] for t in scopes[n]]
            self.assertEqual(sum(v.reg=='PipeRouter' for v in child),1)
            self.assertEqual(sum(v.name.startswith('FolderMerge') for v in child),1)
        self.assertEqual(s.count('MainInput1 = InstanceInput'),2)
        self.assertEqual(s.count('PassThrough = true'),1)
        _,r=arrange_text(s)
        self.assertEqual(r['nodes'],len(nodes)+8)
        self.assertTrue(all(x['overlapping_positions']==0 for x in r['scopes']))

    def test_non_normal_leaf_run_keeps_backdrop(self):
        s=graph([leaf('a','normal'),leaf('b','multiply',blend='Multiply')])
        nodes,_=parse(s)
        self.assertEqual(sum(n.reg=='MultiMerge' for n in nodes.values()),1)
        self.assertNotIn('SectionLayer',s)
        self.assertIn('FuID { "Multiply" }',s)

if __name__=='__main__':unittest.main()
