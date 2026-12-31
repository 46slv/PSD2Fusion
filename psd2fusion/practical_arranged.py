
"""Standalone PSD2Fusion conversion with a separately named layout-only comp."""
from __future__ import annotations
from pathlib import Path
import argparse,json
from .practical import convert
from .arrange_layout import arrange_file

def convert_arranged(source,output,style='mask',mask_settings=None,compare_legacy=False,graph_style='clean'):
    rec=convert(source,output,style,mask_settings,compare_legacy,graph_style)
    d=Path(rec['output'])
    relinked=d/'PSD2Fusion-relinked.comp'
    src=relinked if relinked.is_file() else d/'PSD2Fusion.comp'
    target=src.with_name(src.stem+'-arranged.comp')
    receipt=arrange_file(src,target,version_fallback=True)
    rec['arranged_comp']=receipt['output'];rec['layout_position_only']=receipt['position_only']
    return rec

def main(argv=None):
    p=argparse.ArgumentParser(description='PSD to Fusion with layout-only arranged alternative')
    p.add_argument('source');p.add_argument('-o','--output',required=True)
    p.add_argument('--style',choices=['compact','legacy','mask'],default='mask')
    p.add_argument('--graph-style',choices=['clean','strict','grouped','sectioned'],default='sectioned')
    p.add_argument('--mask-settings');p.add_argument('--compare-legacy',action='store_true')
    a=p.parse_args(argv);source=Path(a.source).resolve(strict=True);out=Path(a.output).resolve()
    paths=[source] if source.is_file() else sorted(x for x in source.rglob('*') if x.is_file() and x.suffix.lower()=='.psd' and x.resolve().is_relative_to(source))
    settings=json.loads(Path(a.mask_settings).read_text('utf8')) if a.mask_settings else None;fail=0
    for src in paths:
        try:print(json.dumps(convert_arranged(src,out,a.style,settings,a.compare_legacy,a.graph_style),ensure_ascii=False),flush=True)
        except Exception as exc:fail+=1;print(json.dumps({'status':'error','source':src.name,'error':str(exc)},ensure_ascii=False),flush=True)
    return 2 if fail or not paths else 0
if __name__=='__main__':raise SystemExit(main())
