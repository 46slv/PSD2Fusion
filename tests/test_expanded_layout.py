import unittest
from psd2fusion.expanded_layout import Extent, pack, enclosing_view, overlaps, fits_view

class ExpandedLayoutTests(unittest.TestCase):
    def test_real_extents_and_independent_rail_columns(self):
        p={'a':(0,0),'g1':(0,-70),'b':(200,0),'g2':(200,-70),'c':(400,0),'loader':(400,-70)}
        e={n:Extent() for n in p};e['g1']=Extent.group((800,550,400,24.2424));e['g2']=Extent.group((600,300,300,24.2424))
        xy=pack(p,e,0)
        self.assertEqual([xy[n][1] for n in ('a','b','c')],[0,0,0])
        self.assertFalse(overlaps(xy,e,30))
        self.assertGreater(xy['g1'][1]*-1,xy['g2'][1]*-1)
        self.assertLess(abs(xy['loader'][1]),100) # unrelated branch stays compact
        inner,size=enclosing_view(xy,e)
        self.assertTrue(fits_view(inner,e,size,40))
        self.assertFalse(overlaps(inner,e,30))
    def test_bottom_up_child_bounds(self):
        p={'x':(0,0),'y':(180,0)};e={n:Extent() for n in p};p=pack(p,e,0);p,size=enclosing_view(p,e)
        outer={'nestedA':(0,-70),'nestedB':(180,-70),'MergeA':(0,0),'MergeB':(180,0)}
        ee={n:Extent.group(size) if n.startswith('nested') else Extent() for n in outer}
        outer=pack(outer,ee,0);out,osize=enclosing_view(outer,ee)
        self.assertFalse(overlaps(out,ee,30));self.assertTrue(fits_view(out,ee,osize,40))
        self.assertEqual(out['MergeA'][1],out['MergeB'][1])
