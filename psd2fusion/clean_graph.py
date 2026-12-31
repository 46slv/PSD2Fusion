"""Compact native MultiMerge lowering for practical editable compositions."""
from pathlib import Path
import os,re,unicodedata
from . import fusion_comp as f
from .practical import PracticalCompiler
from .semantic import walk_layers

class CleanCompiler(PracticalCompiler):
    def __init__(self,doc,output,mask_paths,mask_settings=None,group_folders=False,section_rail=False):
        super().__init__(doc,output,'mask',mask_paths,mask_settings)
        self.indices={l.id:i+1 for i,l in enumerate(walk_layers(doc.children))}
        self.source_centers={}
        self.group_folders=group_folders
        self.section_rail=section_rail
    def background(self,name,width,height,comment,x,y):
        return f._background(name,width,height,comment,x,y,depth=1)
    def center(self,bbox):
        x0,y0,x1,y1=bbox
        return ((x0+x1)/(2*self.doc.width),1-(y0+y1)/(2*self.doc.height))
    def position(self,row=0,depth=0):
        x,y=super().position(row,depth)
        return x,-abs(y)
    def name(self,role,layer_id):
        l=self.lookup.get(layer_id);idx=self.indices.get(layer_id,0)
        label=re.sub('[^A-Za-z0-9]+','_',unicodedata.normalize('NFKD',l.name if l else '').encode('ascii','ignore').decode()).strip('_')[:14]
        prefix='L' if role.startswith('Loader') else 'MM' if role.startswith('Stack') else re.sub('[^A-Za-z0-9]','',role)[:12] or 'Node'
        base=f'{prefix}{idx:02d}'+('_'+label if label else '');n=base;i=2
        while n in self.used_names:n=f'{base}_{i}';i+=1
        self.used_names.add(n);self.node_count+=1;return n
    def leaf(self,layer,depth,scope):
        n=self.name('Loader',layer.id);x,y=self.position(1,depth)
        path=os.path.abspath(os.path.join(os.path.dirname(self.output_path),layer.asset_path or 'missing.png'))
        text=f._loader(n,path,'PSD layer: '+layer.name+'; PSD path: '+self._path(layer),x,y).replace('PNGFormat.PostMultiply"] = Input { Value = 0','PNGFormat.PostMultiply"] = Input { Value = 1')
        self._emit(text);r=f._ItemResult(f._Source(n),f._Source(n))
        if layer.asset_bbox and tuple(layer.asset_bbox)!=(0,0,self.doc.width,self.doc.height):
            self.source_centers[n]=self.center(layer.asset_bbox)
        return self._clean_mask(r,layer,depth)
    def _on_canvas(self,source,layer,depth):
        center=self.source_centers.get(source.name)
        if center is None:return source
        name=self.name('ClipCanvas',layer.id);xy=self.position(1,depth)
        self._emit(f._merge(name,f._Source(self._root_background_name),source,'Normal',1,'PSD clipping canvas: '+self._path(layer),*xy,center=center));self.merge_count+=1
        return f._Source(name)
    def _bitmap(self,source,layer,depth,role):
        n=self.name(role,layer.id);xy=self.position(2,depth);ms=self.mask_settings
        inputs=[f._input_connection(ms['image_input'],source),f._input_value(ms['channel_input'],'FuID { '+f._quote(str(ms['alpha_value']))+' }')]
        self._emit(f._simple_tool(n,ms['reg'],inputs,'PSD alpha: '+self._path(layer),*xy))
        return f._Source(n,ms.get('output','Mask'))
    def _clean_mask(self,result,layer,depth):
        if layer.id not in self.mask_paths:return result
        name=self.name('MaskLoader',layer.id);xy=self.position(2,depth)
        path=os.path.abspath(os.path.join(os.path.dirname(self.output_path),self.mask_paths[layer.id]))
        self._emit(f._loader(name,path,'PSD mask: '+self._path(layer),*xy).replace('PNGFormat.PostMultiply"] = Input { Value = 0','PNGFormat.PostMultiply"] = Input { Value = 1'))
        mask=self._bitmap(f._Source(name),layer,depth,'Mask')
        name=self.name('ApplyMask',layer.id);xy=self.position(2,depth)
        self._emit(f._merge(name,f._Source(self._root_background_name),result.output,'Normal',1,'PSD mask: '+self._path(layer),*xy,effect_mask=mask,center=self.source_centers.get(result.output.name)));self.merge_count+=1
        return f._ItemResult(f._Source(name),f._Source(name))
    def _visible_here(self,layer):
        """Honor effective visibility at its owning boundary.

        A hidden ancestor already has an outer switch. Preserve the local
        enabled state of its descendants so re-enabling that folder restores
        its original children, rather than a completely empty group.
        """
        if not layer.visible:return False
        if layer.effective_visible:return True
        parent=self.lookup.get(layer.parent_id)
        return parent is not None and not parent.effective_visible
    def _stack(self,background,entries,layer,depth):
        if not entries:return background
        name=self.name('Stack',layer.id if layer else self.doc.source_sha256);x,y=self.position(0,depth)
        # Fusion evaluates the first LayerOrder entry first (bottommost).
        inputs=[f._input_value('LayerOrder','ScriptVal { { [0] = 1'+''.join(', '+str(i) for i in range(2,len(entries)+1))+' } }'),f._input_connection('Background',background)]
        for i,(l,s,blend) in enumerate(entries,1):
            mode=self._mode_id(l.blend if l.blend!='Pass Through' else 'Normal');inputs.extend([f._input_connection('["Layer%d.Foreground"]'%i,s),f._input_value('["Layer%d.ApplyMode"]'%i,'FuID { '+f._quote(mode)+' }'),f._input_value('["Layer%d.Operator"]'%i,'FuID { "Over" }'),f._input_value('["Layer%d.Blend"]'%i,'%.6f'%blend),f._input_value('LayerName%d'%i,f._quote(l.name)),f._input_value('LayerEnabled%d'%i,'1' if self._visible_here(l) else '0')])
            center=self.source_centers.get(s.name)
            if center is not None:inputs.append(f._input_value('["Layer%d.Center"]'%i,'{ %.12f, %.12f }'%center))
        notes=['PSD layers: '+'; '.join(self._path(l) for l,s,b in entries)]
        notes.extend('APPROXIMATION: PSD '+l.blend+' uses Fusion '+self._mode_id(l.blend)+' at '+self._path(l) for l,s,b in entries if l.blend in ('Subtract','Divide'))
        self._emit(f._simple_tool(name,'MultiMerge',inputs,'; '.join(notes),x,y));return f._Source(name)
    def _isolated_folder(self,layer,depth,scope,canvas_role="Canvas"):
        if not self.group_folders:
            bn=self.name(canvas_role,layer.id);x,y=self.position(0,depth+1)
            self._emit(self.background(bn,self.doc.width,self.doc.height,"PSD folder canvas: "+self._path(layer),x,y))
            source=self.sequence(layer.children,f._Source(bn),depth+1,scope).output
            return self._clean_mask(f._ItemResult(source,source),layer,depth).output
        # A normal folder has no external image input. All internal canvas
        # references use its own identical transparent int8 Background.
        previous_tools=self._current_tools
        previous_root=self._root_background_name
        inner=[]
        self._current_tools=inner
        try:
            bn=self.name(canvas_role,layer.id);x,y=self.position(0,0)
            self._emit(self.background(bn,self.doc.width,self.doc.height,"PSD folder canvas: "+self._path(layer),x,y))
            self._root_background_name=bn
            source=self.sequence(layer.children,f._Source(bn),1,scope).output
            source=self._clean_mask(f._ItemResult(source,source),layer,0).output
        finally:
            self._current_tools=previous_tools;self._root_background_name=previous_root
        name=self.name("FolderGroup",layer.id);x,y=self.position(1,depth)
        self._emit(f._group_operator(name,inner,source,"PSD folder: "+self._path(layer),x,y))
        self.group_count+=1
        # Fusion serializes the proxy declaration for editing, but the runtime
        # parent connection consumes the internal terminal (legacy host-proven contract).
        return source
    def _pass_folder_body(self,l,backdrop,depth,scope):
        nested=self.sequence(l.children,backdrop,depth+1,scope+'P').output
        factor='n1';folder_mask=None;inputs=[f._input_connection('Image1',backdrop),f._input_connection('Image2',nested),f._input_value('NumberIn1',str(l.opacity*(l.fill_opacity if l.fill_opacity is not None else 1)))]
        if l.id in self.mask_paths:
            name=self.name('FolderMask',l.id);xy=self.position(2,depth);path=os.path.abspath(os.path.join(os.path.dirname(self.output_path),self.mask_paths[l.id]));self._emit(f._loader(name,path,'PSD folder mask: '+self._path(l),*xy));folder_mask=self._bitmap(f._Source(name),l,depth,'FolderBitmap')
        inputs.append(f._input_value('Intermediate1',f._quote('if(a1>=0.999999,1,('+factor+')*(a2-a1)/max(1-a1,0.000001))')))
        for channel in ('r','g','b'):
            inputs.append(f._input_value({'r':'RedExpression','g':'GreenExpression','b':'BlueExpression'}[channel],f._quote(channel+'1*i1+('+factor+')*('+channel+'2-'+channel+'1)')))
        inputs.append(f._input_value('AlphaExpression',f._quote('i1')))
        name=self.name('PassFolder',l.id);xy=self.position(1,depth);self._emit(f._simple_tool(name,'Custom',inputs,'PSD pass-through folder: '+self._path(l),*xy))
        merged=self.name('FolderMerge',l.id);xy=self.position(0,depth);self._emit(f._merge(merged,backdrop,f._Source(name),'Normal',1,'PSD folder switch: '+self._path(l),*xy,effect_mask=folder_mask));self.merge_count+=1
        if not self._visible_here(l):self._bypass(merged)
        return f._Source(merged)
    def _pass_folder(self,l,backdrop,depth,scope):
        if not self.group_folders:
            return self._pass_folder_body(l,backdrop,depth,scope)
        previous_tools=self._current_tools
        previous_root=self._root_background_name
        inner=[]
        self._current_tools=inner
        try:
            canvas=self.name('Canvas',l.id);xy=self.position(0,0)
            self._emit(self.background(canvas,self.doc.width,self.doc.height,'PSD folder mask canvas: '+self._path(l),*xy))
            self._root_background_name=canvas
            router=self.name('Backdrop',l.id);xy=self.position(0,0)
            route=f._simple_tool(router,'PipeRouter',[f._input_connection('Input',backdrop)],'',*xy)
            self._emit(route.replace('ViewInfo = OperatorInfo','ViewInfo = PipeRouterInfo'))
            source=self._pass_folder_body(l,f._Source(router),0,scope)
        finally:
            self._current_tools=previous_tools
            self._root_background_name=previous_root
        name=self.name('FolderGroup',l.id);xy=self.position(0,depth)
        # The internal FolderMerge is the sole visibility switch. GroupOperator
        # declares editable proxies; actual render wires use internal terminals
        # and the incoming backdrop directly, as in the legacy host contract.
        self._emit(f._group_operator(name,inner,source,'PSD pass-through folder: '+self._path(l),*xy,input_target=f._Source(router,'Input')))
        self.group_count+=1
        return source
    def _section_merge(self,backdrop,source,layer,blend,depth,role='Section',visible=True,mode=None):
        mode=mode or self._mode_id(layer.blend if layer.blend!='Pass Through' else 'Normal')
        name=self.name(role,layer.id);xy=self.position(0,depth)
        self._emit(f._merge(name,backdrop,source,mode,blend,'PSD section: '+self._path(layer),*xy,operator='Over',center=self.source_centers.get(source.name)))
        self.merge_count+=1
        if not visible:self._bypass(name)
        return f._Source(name)
    def _leaf_section(self,backdrop,entries,depth):
        if not entries:return backdrop
        layer,source,blend=entries[0]
        if len(entries)==1:
            return self._section_merge(backdrop,source,layer,blend,depth,'SectionLayer',self._visible_here(layer))
        # Normal siblings can be isolated as one editable leaf cluster. For
        # backdrop-dependent blend modes the MultiMerge remains directly on the
        # accumulated rail; never change blend semantics just to add a wrapper.
        if all(l.blend=='Normal' for l,s,b in entries):
            cluster=self._stack(f._Source(self._root_background_name),entries,layer,depth+1)
            return self._section_merge(backdrop,cluster,layer,1,depth,'SectionLayers',True,'Normal')
        return self._stack(backdrop,entries,layer,depth)
    def sequence(self,items,backdrop,depth,scope):
        current=backdrop;entries=[];i=0
        def flush():
            nonlocal current,entries
            current=(self._leaf_section(current,entries,depth) if self.section_rail else self._stack(current,entries,items[0] if items else None,depth));entries=[]
        while i<len(items):
            l=items[i]
            top_group=depth==0 and l.is_group and bool(l.children)
            if top_group:flush();group_start=len(self._current_tools)
            if self.section_rail and (l.is_group or l.clipping_members):flush()
            if l.is_group:
                if not l.children:i+=1;continue
                if l.pass_through:
                    flush()
                    current=self._pass_folder(l,current,depth,scope);i+=1
                    if top_group and not self.group_folders:self._top_underlay(l,group_start)
                    continue
                source=self._isolated_folder(l,depth,scope+'I')
            else:source=self.leaf(l,depth,scope).output
            if l.clipping_members:
                source=self._on_canvas(source,l,depth)
                if l.fill_opacity is not None:
                    name=self.name('ClipBaseFill',l.id);xy=self.position(1,depth)
                    self._emit(f._merge(name,f._Source(self._root_background_name),source,'Normal',l.fill_opacity,'PSD clipping base fill: '+self._path(l),*xy));self.merge_count+=1;source=f._Source(name)
                chain=self.clipping_chains.get(l.id)
                ids=list(chain.member_ids) if chain else list(l.clipping_members)
                members,j=self._collect_clipping_members(items,i,ids,strict=bool(chain and chain.blend_clipped_as_group))
                original=source
                # Evaluate clipped colours against straight, opaque base RGB;
                # restore the original base alpha once after the whole stack.
                # Clipping each member separately against fractional base
                # alpha would apply that alpha twice and leak base colour.
                name=self.name('ClipStraight',l.id);xy=self.position(1,depth)
                inputs=[f._input_connection('Image1',original)]
                for channel in ('r','g','b'):
                    inputs.append(f._input_value({'r':'RedExpression','g':'GreenExpression','b':'BlueExpression'}[channel],f._quote(channel+'1/max(a1,0.000001)')))
                inputs.append(f._input_value('AlphaExpression',f._quote('1')))
                self._emit(f._simple_tool(name,'Custom',inputs,'PSD clipping straight base: '+self._path(l),*xy));source=f._Source(name)
                for member in members:
                    if member.is_group:
                        if not member.children:continue
                        fg=self._isolated_folder(member,depth,scope+'C','ClipCanvas')
                    else:fg=self.leaf(member,depth,scope).output
                    combined=self.name('ClipMerge',member.id);x,y=self.position(1,depth)
                    mode=self._mode_id(member.blend)
                    note='PSD clipped layer: '+self._path(member)
                    if member.blend in ('Subtract','Divide'):note+='; APPROXIMATION: PSD '+member.blend+' uses Fusion '+mode
                    self._emit(f._merge(combined,source,fg,mode,member.opacity*(member.fill_opacity if member.fill_opacity is not None else 1),note,x,y,process_alpha=False,center=self.source_centers.get(fg.name)))
                    if not self._visible_here(member):self._bypass(combined)
                    self.merge_count+=1;self.clip_count+=1;source=f._Source(combined)
                name=self.name('ClipMatte',l.id);xy=self.position(1,depth)
                self._emit(f._merge(name,original,source,'Normal',1,'PSD clipping base matte: '+self._path(l),*xy,operator='In'));self.merge_count+=1;source=f._Source(name)
                # The enclosing MultiMerge LayerEnabled is the only visibility
                # switch for the clipping base/stack. Keep the matte active so
                # turning the layer back on restores the whole clipping chain.
                self.clip_recipes.append({'base':l.id,'members':len(members),'recipe':'straight local stack with original base matte applied once'})
                if self.section_rail:current=self._section_merge(current,source,l,l.opacity,depth,"SectionClip",self._visible_here(l))
                else:entries.append((l,source,l.opacity))
                i=j
                if top_group:
                    flush()
                    if not self.group_folders:self._top_underlay(l,group_start)
                continue
            if l.clipping_base_id:raise ValueError('Unexpected unconsumed clipping member')
            blend=l.opacity*(l.fill_opacity if l.fill_opacity is not None else 1)
            if self.section_rail and l.is_group:current=self._section_merge(current,source,l,blend,depth,"SectionFolder",self._visible_here(l))
            else:entries.append((l,source,blend))
            i+=1
            if top_group:
                flush()
                if not self.group_folders:self._top_underlay(l,group_start)
        flush();return f._SequenceResult(current,self._current_tools,None)
    def _top_underlay(self,layer,first):
        boxes=[]
        for node in self._current_tools[first:]:
            pos=re.search(r'Pos\s*=\s*\{\s*([-+.0-9]+)\s*,\s*([-+.0-9]+)',node)
            if pos:boxes.append(tuple(map(float,pos.groups())))
        if not boxes:return
        left=min(p[0] for p in boxes)-60;right=max(p[0] for p in boxes)+60
        top=min(p[1] for p in boxes)-60;bottom=max(p[1] for p in boxes)+60
        center=((left+right)/2,top)
        if center in boxes:right+=0.002
        name=self.name('Folder',layer.id)
        self._emit('%s = Underlay {\n\tColors = { TileColor = { R = 0.22, G = 0.35, B = 0.45 }, },\n\tInputs = { Comments = Input { Value = %s, }, },\n\tViewInfo = UnderlayInfo { Pos = { %.3f, %.3f }, Size = { %.3f, %.3f } },\n},' % (name,f._quote('PSD folder: '+self._path(layer)),(left+right)/2,top,right-left,bottom-top))
        self.group_count+=1
        key=id(self._current_tools);self.layout_scopes[key]+=150


