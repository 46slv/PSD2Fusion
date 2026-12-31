from pathlib import Path
import tempfile,unittest,json
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import BlendMode
from psd2fusion.practical import convert,sha,verified_existing
from psd2fusion.relink import relink

class PracticalTests(unittest.TestCase):
 def fixture(self,path,mode=BlendMode.SOFT_LIGHT):
  p=PSDImage.new('RGB',(16,16));a=p.create_pixel_layer(Image.new('RGB',(16,16),(100,25,9)),name='Base');a.create_mask(Image.new('L',(16,16),128));b=p.create_pixel_layer(Image.new('RGB',(16,16),(12,80,200)),name='Clipped');b.create_mask(Image.new('L',(16,16),170));b.clipping=True;b.blend_mode=mode;b.opacity=192;h=p.create_pixel_layer(Image.new('RGB',(16,16),'white'),name='Hidden');h.visible=False;x=p.create_pixel_layer(Image.new('RGB',(16,16),'red'),name='Hidden_clip');x.clipping=True;p.save(path)
 def test_native_mask_and_reuse(self):
  with tempfile.TemporaryDirectory() as t:
   t=Path(t);src=t/'a.psd';self.fixture(src);before=sha(src);r=convert(src,t/'out',graph_style='strict');d=Path(r['output']);m=json.loads((d/'manifest.json').read_text(encoding='utf8'));comp=d/'PSD2Fusion.comp';s=comp.read_text(encoding='utf8');self.assertIn('Soft Light',s);self.assertNotIn('SoftLight',s);self.assertIn('BitmapMask',s);self.assertIn('EffectMask',s);self.assertIn('ApplyClipBaseMatte',s);self.assertIn('ApplyPixelMask',s);self.assertEqual(len(m['clip_recipes']),2);self.assertIn('PassThrough = true',s);self.assertEqual(len([x for x in m['artifacts']['assets'] if x.startswith('mask:')]),2);self.assertEqual(sha(src),before);self.assertEqual(convert(src,t/'out',graph_style='strict')['status'],'reused');self.assertTrue(verified_existing(d,before,'mask','strict'));self.assertEqual(relink(d).suffix,'.comp');self.assertEqual(sha(comp),m['composition_sha256']);
   (d/'assets'/next(x.name for x in (d/'assets').iterdir())).write_bytes(b'tampered')
   self.assertFalse(verified_existing(d,before,'mask','strict'));r2=convert(src,t/'out',graph_style='strict');self.assertEqual(r2['status'],'converted');self.assertTrue(any(p.is_dir() and '.prev-' in p.name for p in (t/'out').iterdir()));self.assertTrue(verified_existing(Path(r2['output']),before,'mask','strict'))
 def test_hue_uses_host_identifier(self):
  with tempfile.TemporaryDirectory() as t:
   t=Path(t);src=t/'a.psd';self.fixture(src,BlendMode.HUE);rec=convert(src,t/'out',graph_style='strict');graph=(Path(rec['output'])/'PSD2Fusion.comp').read_text(encoding='utf8');self.assertIn('FuID { "Hue" }',graph)
if __name__=='__main__':unittest.main()
