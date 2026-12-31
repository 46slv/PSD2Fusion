"""Independent production-oriented adapter. No change to historical compiler.

Native editable Merge/ChannelBoolean/AlphaDivide/AlphaMultiply only; mask style
is selected explicitly and accepted only by host QA. No flattened document.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,sys,time,unicodedata
from pathlib import Path
from collections import Counter
from typing import Optional
from PIL import Image,ImageChops,ImageOps
from psd_tools import PSDImage
from .parse_psd import parse_psd
from .semantic import walk_layers,index_layers
from .assets import _raw_by_id,_children,_paste_clipped
from . import fusion_comp as f
from .manifest import write_manifest

VERSION='0.5.6-practical-bbox'
NATIVE_BITMAP_SETTINGS={'verified':True,'reg':'BitmapMask','image_input':'Image','channel_input':'Channel','alpha_value':'Alpha','output':'Mask'}
EXTRA_MODES={'Darken':'Darken','Lighten':'Lighten','Linear Burn':'LinearBurn','Soft Light':'Soft Light','Hard Light':'Hard Light','Color Burn':'Color Burn','Color Dodge':'Color Dodge','Hard Mix':'HardMix','Subtract':'Difference','Divide':'Normal'}
# Native IDs originally enumerated by PSD2Fusion; new IDs are candidates until
# same actual host render is compared, never silently replaced by Normal.
SUPPORTED=set(f.FUSION_BLEND_IDS)|set(EXTRA_MODES)


def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as src:
        for b in iter(lambda:src.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def write_json(p,obj):
    p=Path(p);t=p.with_suffix(p.suffix+'.tmp');t.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8');t.replace(p)

def _still_name(role, layer_id):
    # Resolve can detect a frame number even when digits are followed by
    # letters. Encode hexadecimal IDs as letters only, preserving uniqueness.
    return role+'-'+layer_id.translate(str.maketrans('0123456789abcdef','abcdefghijklmnop'))+'-still.png'


def preflight(doc,psd):
    raw=_raw_by_id(doc.children,_children(psd));errors=[];mask_info={}
    for node in walk_layers(doc.children):
        r=raw[node.id]
        if node.blend not in SUPPORTED and not (node.is_group and node.pass_through and node.opacity==1):errors.append((node.id,'unsupported blend',node.blend))
        if node.fill_opacity is not None and node.clipping_base_id and node.blend=='Linear Dodge':errors.append((node.id,'linear dodge clipped fill opacity','not qualified'))
        if node.is_group and node.pass_through and (node.clipping_members or node.clipping_base_id):errors.append((node.id,'pass-through clipping group','not qualified'))
        if node.kind not in ('pixel','group','type','smartobject'):errors.append((node.id,'layer kind',node.kind))
        vector=getattr(r,'vector_mask',None)
        if vector is not None and not vector.disabled:mask_info[node.id]={'vector':True,'disabled':False}
        m=getattr(r,'mask',None)
        if m is not None:
            if m.disabled:
                if node.id not in mask_info:mask_info[node.id]={'disabled':True,'bbox':list(m.bbox)}
            else:
                # PSD's advanced mask parameters (density/feather/real combination)
                # require an explicit implementation rather than silent omission.
                if m.parameters is not None or m.has_real():errors.append((node.id,'advanced/real mask','not translated'))
                else:mask_info[node.id]={**mask_info.get(node.id,{}),'pixel':True,'disabled':False,'bbox':list(m.bbox),'background':int(m.background_color)}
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


def materialize(doc,raw,mask_info,out,graph_style='strict'):
    assets={};mask_paths={};ad=out/'assets';ad.mkdir(exist_ok=True)
    # Retain hidden pixel derivatives too; hidden layers are disconnected in
    # the composition and have a visibility marker in the manifest.
    for node in walk_layers(doc.children):
        r=raw[node.id]
        if not node.is_group:
            im=r.topil()
            if im is None:
                if r.has_pixels() or node.bbox[2]>node.bbox[0] or node.bbox[3]>node.bbox[1]:raise ValueError('non-empty layer raster cache unavailable: '+node.id)
                node.warnings.append('Empty PSD pixel layer: transparent editable placeholder')
            if graph_style=='clean':
                x0,y0=node.bbox[:2]
                if im is not None:
                    im=im.convert('RGBA');extent=im.getchannel('A').getbbox()
                    if extent:
                        left=max(0,x0+extent[0]);top=max(0,y0+extent[1]);right=min(doc.width,x0+extent[2]);bottom=min(doc.height,y0+extent[3])
                    else:left=top=right=bottom=0
                else:left=top=right=bottom=0
                if right>left and bottom>top:
                    canvas=im.crop((left-x0,top-y0,right-x0,bottom-y0))
                else:
                    canvas=Image.new('RGBA',(1,1));left=top=0;right=bottom=1
                # Resolve MediaIn renders very small PNGs (e.g. 10x8) black;
                # pad right/bottom transparently to a safe 16x16 minimum and
                # expand asset_bbox to the padded extent so Center placement
                # (computed from asset_bbox) keeps pixels exactly aligned.
                # Pad only by an even amount per axis: changing width/height
                # parity shifts Fusion Center mapping by half a pixel
                # (verified on device: 13x11 padded to 16x16 lost 1px on the
                # right/bottom edges, padded to 17x17 it is exact).
                def _pad_target(n):
                    t=max(16,n)
                    return t+1 if (t-n)%2 else t
                if canvas.size[0]<16 or canvas.size[1]<16:
                    padded=Image.new('RGBA',(_pad_target(canvas.size[0]),_pad_target(canvas.size[1])))
                    padded.paste(canvas,(0,0));canvas=padded
                node.asset_bbox=(left,top,left+canvas.size[0],top+canvas.size[1])
            else:
                canvas=Image.new('RGBA',(doc.width,doc.height))
                if im is not None:_paste_clipped(canvas,im.convert('RGBA'),node.bbox[0],node.bbox[1])
                node.asset_bbox=None
            # Avoid digit runs, which Resolve can interpret as frame numbers.
            p=ad/_still_name('layer',node.id);canvas.save(p,compress_level=3)
            node.asset_id=node.id;node.asset_path=p.relative_to(out).as_posix();
            if node.kind!='pixel':node.decision='selectively-baked';node.warnings.append('Only the stored raster cache is editable in Fusion, not the original object/text')
            assets[node.id]={'path':node.asset_path,'sha256':sha(p),'bbox':list(node.bbox),'asset_bbox':list(node.asset_bbox) if node.asset_bbox else [0,0,doc.width,doc.height],'size':list(canvas.size),'visible':node.effective_visible,'decision':node.decision}
        if node.id in mask_info and not mask_info[node.id]['disabled']:
            info=mask_info[node.id];canvas=Image.new('L',(doc.width,doc.height),255)
            if info.get('pixel'):
                m=r.mask;im=m.topil(real=False,layer_sized=False)
                if im is None:raise ValueError('pixel mask raster unavailable: '+node.id)
                canvas=Image.new('L',(doc.width,doc.height),info['background']);canvas.paste(im.convert('L'),tuple(info['bbox'][:2]))
            if info.get('vector'):
                import numpy as np
                from psd_tools.composite.vector import draw_vector_mask
                pixels=draw_vector_mask(r);vector=Image.fromarray(np.uint8(np.clip(pixels[:,:,0],0,1)*255))
                if r.vector_mask.inverted:vector=ImageOps.invert(vector)
                canvas=ImageChops.multiply(canvas,vector)
            rgba=Image.new('RGBA',canvas.size,(0,0,0,0));rgba.putalpha(canvas);p=ad/_still_name('mask',node.id);rgba.save(p,compress_level=3);mask_paths[node.id]=p.relative_to(out).as_posix()
            assets['mask:'+node.id]={'path':mask_paths[node.id],'sha256':sha(p),'bbox':info.get('bbox',[0,0,doc.width,doc.height]),'size':[doc.width,doc.height],'decision':'pixel/vector raster matte, native editable Merge In'}
    return assets,mask_paths


class PracticalCompiler(f._Compiler):
    def __init__(self,doc,output,style,mask_paths,mask_settings=None):
        super().__init__(doc,str(output),'strict');self.style=style;self.mask_paths=mask_paths;self.mask_settings=dict(NATIVE_BITMAP_SETTINGS if mask_settings is None else mask_settings);self.layout_scopes={};self._scope_refs=[];self.clip_recipes=[];self.hidden_detached=[];self.pass_reconstruct=set()
    def name(self,role,layer_id):
        layer=self.lookup.get(layer_id);label=unicodedata.normalize('NFKD',layer.name if layer else '').encode('ascii','ignore').decode();label=re.sub('[^A-Za-z0-9]+','_',label).strip('_')[:16]
        # Keep IDs stable and readable without embedding opaque PSD hashes.
        if not hasattr(self,'_layer_numbers'):
            self._layer_numbers={item.id:i for i,item in enumerate(walk_layers(self.doc.children),1)}
        number=self._layer_numbers.get(layer_id,0)
        if role.startswith('Loader'):prefix='L'
        elif role.startswith('Merge'):prefix='M'
        elif role.startswith('Folder_'):prefix='Folder'
        else:prefix=re.sub('[^A-Za-z0-9]+','',role)[:32] or 'Node'
        base=f'{prefix}{number:02d}'+('_'+label if label else '')
        candidate=base;suffix=2
        while candidate in self.used_names:
            candidate=f'{base}_{suffix}';suffix+=1
        self.used_names.add(candidate);self.node_count+=1
        return candidate
    def position(self,row=0,depth=0):
        # Every nested GroupOperator has its own viewport; preserve outer flow
        # position and never offset by thousands of internal node positions.
        tool_list=self._current_tools;key=id(tool_list)
        if key not in self.layout_scopes:self._scope_refs.append(tool_list);self.layout_scopes[key]=0.0
        self._x=self.layout_scopes[key]+150.0;self.layout_scopes[key]=self._x
        return (self._x,float(row)*100.0)
    def _mode_id(self,mode):
        if mode not in SUPPORTED:raise ValueError('Unsupported blend mode: '+mode)
        self.blend_modes.add(mode)
        return EXTRA_MODES.get(mode,f.FUSION_BLEND_IDS.get(mode))
    def _emit(self,node):self._current_tools.append(node)
    def _bypass(self,name):
        for index in range(len(self._current_tools)-1,-1,-1):
            node=self._current_tools[index]
            if node.startswith(name+' = Merge {'):
                self._current_tools[index]=node.replace(' = Merge {',' = Merge {\n\tPassThrough = true,',1)
                return
        raise ValueError('Unable to retain hidden merge: '+name)
    def _path(self, layer):
        parts=[layer.name]; parent=layer.parent_id
        while parent and parent in self.lookup:
            item=self.lookup[parent]; parts.append(item.name); parent=item.parent_id
        return '/'.join(reversed(parts))
    def merge_item(self, backdrop, result, layer, depth, scope, comment_prefix='PSD layer merge', opacity=None, mode=None, backdrop_consumer=None):
        selected_mode = layer.blend if mode is None else mode
        if selected_mode == 'Pass Through':
            selected_mode = 'Normal'; mode = 'Normal'
        effective_opacity = layer.opacity if opacity is None else opacity
        if layer.fill_opacity is not None and not layer.clipping_members:
            effective_opacity *= layer.fill_opacity
        if layer.id in self.pass_reconstruct:effective_opacity=1
        output=super().merge_item(backdrop, result, layer, depth, scope, comment_prefix, effective_opacity, mode, backdrop_consumer)
        for index in range(len(self._current_tools)-1,-1,-1):
            node=self._current_tools[index]
            if node.startswith(output.name+' = Merge {'):
                comment=f._quote(comment_prefix+': '+layer.name)
                self._current_tools[index]=node.replace(comment,f._quote(comment_prefix+': '+layer.name+'; PSD path: '+self._path(layer)),1)
                break
        if selected_mode in ('Subtract','Divide'):
            for index in range(len(self._current_tools)-1,-1,-1):
                node=self._current_tools[index]
                if node.startswith(output.name+' = Merge {'):
                    note='APPROXIMATION: PSD '+selected_mode+' uses Fusion '+EXTRA_MODES[selected_mode]+'; '
                    self._current_tools[index]=node.replace('Comments = Input { Value = "','Comments = Input { Value = "'+note,1)
                    break
        if not layer.visible:
            self._bypass(output.name)
        return output
    def _new(self,role,layer,row,depth):return self.name(role,layer.id),self.position(row,depth)
    def _mask_layer(self,result,node,depth,scope):
        if node.id not in self.mask_paths:return result
        n,xy=self._new('PSD_PixelMask'+scope,node,3,depth);path=os.path.abspath(os.path.join(os.path.dirname(self.output_path),self.mask_paths[node.id]));self._emit(f._loader(n,path,'Editable PSD user pixel mask: '+node.name,*xy));d,xy=self._new('MaskFloat'+scope,node,3,depth);self._emit(f._change_depth(d,f._Source(n),'Pixel mask float32',*xy));m,xy=self._new('ApplyPixelMask'+scope,node,2,depth);self._emit(f._merge(m,f._Source(d),result.output,'Normal',1,'PSD pixel mask: replace visibility through native Merge Operator=In, editable mask Loader',*xy,operator='In'));self.merge_count+=1;return f._ItemResult(f._Source(m),f._Source(m),result.consumed_backdrop,result.backdrop_consumer)
    def leaf(self,layer,depth,scope):
        first=len(self._current_tools)
        result=super().leaf(layer,depth,scope)
        original=f._quote('PSD layer: '+layer.name)
        self._current_tools[first]=self._current_tools[first].replace(original,f._quote('PSD layer: '+layer.name+'; PSD path: '+self._path(layer)),1)
        return self._mask_layer(result,layer,depth,scope)
    def group(self,layer,backdrop,depth,scope):
        if not layer.children:
            return f._ItemResult(backdrop,backdrop,True)
        first_index=len(self._current_tools)
        native_pass=layer.pass_through and layer.opacity >= .999999 and layer.fill_opacity in (None,1) and layer.visible and layer.id not in self.mask_paths
        if native_pass:
            nested=self.sequence(layer.children,backdrop,depth+1,scope+'P')
            result=f._ItemResult(nested.output,nested.output,True,nested.backdrop_consumer)
        elif layer.pass_through:
            # Evaluate children against the real parent backdrop, then encode
            # the difference as an Over source. This makes a single bypassed
            # Merge able to switch the whole pass-through folder without
            # isolating its blend modes from the backdrop.
            nested=self.sequence(layer.children,backdrop,depth+1,scope+'P')
            factor='n1'
            inputs=[f._input_connection('Image1',backdrop),f._input_connection('Image2',nested.output),f._input_value('NumberIn1',str(layer.opacity*(layer.fill_opacity if layer.fill_opacity is not None else 1)))]
            if layer.id in self.mask_paths:
                mn,xy=self._new('FolderMask'+scope,layer,3,depth);path=os.path.abspath(os.path.join(os.path.dirname(self.output_path),self.mask_paths[layer.id]));self._emit(f._loader(mn,path,'PSD folder mask: '+self._path(layer),*xy));inputs.append(f._input_connection('Image3',f._Source(mn)));factor='n1*a3'
            inputs += [f._input_value('Intermediate1',f._quote('if(a1>=0.999999,1,('+factor+')*(a2-a1)/max(1-a1,0.000001))'))]
            for channel in ('r','g','b'):
                inputs.append(f._input_value({'r':'RedExpression','g':'GreenExpression','b':'BlueExpression'}[channel],f._quote(channel+'1*i1+('+factor+')*('+channel+'2-'+channel+'1)')))
            inputs.append(f._input_value('AlphaExpression',f._quote('i1')))
            name,xy=self._new('PassThroughFolderSource'+scope,layer,1,depth);self._emit(f._simple_tool(name,'Custom',inputs,'PSD pass-through folder output; parent backdrop preserved: '+self._path(layer),*xy))
            self.pass_reconstruct.add(layer.id);result=f._ItemResult(f._Source(name),f._Source(name))
        else:
            bg=self.name('GroupCanvas'+scope,layer.id); x,y=self.position(0,depth+1)
            self._emit(f._background(bg,self.doc.width,self.doc.height,'PSD folder canvas: '+self._path(layer),x,y))
            nested=self.sequence(layer.children,f._Source(bg),depth+1,scope+'I')
            result=self._mask_layer(f._ItemResult(nested.output,nested.output),layer,depth,scope)
        boxes=[]
        for text in self._current_tools[first_index:]:
            pos=re.search(r'Pos\s*=\s*\{\s*([-+.0-9]+)\s*,\s*([-+.0-9]+)\s*\}',text)
            if not pos:continue
            x,y=map(float,pos.groups());size=re.search(r'Size\s*=\s*\{\s*([-+.0-9]+)\s*,\s*([-+.0-9]+)\s*\}',text) if ' = Underlay {' in text else None
            w,h=map(float,size.groups()) if size else (150.0,100.0)
            boxes.append((x-w/2,y-h/2,x+w/2,y+h/2))
        if not boxes:return result
        left=min(b[0] for b in boxes)-80; top=min(b[1] for b in boxes)-80
        right=max(b[2] for b in boxes)+80; bottom=max(b[3] for b in boxes)+80
        under=self.name('Folder_'+re.sub('[^A-Za-z0-9]+','_',layer.name).strip('_')[:20],layer.id)
        note='PSD folder: '+self._path(layer)
        if layer.pass_through and not native_pass:note+='; backdrop-preserving toggle boundary (Custom + Merge)'
        self._emit('%s = Underlay {\n\tColors = { TileColor = { R = 0.22, G = 0.35, B = 0.45 }, },\n\tInputs = { Comments = Input { Value = %s, }, },\n\tViewInfo = UnderlayInfo { Pos = { %.3f, %.3f }, Size = { %.3f, %.3f } },\n},' % (under,f._quote(note),(left+right)/2,top,right-left,bottom-top))
        self.group_count+=1
        return result
    def sequence(self,items,backdrop,depth,scope):
        saved=[x.effective_visible for x in items]
        try:
            for x in items:x.effective_visible=True
            return super().sequence(items,backdrop,depth,scope)
        finally:
            for x,value in zip(items,saved):x.effective_visible=value
    def clipping_subtree(self,base_result,base,members,depth,scope):
        if base.fill_opacity is not None:
            n,xy=self._new('ClipBaseFill'+scope,base,2,depth)
            self._emit(f._merge(n,f._Source(self._root_background_name),base_result.output,'Normal',base.fill_opacity,'PSD clipping base fill opacity before shared matte: '+self._path(base),*xy))
            base_result=f._ItemResult(f._Source(n),f._Source(n));self.merge_count+=1
        if self.style=='legacy' or any(x.blend=='Linear Dodge' for x in members):
            if any(not x.visible for x in members):raise ValueError('Hidden clipped layer requires the editable native clip path')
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
            member_opacity=member.opacity*(member.fill_opacity if member.fill_opacity is not None else 1)
            if member.blend=='Normal':
                n,xy=self._new('ClipMerge'+scope,member,row,depth);self._emit(f._merge(n,current,node.output,'Normal',member.opacity * (member.fill_opacity if member.fill_opacity is not None else 1),'PSD clipped Normal: '+member.name+'; member A, final base matte',*xy));current=f._Source(n);self.merge_count+=1
                if not member.visible:self._bypass(n)
                continue
            s,xy=self._new('ClipMemberStraight'+scope,member,row,depth);self._emit(f._alpha_divide(s,node.output,'Clip member straight: '+member.name,*xy));opaque,xy=self._new('ClipMemberOpaque'+scope,member,row,depth);self._emit(f._channel_boolean_force_opaque(opaque,f._Source(s),'Clip member blend RGB domain',*xy))
            fn,xy=self._new('ClipBlend'+scope,member,row,depth);mode=self.mode_id(member)
            if self.style=='mask':
                # Fusion's native EffectMask can take an explicit alpha bitmap.
                # Exact ID/selector is supplied only after actual host probe.
                ms=self.mask_settings; assert ms.get('verified'), 'native EffectMask path needs explicit tested bitmap settings'
                mn,mxy=self._new('ClipMemberMask'+scope,member,row-1,depth);inputs=[f._input_connection(ms['image_input'],node.output),f._input_value(ms['channel_input'],('FuID { '+f._quote(str(ms['alpha_value']))+' }') if isinstance(ms['alpha_value'],str) else str(ms['alpha_value']))];self._emit(f._simple_tool(mn,ms['reg'],inputs,'PSD member coverage (alpha)',*mxy));comment='PSD clipped blend '+member.blend+': '+member.name+'; native mask';comment+=(' [APPROXIMATION: Fusion '+mode+']') if member.blend in ('Subtract','Divide') else '';self._emit(f._merge(fn,current,f._Source(opaque),mode,member_opacity,comment,*xy,effect_mask=f._Source(mn,ms.get('output','Mask'))));current=f._Source(fn);self.merge_count+=1
            else:
                self._emit(f._merge(fn,current,f._Source(opaque),mode,1,'PSD blend mode '+member.blend+': '+member.name,*xy));clamp,cxy=self._new('ClipClamp'+scope,member,row,depth);self._emit(f._brightness_contrast_clamp(clamp,f._Source(fn),'PSD blend result bounded to SDR before member opacity',*cxy));at,axy=self._new('ClipMemberCoverage'+scope,member,row,depth);self._emit(f._channel_boolean_attach_alpha(at,f._Source(clamp),node.output,'Editable member alpha mask',*axy));pm,pxy=self._new('ClipMemberPMA'+scope,member,row,depth);self._emit(f._alpha_multiply(pm,f._Source(at),'Apply member matte',*pxy));n,nxy=self._new('ClipMerge'+scope,member,row,depth);self._emit(f._merge(n,current,f._Source(pm),'Normal',member_opacity,'PSD clipped opacity: '+member.name,*nxy));current=f._Source(n);self.merge_count+=2
            if not member.visible:self._bypass(current.name)
        at,xy=self._new('ApplyClipBaseMatte'+scope,base,3,depth);self._emit(f._channel_boolean_attach_alpha(at,current,fixed,'PSD clipping output: apply shared original base alpha exactly once',*xy));pm,xy=self._new('ClipOutput'+scope,base,2,depth);self._emit(f._alpha_multiply(pm,f._Source(at),'Apply base matte; preserve original base coverage',*xy));self.clip_recipes.append({'base':base.id,'mask':fixed.name,'members':count,'recipe':self.style+' native straight clip stack with shared base alpha'});return f._ItemResult(f._Source(pm),base_result.matte)


def verified_existing(out,source_sha,style,graph_style='clean'):
    mp=out/'manifest.json'
    if not mp.is_file() or (out/'.incomplete').exists():return False
    m=json.loads(mp.read_text(encoding='utf8'));a=m['artifacts'];return m.get('source_sha256')==source_sha and m.get('practical_style')==style and m.get('graph_style')==graph_style and m.get('practical_version')==VERSION and (out/a['composition']).is_file() and sha(out/a['composition'])==m.get('composition_sha256') and all((out/v['path']).is_file() and sha(out/v['path'])==v['sha256'] for v in a['assets'].values())



def _other_complete_recipe(out,source_sha,style,graph_style):
    """Recognize a same-source legacy output; never move it or write into it."""
    if (out/'.incomplete').exists() or not (out/'PSD2Fusion.comp').is_file():
        return False
    try:
        m=json.loads((out/'manifest.json').read_text(encoding='utf8'))
    except (OSError,ValueError):
        return False
    if not isinstance(m,dict) or m.get('source_sha256')!=source_sha:
        return False
    old_version=m.get('practical_version')
    return isinstance(old_version,str) and bool(old_version) and (
        old_version!=VERSION or m.get('practical_style')!=style or m.get('graph_style')!=graph_style
    )

def convert(src,outroot,style='mask',mask_settings=None,compare_legacy=False,graph_style='clean'):
    if graph_style not in ('clean','strict','grouped','sectioned'):raise ValueError('graph_style must be clean, grouped, sectioned or strict')
    src=Path(src).resolve(strict=True);outroot=Path(outroot).resolve();source_sha=sha(src);out=outroot/(src.stem+'-'+source_sha[:10]);
    if out.exists():
        if verified_existing(out,source_sha,style,graph_style):return {'status':'reused','output':str(out),'source_sha256':source_sha}
        if not _other_complete_recipe(out,source_sha,style,graph_style):
            raise FileExistsError('Existing output is incomplete or different; choose a new output folder: '+str(out))
        # A saved Resolve composition may still reference this directory's
        # assets by absolute path. Never rename or overwrite an older recipe.
        out=out.with_name(f'{out.name}-{VERSION}-{graph_style}-{style}')
        if out.exists():
            if verified_existing(out,source_sha,style,graph_style):return {'status':'reused','output':str(out),'source_sha256':source_sha}
            raise FileExistsError('Existing versioned output is incomplete or different; choose a new output folder: '+str(out))
    if graph_style in ('clean','grouped','sectioned') and compare_legacy:raise ValueError('compare_legacy requires graph_style=strict so the reference uses full-canvas assets')
    doc=parse_psd(str(src));psd=PSDImage.open(src);raw,mask_info=preflight(doc,psd);out.mkdir(parents=True,exist_ok=False);(out/'.incomplete').write_text('Incomplete until manifest and asset hashes verify',encoding='utf8');t=time.monotonic();assets,mask_paths=materialize(doc,raw,mask_info,out,'clean' if graph_style in ('grouped','sectioned') else graph_style)
    if graph_style in ('clean','grouped','sectioned'):
        from .clean_graph import CleanCompiler
        compiler=CleanCompiler(doc,out/'PSD2Fusion.comp',mask_paths,mask_settings,group_folders=graph_style in ('grouped','sectioned'),section_rail=graph_style=='sectioned')
    else:compiler=PracticalCompiler(doc,out/'PSD2Fusion.comp',style,mask_paths,mask_settings)
    graph=compiler.compile();graph['clipping_recipe']='native MultiMerge and Merge In' if graph_style in ('clean','grouped','sectioned') else 'shared base alpha native clip stack '+style
    # A private secondary reference graph uses exact same layer assets; no
    # duplicate extraction or flatten. It is never the user's primary file.
    if compare_legacy:
        oracle=PracticalCompiler(doc,out/'LegacyReference.comp','legacy',mask_paths);graph['legacy_reference']=oracle.compile()
    m=doc.to_dict();m.update({'practical_version':VERSION,'practical_style':style,'graph_style':graph_style,'native_mode_candidates':sorted(SUPPORTED),'graph':graph,'clip_recipes':compiler.clip_recipes,'native_mode_ids':{m:EXTRA_MODES.get(m,f.FUSION_BLEND_IDS.get(m)) for m in sorted(SUPPORTED)},'hidden_detached':compiler.hidden_detached,'pixel_masks':mask_info,'artifacts':{'composition':'PSD2Fusion.comp','assets':assets},'composition_sha256':sha(out/'PSD2Fusion.comp'),'conversion_sec':time.monotonic()-t,'warnings':['Layer assets are raster pixels, not Photoshop vector/text edit state.','Subtract and Divide are labelled approximations.','Native render quality must be independently checked.']});write_json(out/'manifest.json',m);(out/'.incomplete').unlink();assert verified_existing(out,source_sha,style,graph_style);return {'status':'converted','output':str(out),'graph':graph,'seconds':m['conversion_sec'],'source_sha256':source_sha}


def main(argv=None):
    p=argparse.ArgumentParser(description='PSD→Fusion native editable conversion / batch');p.add_argument('source');p.add_argument('-o','--output',required=True);p.add_argument('--style',choices=['compact','legacy','mask'],default='mask');p.add_argument('--graph-style',choices=['clean','strict','grouped','sectioned'],default='sectioned');p.add_argument('--mask-settings');p.add_argument('--compare-legacy',action='store_true');a=p.parse_args(argv);source=Path(a.source).resolve(strict=True);out=Path(a.output).resolve();paths=[source] if source.is_file() else sorted(p for p in source.rglob('*') if p.is_file() and p.suffix.lower()=='.psd' and p.resolve().is_relative_to(source));settings=json.loads(Path(a.mask_settings).read_text(encoding='utf8')) if a.mask_settings else None;fail=0
    for src in paths:
        try:print(json.dumps(convert(src,out,a.style,settings,a.compare_legacy,a.graph_style),ensure_ascii=False),flush=True)
        except Exception as exc:fail+=1;print(json.dumps({'status':'error','source':src.name,'error':str(exc)},ensure_ascii=False),flush=True)
    return 2 if fail or not paths else 0
if __name__=='__main__':raise SystemExit(main())
