"""Relink generated Fusion .comp into a NEW file after moving its folder."""
import argparse,json,re
from pathlib import Path
from .practical import sha
from .fusion_comp import _quote

def relink(directory):
 d=Path(directory).resolve(strict=True);m=json.loads((d/'manifest.json').read_text(encoding='utf8'));comp=d/m['artifacts']['composition'];assert sha(comp)==m['composition_sha256'],'source comp changed; do not guess references';files={}
 for a in m['artifacts']['assets'].values():
  p=(d/a['path']).resolve(strict=True);assert p.is_relative_to(d) and sha(p)==a['sha256'],'asset moved outside folder or changed';files[p.name]=p
 seen=[]
 def replace(x):
  old=x.group(1).replace('\\\\','\\').replace('\\"','"');name=Path(old).name
  if name not in files:raise ValueError('unknown Loader path: '+name)
  seen.append(name);return 'Filename = '+_quote(str(files[name]))
 s=re.sub(r'Filename\s*=\s*"((?:\\.|[^"\\])*)"',replace,comp.read_text(encoding='utf8'));assert seen,'no Loader references found';out=d/'PSD2Fusion-relinked.comp';
 if out.exists():
  if out.read_text(encoding='utf8')==s:return out
  raise FileExistsError('Relink output already exists and differs: '+str(out))
 out.write_text(s,encoding='utf8',newline='\n');return out
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('conversion_folder');a=p.parse_args();print(relink(a.conversion_folder))
