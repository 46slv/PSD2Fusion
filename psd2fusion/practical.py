"""Independent production-oriented adapter. No change to historical compiler.

Native editable Merge/ChannelBoolean/AlphaDivide/AlphaMultiply only; mask style
is selected explicitly and accepted only by host QA. No flattened document.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,sys,time,unicodedata
from pathlib import Path
from collections import Counter
from typing import Optional
from PIL import Image
from psd_tools import PSDImage
from .parse_psd import parse_psd
from .semantic import walk_layers,index_layers
from .assets import _raw_by_id,_children,_paste_clipped
from . import fusion_comp as f
from .manifest import write_manifest

VERSION='0.2.1-practical-native'
NATIVE_BITMAP_SETTINGS={'verified':True,'reg':'BitmapMask','image_input':'Image','channel_input':'Channel','alpha_value':'Alpha','output':'Mask'}
EXTRA_MODES={'Darken':'Darken','Lighten':'Lighten','Linear Burn':'LinearBurn','Soft Light':'Soft Light','Hard Light':'Hard Light'}
# Native IDs originally enumerated by PSD2Fusion; new IDs are candidates until
# same actual host render is compared, never silently replaced by Normal.
SUPPORTED={'Normal','Multiply','Screen','Linear Dodge','Overlay',*EXTRA_MODES}


def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as src:
        for b in iter(lambda:src.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def write_json(p,obj):
    p=Path(p);t=p.with_suffix(p.suffix+'.tmp');t.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8');t.replace(p)


def preflight(doc,psd):
    raw=_raw_by_id(doc.children,_children(psd));errors=[];mask_info={}
    for node in walk_layers(doc.children):
        r=raw[node.id]
        if node.blend not in SUPPORTED and not (node.is_group and node.pass_through and node.opacity==1):errors.append((node.id,'unsupported blend',node.blend))
        if node.fill_opacity is not None:errors.append((node.id,'fill opacity',node.fill_opacity))
        if node.is_group and node.pass_through and node.opacity!=1:errors.append((node.id,'pass-through opacity',node.opacity))
        if node.kind not in ('pixel','group','type','smartobject'):errors.append((node.id,'layer kind',node.kind))
        if getattr(r,'has_vector_mask',lambda:False)():errors.append((node.id,'vector mask','not translated'))
        m=getattr(r,'mask',None)
        if m is not None:
            if m.disabled:
                mask_info[node.id]={'disabled':True,'bbox':list(m.bbox)}
            else:
                # PSD's advanced mask parameters (density/feather/real combination)
                # require an explicit implementation rather than silent omission.
                if m.parameters is not None or m.has_real():errors.append((node.id,'advanced/real mask','not translated'))
                elif node.is_group and node.pass_through:errors.append((node.id,'pass-through group mask','not translated'))
                else:mask_info[node.id]={'disabled':False,'bbox':list(m.bbox),'background':int(m.background_color)}
        try:
            effects=r.effects
            if len(effects) and getattr(effects,'enabled',True):errors.append((node.id,'layer effects','not translated'))
        except (AttributeError,TypeError):pass
    for chain in doc.clipping_chains:
        if not chain.blend_clipped_as_group:errors.append((chain.base_id,'clbl=false','unsupported strict; do not approximate'))
    if doc.depth!=8 or doc.color_mode!='RGB':errors.append(('document','requires 8-bit RGB',(doc.color_mode,doc.depth)))
    try:
        from psd_tools.constants import Resource
        if psd.image_resources.get_data(Resource.ICC_PROFILE):errors.append(('document','embedded ICC','profile transform not qualified'))
    except (AttributeError,KeyError):pass
    if errors:raise ValueError('Unsupported PSD semantics (no silent flatten): '+json.dumps(errors,ensure_ascii=False))
    return raw,mask_info


def materialize(doc,raw,mask_info,out):
    assets={};mask_paths={};ad=out/'assets';ad.mkdir(exist_ok=True)
    # Retain hidden pixel derivatives too; hidden layers are disconnected in
    # the composition and have a visibility marker in the manifest.
    for node in walk_layers(doc.children):
        r=raw[node.id]
        if not node.is_group:
            im=r.topil()
            canvas=Image.new('RGBA',(doc.width,doc.height))
            if im is None:
                if r.has_pixels() or node.bbox[2]>node.bbox[0] or node.bbox[3]>node.bbox[1]:raise ValueError('non-empty layer raster cache unavailable: '+node.id)
                node.warnings.append('Empty PSD pixel layer: transparent editable placeholder')
            else:_paste_clipped(canvas,im.convert('RGBA'),node.bbox[0],node.bbox[1])
            p=ad/('layer-'+node.id+'.png');canvas.save(p,compress_level=3)
            node.asset_id=node.id;node.asset_path=p.relative_to(out).as_posix();
            if node.kind!='pixel':node.decision='selectively-baked';node.warnings.append('Only the stored raster cache is editable in Fusion, not the original object/text')
            assets[node.id]={'path':node.asset_path,'sha256':sha(p),'bbox':list(node.bbox),'size':[doc.width,doc.height],'visible':node.effective_visible,'decision':node.decision}
        if node.id in mask_info and not mask_info[node.id]['disabled']:
            info=mask_info[node.id];m=r.mask;im=m.topil(real=False,layer_sized=False)
            if im is None:raise ValueError('pixel mask raster unavailable: '+node.id)
            canvas=Image.new('L',(doc.width,doc.height),info['background']);canvas.paste(im.convert('L'),tuple(info['bbox'][:2]));rgba=Image.new('RGBA',canvas.size,(0,0,0,0));rgba.putalpha(canvas);p=ad/('mask-'+node.id+'.png');rgba.save(p,compress_level=3);mask_paths[node.id]=p.relative_to(out).as_posix()
            assets['mask:'+node.id]={'path':mask_paths[node.id],'sha256':sha(p),'bbox':info['bbox'],'size':[doc.width,doc.height],'decision':'separate pixel matte, native editable Merge In'}
    return assets,mask_paths


class PracticalCompiler(f._Compiler):
    def __init__(self,doc,output,style,mask_paths,mask_settings=None):
        super().__init__(doc,str(output),'strict');self.style=style;self.mask_paths=mask_paths;self.mask_settings=dict(NATIVE_BITMAP_SETTINGS if mask_settings is None else mask_settings);self.layout_scopes={};self._scope_refs=[];self.clip_recipes=[];self.hidden_detached=[]
    def name(self,role,layer_id):
        layer=self.lookup.get(layer_id);label=unicodedata.normalize('NFKD',layer.name if layer else '').encode('ascii','ignore').decode();label=re.sub('[^A-Za-z0-9]+','_',label).strip('_')[:24]
        return super().name(role+('_'+label if label else ''),layer_id)
    def position(self,row=0,depth=0):
        # Every nested GroupOperator has its own viewport; preserve outer flow
        # position and never offset by thousands of internal node positions.
        tool_list=self._current_tools;key=id(tool_list)
        if key not in self.layout_scopes:self._scope_refs.append(tool_list);self.layout_scopes[key]=0.0
        self._x=self.layout_scopes[key]+150.0;self.layout_scopes[key]=self._x
        return (self._x,float(row)*100.0)
    def _mode_id(self,mode):
        if mode in EXTRA_MODES:self.blend_modes.add(mode);return EXTRA_MODES[mode]
        return super()._mode_id(mode)
    def _emit(self,node):self._current_tools.append(node)
    def _new(self,role,layer,row,depth):return self.name(role,layer.id),self.position(row,depth)
    def _mask_layer(self,result,node,depth,scope):
        if node.id not in self.mask_paths:return result
        n,xy=self._new('PSD_PixelMask'+scope,node,3,depth);path=os.path.abspath(os.path.join(os.path.dirname(self.output_path),self.mask_paths[node.id]));self._emit(f._loader(n,path,'Editable PSD user pixel mask: '+node.name,*xy));d,xy=self._new('MaskFloat'+scope,node,3,depth);self._emit(f._change_depth(d,f._Source(n),'Pixel mask float32',*xy));m,xy=self._new('ApplyPixelMask'+scope,node,2,depth);self._emit(f._merge(m,f._Source(d),result.output,'Normal',1,'PSD pixel mask: replace visibility through native Merge Operator=In, editable mask Loader',*xy,operator='In'));self.merge_count+=1;return f._ItemResult(f._Source(m),f._Source(m),result.consumed_backdrop,result.backdrop_consumer)
    def leaf(self,layer,depth,scope):return self._mask_layer(super().leaf(layer,depth,scope),layer,depth,scope)
    def group(self,layer,backdrop,depth,scope):return self._mask_layer(super().group(layer,backdrop,depth,scope),layer,depth,scope)
    def sequence(self,items,backdrop,depth,scope):
        hidden_bases={x.id for x in items if not x.effective_visible};visible=[]
        for x in items:
            if (not x.effective_visible and not x.clipping_base_id) or x.clipping_base_id in hidden_bases:
                # Org review: detached native Loader nodes preserve source bits;
                # never let a visible clipped sibling escape a hidden base.
                if not x.is_group and x.asset_path:
                    self._clipping_loader_rows[x.id]=5;self.leaf(x,depth,scope+'Hidden');self.hidden_detached.append(x.id)
                continue
            visible.append(x)
        return super().sequence(visible,backdrop,depth,scope)
    def clipping_subtree(self,base_result,base,members,depth,scope):
        if self.style=='legacy' or any(x.blend=='Linear Dodge' for x in members):
            self.clip_recipes.append({'base':base.id,'recipe':'legacy standard-nodes, late-clamp or reference'});return super().clipping_subtree(base_result,base,members,depth,scope)
        # Work inside the clip group in straight opaque RGB. Each member's
        # actual opacity/coverage controls the native Merge, then the base's
        # original alpha is attached ONCE to the entire local stack. This is
        # not source-over onto the fractional base (which would increase A).
        a,xy=self._new('ClipBaseStraight'+scope,base,1,depth);self._emit(f._alpha_divide(a,base_result.output,'Clip base straight: '+base.name,*xy));o,xy=self._new('ClipBaseOpaque'+scope,base,1,depth);self._emit(f._channel_boolean_force_opaque(o,f._Source(a),'Clip local stack: straight RGB, alpha 1',*xy));current=f._Source(o)
        mask,xy=self._new('ClipBaseMatte'+scope,base,3,depth);self._emit(f._channel_boolean_attach_alpha(mask,f._Source(self._root_background_name),base_result.matte,'SHARED PSD CLIPPING MASK: alpha of '+base.name+'; edit the base alpha or matte upstream',*xy));fixed=f._Source(mask)
        count=0
        for i,member in enumerate(members):
            if not member.effective_visible:continue
            row=i-len(members);self._clipping_loader_rows[member.id]=row;node=self.item(member,current,depth,scope);self.clip_count+=1;count+=1
            if member.blend=='Normal':
                n,xy=self._new('ClipMerge'+scope,member,row,depth);self._emit(f._merge(n,current,node.output,'Normal',member.opacity,'PSD clipped Normal: '+member.name+'; member A, final base matte',*xy));current=f._Source(n);self.merge_count+=1;continue
            s,xy=self._new('ClipMemberStraight'+scope,member,row,depth);self._emit(f._alpha_divide(s,node.output,'Clip member straight: '+member.name,*xy));opaque,xy=self._new('ClipMemberOpaque'+scope,member,row,depth);self._emit(f._channel_boolean_force_opaque(opaque,f._Source(s),'Clip member blend RGB domain',*xy))
            fn,xy=self._new('ClipBlend'+scope,member,row,depth);mode=self.mode_id(member)
            if self.style=='mask':
                # Fusion's native EffectMask can take an explicit alpha bitmap.
                # Exact ID/selector is supplied only after actual host probe.
                ms=self.mask_settings; assert ms.get('verified'), 'native EffectMask path needs explicit tested bitmap settings'
                mn,mxy=self._new('ClipMemberMask'+scope,member,row-1,depth);inputs=[f._input_connection(ms['image_input'],node.output),f._input_value(ms['channel_input'],('FuID { '+f._quote(str(ms['alpha_value']))+' }') if isinstance(ms['alpha_value'],str) else str(ms['alpha_value']))];self._emit(f._simple_tool(mn,ms['reg'],inputs,'PSD member coverage (alpha)',*mxy));self._emit(f._merge(fn,current,f._Source(opaque),mode,member.opacity,'PSD clipped blend '+member.blend+': '+member.name+'; native mask',*xy,effect_mask=f._Source(mn,ms.get('output','Mask'))));current=f._Source(fn);self.merge_count+=1
            else:
                self._emit(f._merge(fn,current,f._Source(opaque),mode,1,'PSD blend mode '+member.blend+': '+member.name,*xy));clamp,cxy=self._new('ClipClamp'+scope,member,row,depth);self._emit(f._brightness_contrast_clamp(clamp,f._Source(fn),'PSD blend result bounded to SDR before member opacity',*cxy));at,axy=self._new('ClipMemberCoverage'+scope,member,row,depth);self._emit(f._channel_boolean_attach_alpha(at,f._Source(clamp),node.output,'Editable member alpha mask',*axy));pm,pxy=self._new('ClipMemberPMA'+scope,member,row,depth);self._emit(f._alpha_multiply(pm,f._Source(at),'Apply member matte',*pxy));n,nxy=self._new('ClipMerge'+scope,member,row,depth);self._emit(f._merge(n,current,f._Source(pm),'Normal',member.opacity,'PSD clipped opacity: '+member.name,*nxy));current=f._Source(n);self.merge_count+=2
        at,xy=self._new('ApplyClipBaseMatte'+scope,base,3,depth);self._emit(f._channel_boolean_attach_alpha(at,current,fixed,'PSD clipping output: apply shared original base alpha exactly once',*xy));pm,xy=self._new('ClipOutput'+scope,base,2,depth);self._emit(f._alpha_multiply(pm,f._Source(at),'Apply base matte; preserve original base coverage',*xy));self.clip_recipes.append({'base':base.id,'mask':fixed.name,'members':count,'recipe':self.style+' native straight clip stack with shared base alpha'});return f._ItemResult(f._Source(pm),base_result.matte)


def verified_existing(out,source_sha,style):
    mp=out/'manifest.json'
    if not mp.is_file() or (out/'.incomplete').exists():return False
    m=json.loads(mp.read_text(encoding='utf8'));a=m['artifacts'];return m.get('source_sha256')==source_sha and m.get('practical_style')==style and m.get('practical_version')==VERSION and (out/a['composition']).is_file() and sha(out/a['composition'])==m.get('composition_sha256') and all((out/v['path']).is_file() and sha(out/v['path'])==v['sha256'] for v in a['assets'].values())


def convert(src,outroot,style='mask',mask_settings=None,compare_legacy=False):
    src=Path(src).resolve(strict=True);outroot=Path(outroot).resolve();source_sha=sha(src);out=outroot/(src.stem+'-'+source_sha[:10]);
    if out.exists():
        if verified_existing(out,source_sha,style):return {'status':'reused','output':str(out),'source_sha256':source_sha}
        raise FileExistsError('Existing output is incomplete or different; choose a new output folder: '+str(out))
    doc=parse_psd(str(src));psd=PSDImage.open(src);raw,mask_info=preflight(doc,psd);out.mkdir(parents=True,exist_ok=False);(out/'.incomplete').write_text('Incomplete until manifest and asset hashes verify',encoding='utf8');t=time.monotonic();assets,mask_paths=materialize(doc,raw,mask_info,out);compiler=PracticalCompiler(doc,out/'PSD2Fusion.comp',style,mask_paths,mask_settings);graph=compiler.compile();graph['clipping_recipe']='shared base alpha native clip stack '+style
    # A private secondary reference graph uses exact same layer assets; no
    # duplicate extraction or flatten. It is never the user's primary file.
    if compare_legacy:
        oracle=PracticalCompiler(doc,out/'LegacyReference.comp','legacy',mask_paths);graph['legacy_reference']=oracle.compile()
    m=doc.to_dict();m.update({'practical_version':VERSION,'practical_style':style,'native_mode_candidates':sorted(SUPPORTED),'graph':graph,'clip_recipes':compiler.clip_recipes,'native_mode_ids':{m:EXTRA_MODES.get(m,f.FUSION_BLEND_IDS.get(m)) for m in sorted(SUPPORTED)},'hidden_detached':compiler.hidden_detached,'pixel_masks':mask_info,'artifacts':{'composition':'PSD2Fusion.comp','assets':assets},'composition_sha256':sha(out/'PSD2Fusion.comp'),'conversion_sec':time.monotonic()-t,'warnings':['Layer assets are raster pixels, not Photoshop vector/text edit state.','Hidden source leaves are detached; reconnect intentionally.','Native render quality must be independently checked.']});write_json(out/'manifest.json',m);(out/'.incomplete').unlink();assert verified_existing(out,source_sha,style);return {'status':'converted','output':str(out),'graph':graph,'seconds':m['conversion_sec'],'source_sha256':source_sha}


def main(argv=None):
    p=argparse.ArgumentParser(description='PSD→Fusion native editable conversion / batch');p.add_argument('source');p.add_argument('-o','--output',required=True);p.add_argument('--style',choices=['compact','legacy','mask'],default='mask');p.add_argument('--mask-settings');p.add_argument('--compare-legacy',action='store_true');a=p.parse_args(argv);source=Path(a.source).resolve(strict=True);out=Path(a.output).resolve();paths=[source] if source.is_file() else sorted(p for p in source.rglob('*') if p.is_file() and p.suffix.lower()=='.psd' and p.resolve().is_relative_to(source));settings=json.loads(Path(a.mask_settings).read_text(encoding='utf8')) if a.mask_settings else None;fail=0
    for src in paths:
        try:print(json.dumps(convert(src,out,a.style,settings,a.compare_legacy),ensure_ascii=False),flush=True)
        except Exception as exc:fail+=1;print(json.dumps({'status':'error','source':src.name,'error':str(exc)},ensure_ascii=False),flush=True)
    return 2 if fail or not paths else 0
if __name__=='__main__':raise SystemExit(main())
