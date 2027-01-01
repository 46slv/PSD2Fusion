
"""PSD2Fusion layout-only adapter for its generated .comp grammar.

Uses the user's ResolveNodeKit group-local semantic planner for the canvas
backbone, then packs collapsed PSD layer/matte branches into compact lanes.
Folder Underlays may be resized or removed; Fusion processing data is retained.
"""
from __future__ import annotations
import argparse, collections, dataclasses, hashlib, json, re
from pathlib import Path
try:
    from .nodekit_semantic import SemanticEdge, SemanticPolicy, build_snapshot, plan_scope
except ImportError:
    from nodekit_semantic import SemanticEdge, SemanticPolicy, build_snapshot, plan_scope

from .expanded_layout import Extent, pack, enclosing_view, overlaps, fits_view

VERSION='psd-layout-native-9'
UPSTREAM_COMMIT='fa941c6ea81685af0bd4e5f3472aedc9fb19acb7'
UPSTREAM_BLOB='59445aef319f4bdc1e38aca70af11aa405f55922'
NUMBER=r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
SOURCE=re.compile(r'SourceOp\s*=\s*"([A-Za-z_]\w*)"')
TOKENS=re.compile(r'"(?:\\.|[^"\\])*"|[{}]')

@dataclasses.dataclass
class Node:
    name:str; reg:str; parent:str|None; old:tuple[float,float]
    span:tuple[int,int]; outputs:list[str]; inputs:list[tuple[str,str]]
    audit:dict|None=None

def _brace_pairs(s):
    pairs={}; stack=[]
    for m in TOKENS.finditer(s):
        x=m.group()
        if x=='{':stack.append(m.start())
        elif x=='}':
            if not stack:raise ValueError('Unbalanced composition braces')
            pairs[stack.pop()]=m.start()
    if stack:raise ValueError('Unbalanced composition braces')
    return pairs

def parse(s,*,audit=False):
    """Parse only the generated format; edit offsets are exclusively ViewInfo.Pos."""
    pairs=_brace_pairs(s);nodes={};scopes=collections.defaultdict(list)
    def section(start,end,indent,key):
        pat=re.compile(r'^'+re.escape(indent+key)+r'\s*=\s*(?:ordered\(\)\s*)?\{',re.M)
        hits=list(pat.finditer(s,start,end))
        if len(hits)>1:raise ValueError('Ambiguous section '+key)
        if not hits:return None
        a=hits[0].end()-1;b=pairs[a]
        if b>end:raise ValueError('Malformed section '+key)
        return a,b
    def tool_table(tab,parent,indent):
        a,b=tab;toolindent=indent+'\t'
        pat=re.compile(r'^'+re.escape(toolindent)+r'([A-Za-z_]\w*)\s*=\s*([A-Za-z_][\w.]*)\s*\{',re.M)
        for m in pat.finditer(s,a+1,b):
            n,reg=m.group(1),m.group(2);start=m.end()-1;end=pairs[start];inner=toolindent+'\t'
            # Folder annotations are not processing nodes or canvas edges.
            if reg=='Underlay':continue
            if n in nodes:raise ValueError('Duplicate tool '+n)
            pm=re.compile(r'^'+re.escape(inner)+r'ViewInfo\s*=\s*(?:OperatorInfo|GroupInfo|StickyNoteInfo|PipeRouterInfo)\s*\{\s*Pos\s*=\s*\{\s*('+NUMBER+r')\s*,\s*('+NUMBER+r')\s*\}',re.M)
            ps=list(pm.finditer(s,start,end))
            if len(ps)!=1:raise ValueError('Expected one view position '+n)
            pos=ps[0];links=[];outs=[]
            metadata={"input_links": [], "proxy_inputs": [], "values": {}, "layer_pins": [], "folder_label": None} if audit else None
            ins=section(start,end,inner,'Inputs')
            if ins:
                ip=re.compile(r'^'+re.escape(inner+'\t')+r'(?:([A-Za-z_]\w*)|\["([^"]+)"\])\s*=\s*(Input|InstanceInput)\s*\{',re.M)
                for im in ip.finditer(s,ins[0]+1,ins[1]):
                    ia=im.end()-1;ib=pairs[ia]
                    pin=im.group(1) or im.group(2)
                    incoming=[(so,pin) for so in SOURCE.findall(s,ia,ib)]
                    links.extend(incoming)
                    if metadata is not None:
                        metadata["input_links" if im.group(3)=="Input" else "proxy_inputs"].extend(incoming)
                        if reg=="MultiMerge":
                            if re.fullmatch(r"Layer\d+\.Foreground",pin):
                                metadata["layer_pins"].append(pin)
                            if re.fullmatch(r"Layer(?:Order|(?:Name|Enabled)\d+)",pin):
                                metadata["values"][pin]=s[ia+1:ib] if pin not in metadata["values"] else ""
            os=section(start,end,inner,'Outputs')
            if os:outs=SOURCE.findall(s,os[0],os[1])
            if metadata is not None and reg=="GroupOperator":
                uc=section(start,end,inner,"UserControls")
                if uc:
                    info=section(*uc,inner+"\t","PSD2FusionInfo")
                    if info:
                        label=re.search(r'LINKS_Name\s*=\s*("(?:\\.|[^"\\])*")',s[info[0]:info[1]])
                        if label:
                            try:metadata["folder_label"]=json.loads(label.group(1))
                            except ValueError:pass
            node=Node(n,reg,parent,(float(pos.group(1)),float(pos.group(2))),(pos.start(1),pos.end(2)),outs,links,metadata)
            nodes[n]=node;scopes[parent].append(n)
            sub=section(start,end,inner,'Tools')
            if sub:tool_table(sub,n,inner)
    main=section(0,len(s),'\t','Tools')
    if not main:raise ValueError('Not a generated Composition Tools table')
    tool_table(main,None,'\t')
    if not nodes:raise ValueError('No tools')
    # Refuse a format with additional node positions outside recognized tool sections.
    allpos=list(re.finditer(r'ViewInfo\s*=\s*(?:OperatorInfo|GroupInfo|StickyNoteInfo|PipeRouterInfo)\s*\{\s*Pos\s*=\s*\{\s*('+NUMBER+r')\s*,\s*('+NUMBER+r')\s*\}',s))
    if len(allpos)!=len(nodes):raise ValueError(f'Unparsed ViewInfo positions: {len(allpos)} != {len(nodes)}')
    return nodes,dict(scopes)

def _edge_kind(pin):
    p=pin.lower()
    if p=='background':return 'background'
    if p=='foreground' or re.fullmatch(r'layer\d+\.foreground',p):return 'foreground'
    if 'mask' in p or 'matte' in p:return 'mask'
    return 'other'

def _scope_graph(nodes,names):
    own=set(names);edges=[];inc={n:[] for n in names};out={n:[] for n in names}
    def project(n):
        # A generated .comp can link directly to a descendant inside a
        # GroupOperator. The visible parent scope must treat that dependency as
        # the group box, never misclassify a live group as disconnected.
        while n in nodes and n not in own:
            n=nodes[n].parent
        return n if n in own else None
    pairs={}
    for t,node in nodes.items():
        dst=project(t)
        if not dst:continue
        for source,pin in node.inputs:
            src=project(source)
            if src and src!=dst:
                k=_edge_kind(pin);pair=(src,dst)
                # Prefer the direct recipient's explicit Background/FG/mask;
                # otherwise retain the bridge kind only for layout planning.
                priority=2 if t==dst else 1
                existing=pairs.get(pair)
                if not existing or priority>existing[1]:pairs[pair]=(k,priority)
    for (src,dst),(kind,_) in pairs.items():
        edges.append(SemanticEdge(src,dst,kind));inc[dst].append(src);out[src].append(dst)
    return edges,inc,out

def _ancestors(sinks,inc):
    x=set();q=list(sinks)
    while q:
        n=q.pop()
        if n in x:continue
        x.add(n);q.extend(inc[n])
    return x

def _component_layout(parts, inc, out, original_order):
    rem=set(parts);comp=[]
    while rem:
        seed=min(rem,key=original_order.get);q=[seed];found=set()
        while q:
            n=q.pop()
            if n in found:continue
            found.add(n);q.extend(x for x in inc[n]+out[n] if x in rem)
        rem-=found;comp.append(found)
    return comp

def _layout_scope(nodes,scope,names):
    edges,inc,out=_scope_graph(nodes,names);order={n:i for i,n in enumerate(names)}
    sinks=[n for n in names if nodes[n].reg.lower() in ('mediaout','saver')]
    if scope is not None:
        explicit=[n for n in nodes[scope].outputs if n in names]
        if explicit:sinks=explicit
    if not sinks:
        outputs=[n for n in names if not out[n]]
        sinks=[max(outputs,key=lambda n:(len(_ancestors([n],inc)),order[n]))] if outputs else []
    if not sinks:raise ValueError('No reachable output in '+str(scope))
    live=_ancestors(sinks,inc)
    # A scope-local pure NodeKit semantic planner is reused exactly to identify
    # horizontal canvas path. Detached hidden PSD branches cannot become backbone.
    snapshot=build_snapshot([n for n in names if n in live],
      [e for e in edges if e.source in live and e.target in live],
      reg_ids={n:nodes[n].reg for n in live},
      group_names=[n for n in live if nodes[n].reg=='GroupOperator'])
    # NodeKit's auxiliary planner can encounter a shared producer before its
    # parent placement when a scoped PSD rail splits at a clipping section.
    # The native directed dependency traversal below is sufficient in that case.
    try:
        plan=plan_scope(None,snapshot,SemanticPolicy(),{})
        spine=plan.backbone
        columns={n:v.column for n,v in plan.placements.items()}
    except KeyError:
        spine=[max(sinks,key=lambda n:(len(_ancestors([n],inc)),order[n]))]
        columns=order
    if not spine or spine[-1] not in sinks:raise ValueError('NodeKit backbone not rooted in selected output')
    # PSD Merge Background is the accumulated cel/composite. A long Loader
    # chain must never take over that horizontal rail. Use the NodeKit-selected
    # path where it agrees, and constrain receiver choice at native Merge.
    # ApplyPixelMask is the documented exception: Merge(In) foreground is the
    # censored artwork; background is its mask.
    preferred={b:a for a,b in zip(spine,spine[1:])}
    here=spine[-1];rev=[here]
    while inc[here]:
        n=nodes[here];ps=[(e.source,e.kind) for e in edges if e.target==here]
        pin='foreground' if n.name.startswith(('ApplyPixelMask','ClipMatte')) else 'background' if n.reg in ('Merge','MultiMerge','ChannelBoolean') else 'other'
        direct=[a for a,p in ps if p.lower()==pin]
        nxt=direct[0] if direct else preferred.get(here)
        if nxt not in inc[here]:
            nxt=max(inc[here],key=lambda a:(len(_ancestors([a],inc)),-order[a]))
        if nxt in rev:raise ValueError('Cycle on canvas rail')
        rev.append(nxt);here=nxt
    spine=list(reversed(rev))
    spine_set=set(spine);owner={};edgekind={(e.source,e.target):e.kind for e in edges}
    def claim(n,center):
        if n in spine_set or n in owner:return
        owner[n]=center
        for p in inc[n]:claim(p,center)
    for n in spine:
        for p in inc[n]:claim(p,n)
    if set(owner)|spine_set!=live:raise ValueError('Unexpected reachable component not assigned')
    positions={};cursor=0.0;cross=0
    for center in spine:
        home={n for n in owner if owner[n]==center};rank={};lanes={}
        def height(n,active=None):
            if n in rank:return rank[n]
            active=set() if active is None else active
            if n in active:raise ValueError('Cycle')
            children=[x for x in out[n] if x in home]
            rank[n]=max([1 if center in out[n] else 0]+[1+height(v,active|{n}) for v in children])
            if rank[n]<1:rank[n]=1
            return rank[n]
        for n in home:height(n)
        for h in sorted(set(rank.values())):
            staged=[n for n in home if rank[n]==h]
            used=set()
            def wanted(n):
                direct=edgekind.get((n,center),'')
                if h==1:
                    return 0 if direct=='foreground' else 1 if direct=='mask' else 0
                follows=[lanes[ch] for ch in out[n] if ch in lanes]
                return int(round(sum(follows)/len(follows))) if follows else 0
            staged.sort(key=lambda n:(0 if edgekind.get((n,center))=='foreground' else 1 if edgekind.get((n,center))=='mask' else 2, wanted(n),columns.get(n,order[n]),order[n]))
            for n in staged:
                desired=wanted(n);candidates=[desired]
                for i in range(1,len(staged)+2):candidates.extend((desired+i,desired-i))
                lane=next(x for x in candidates if x not in used)
                used.add(lane);lanes[n]=lane
        lo=min([0]+list(lanes.values()));hi=max([0]+list(lanes.values()))
        # Each lane is one visible node-width plus separation. Rail anchors
        # remain at y=0; rank counts producer distance so inputs run downward.
        x=cursor-lo*1.65
        positions[center]=(x,0.0)
        for n in home:positions[n]=(x+lanes[n]*1.65,-rank[n]*2.15)
        cursor=x+hi*1.65+2.15
    for e in edges:
        if e.source in owner and e.target in owner and owner[e.source]!=owner[e.target]:cross+=1
    # Detached hidden layers remain visible/editable as separate lower components.
    # Use the existing graph adjacency; topological order per disconnected cluster.
    dx=0.0;dy=3.0;row_height=0.0
    for comp in _component_layout(set(names)-live,inc,out,order):
        levels={};pending=set(comp)
        while pending:
            ready=sorted((n for n in pending if not any(p in pending for p in inc[n])),key=order.get)
            if not ready:raise ValueError('Detached cycle')
            for n in ready:levels[n]=max([levels[p]+1 for p in inc[n] if p in levels] or [0]);pending.remove(n)
        bylevel=collections.defaultdict(list)
        for n in sorted(comp,key=order.get):bylevel[levels[n]].append(n)
        width=(max(levels.values())+1)*1.85;height=max(map(len,bylevel.values()))*2.15
        if dx and dx+width>max(cursor,12.0):dx=0;dy+=max(3.,row_height+1);row_height=0.0
        for level,row in bylevel.items():
            for i,n in enumerate(row):positions[n]=(dx+level*1.85,dy+i*2.15)
        dx+=width+2.15;row_height=max(row_height,height)
    if set(positions)!=set(names) or len(set(positions.values()))!=len(names):raise ValueError('Missing/overlapping placements')
    # Real CDS calibration: serialized Fusion x spacing 110 per flow grid,
    # y 33 per flow grid; 55/16.17 are the measured half-node offsets.
    raw={n:(round(55+px*110,3),round(16.17+py*33,3)) for n,(px,py) in positions.items()}
    return raw,spine,edges,cross

def _read_underlays(src):
    pairs=_brace_pairs(src);items=[]
    pat=re.compile(r'^\t\t([A-Za-z_]\w*)\s*=\s*Underlay\s*\{',re.M)
    for match in pat.finditer(src):
        end=pairs[match.end()-1]+1
        if src[end:end+1]==',':end+=1
        if src[end:end+1]=='\n':end+=1
        block=src[match.start():end]
        comment=re.search(r'Comments\s*=\s*Input\s*\{\s*Value\s*=\s*("(?:\\.|[^"\\])*")',block)
        shape=re.search(r'(Pos\s*=\s*\{\s*)('+NUMBER+r')\s*,\s*('+NUMBER+r')(\s*\}\s*,\s*Size\s*=\s*\{\s*)('+NUMBER+r')\s*,\s*('+NUMBER+r')(\s*\})',block)
        if not comment or not shape:raise ValueError('Unrecognized folder Underlay '+match.group(1))
        note=json.loads(comment.group(1));prefix='PSD folder: '
        if not note.startswith(prefix):raise ValueError('Underlay lacks PSD folder path: '+match.group(1))
        path=note[len(prefix):].split(';',1)[0];x,y,w,h=map(float,(shape.group(2),shape.group(3),shape.group(5),shape.group(6)))
        items.append({'path':path,'span':(match.start(),end),'block':block,'shape':shape,'left':x-w/2,'right':x+w/2,'y':y,'h':h})
    if not items:raise ValueError('No recognized top-level Underlays')
    return items


def _arrange_underlays(src):
    """Reduce nested generated folder backdrops to separated top-level boxes.

    Processing nodes and their connections remain byte-for-byte unchanged.
    Folder ancestry is taken from the compiler's PSD path comments.
    """
    items=_read_underlays(src)
    paths=[v['path'] for v in items]
    for item in items:item['keep']=not any(item['path'].startswith(p+'/') for p in paths if p!=item['path'])
    top=sorted((v for v in items if v['keep']),key=lambda v:v['left'])
    for first,second in zip(top,top[1:]):
        overlap=first['right']-second['left']
        if overlap>=0:
            if overlap>120:raise ValueError('Folder Underlays overlap beyond available padding')
            border=(first['right']+second['left'])/2;first['right']=border-1;second['left']=border+1
    replacements=[]
    for item in items:
        if not item['keep']:new=''
        else:
            block=item['block'];shape=item['shape'];left=item['left'];right=item['right']
            if right<=left:raise ValueError('Invalid Underlay width')
            new=block[:shape.start()]+shape.group(1)+f'{(left+right)/2:.3f}, {item["y"]:.3f}'+shape.group(4)+f'{right-left:.3f}, {item["h"]:.3f}'+shape.group(7)+block[shape.end():]
        replacements.append((item['span'],new))
    out=src
    for (a,b),new in sorted(replacements,reverse=True):out=out[:a]+new+out[b:]
    def strip_underlays(text):
        pat=re.compile(r'^\t\t([A-Za-z_]\w*)\s*=\s*Underlay\s*\{',re.M)
        braces=_brace_pairs(text);spans=[]
        for match in pat.finditer(text):
            end=braces[match.end()-1]+1
            if text[end:end+1]==',':end+=1
            if text[end:end+1]=='\n':end+=1
            spans.append((match.start(),end))
        for a,b in reversed(spans):text=text[:a]+text[b:]
        return text
    unchanged=strip_underlays(src)
    if strip_underlays(out)!=unchanged:raise ValueError('Non-Underlay content was altered')
    count=len(re.findall(r'^\t\t[A-Za-z_]\w*\s*=\s*[A-Za-z_]\w*\s*\{',out,re.M))
    count+=4*len(re.findall(r'^\t\t[A-Za-z_]\w*\s*=\s*Custom\s*\{',out,re.M))
    return out,{'layout_version':VERSION,'nodekit_commit':UPSTREAM_COMMIT,'nodes':count,'changed_positions':0,'removed_nested_underlays':len(items)-len(top),'scopes':[],'non_position_sha256':hashlib.sha256(unchanged.encode('utf8')).hexdigest(),'position_only':out==src}

def _pack_folder_segments(nodes,names,coords,items):
    # UnderlayInfo.Pos is center X and top Y, not center Y (verified host
    # FlowView.GetPos versus the saved ViewInfo).
    # Clean compiler's top-level Underlays are generated from the original
    # node bounds. Preserve that membership, but use the semantic planner
    # positions within each independent horizontal region.
    membership={}
    for name in names:
        x,y=nodes[name].old
        hits=[i for i,v in enumerate(items) if v['left']<=x<=v['right'] and
              v['y']<=y<=v['y']+v['h']]
        if len(hits)>1:raise ValueError('Ambiguous clean folder member '+name)
        if hits:membership[name]=hits[0]
    groups=collections.defaultdict(list)
    for n,i in membership.items():groups[i].append(n)
    if len(groups)!=len(items):raise ValueError('Empty clean folder annotation')
    # Segment order follows the compiler's left-to-right group/canvas order.
    # Keep contiguous non-folder nodes together, avoiding one big detached
    # section that could cross the main rail.
    ordered=sorted(names,key=lambda n:(nodes[n].old[0],nodes[n].old[1],n))
    segments=[];seen=set();loose=[]
    for n in ordered:
        g=membership.get(n)
        if g is None:loose.append(n);continue
        if g in seen:continue
        if loose:segments.append((None,loose));loose=[]
        segments.append((g,groups[g]));seen.add(g)
    if loose:segments.append((None,loose))
    cursor=55.;packed={};boxes={}
    for g,segment in segments:
        left=min(coords[n][0] for n in segment);dx=cursor-left
        for n in segment:packed[n]=(round(coords[n][0]+dx,3),coords[n][1])
        xs=[packed[n][0] for n in segment];ys=[packed[n][1] for n in segment]
        if g is not None:
            boxes[g]=(min(xs)-70.,max(xs)+70.,min(ys)-40.,max(ys)+40.)
        cursor=max(xs)+220.
    if set(packed)!=set(names) or len(set(packed.values()))!=len(names):
        raise ValueError('Missing/overlapping clean placements')
    bounds=[v for _,v in sorted(boxes.items(),key=lambda x:x[1][0])]
    if any(a[1]>=b[0] for a,b in zip(bounds,bounds[1:])):
        raise ValueError('Clean folder boxes overlap')
    return packed,boxes


def _generated_group_view_span(src,node,pairs):
    """Only our generated folder GroupInfo is replaced (view data, not a tool)."""
    start=src.rfind('ViewInfo = GroupInfo',0,node.span[0])
    if start<0:raise ValueError('Missing group view '+node.name)
    brace=src.index('{',start,node.span[0])
    return start,pairs[brace]+1

def _normal_layout_bytes(src,clean_annotations=False):
    nn,_=parse(src)
    pairs=_brace_pairs(src)
    spans=[_generated_group_view_span(src,n,pairs) if n.reg=='GroupOperator' and n.name.startswith('FolderGroup') else n.span for n in nn.values()]
    if clean_annotations:
        spans += [(v['span'][0]+v['shape'].start(),v['span'][0]+v['shape'].end())
                  for v in _read_underlays(src)]
    for a,b in sorted(spans,reverse=True):src=src[:a]+'<POS>'+src[b:]
    return src


def arrange_text(src):
    has_underlays=bool(re.search(r'^\s*[A-Za-z_]\w*\s*=\s*Underlay\s*\{',src,re.M))
    clean_annotations=has_underlays and bool(re.search(r'^\s*[A-Za-z_]\w*\s*=\s*MultiMerge\s*\{',src,re.M))
    # The old Underlay-only branch skipped all tool placement in clean mode.
    # Strict graphs retain their previous behavior; clean graphs reuse the
    # NodeKit rail planner and resize their existing annotations with it.
    if has_underlays and not clean_annotations:return _arrange_underlays(src)
    items=_read_underlays(src) if clean_annotations else []
    nodes,scopes=parse(src);raw={};metrics=[];annotations=[]
    sizes={};extents={n:Extent() for n in nodes}
    for scope,names in reversed(list(scopes.items())):
        coords,spine,edges,cross=_layout_scope(nodes,scope,names)
        if clean_annotations and scope is None:
            coords,boxes=_pack_folder_segments(nodes,names,coords,items)
            for i,item in enumerate(items):
                l,r,t,b=boxes[i];shape=item['shape'];offset=item['span'][0]
                new=shape.group(1)+f'{(l+r)/2:.3f}, {t:.3f}'+shape.group(4)+f'{r-l:.3f}, {b-t:.3f}'+shape.group(7)
                annotations.append(((offset+shape.start(),offset+shape.end()),new))
        if clean_annotations and scope is None:
            labels={}
            for n,(x,y) in coords.items():
                hits=[i for i,(l,r,t,b) in boxes.items() if l<=x<=r and t<=y<=b]
                if len(hits)>1:raise ValueError("Ambiguous packed Underlay")
                labels[n]=hits[0] if hits else None
            coords=_reduce_crossings(coords,edges,spine,labels)
        own_extents={n:extents[n] for n in names}
        if any(nodes[n].reg=='GroupOperator' and n in sizes for n in names):
            coords=pack(coords,own_extents,coords[spine[0]][1])
        if scope is not None and nodes[scope].reg=='GroupOperator' and scope.startswith('FolderGroup'):
            coords,sizes[scope]=enclosing_view(coords,own_extents)
            extents[scope]=Extent.group(sizes[scope])
            assert fits_view(coords,own_extents,sizes[scope])
        raw.update(coords)
        if any(coords[a][0]>=coords[b][0] for a,b in zip(spine,spine[1:])):
            raise ValueError('Canvas rail is not left-to-right')
        def size(p):
            x=[p[n][0] for n in names];y=[p[n][1] for n in names];return [round(max(x)-min(x),3),round(max(y)-min(y),3)]
        def l1(p):return round(sum(abs(p[e.source][0]-p[e.target][0])/110+abs(p[e.source][1]-p[e.target][1])/33 for e in edges),4)
        before={n:nodes[n].old for n in names}
        metrics.append({'scope':scope,'nodes':len(names),'edges':len(edges),'backbone':len(spine),'main_rail_same_y':len({coords[n][1] for n in spine})==1,'main_rail':spine,'before_span':size(before),'after_span':size(coords),'wire_L1_before':l1(before),'wire_L1_after':l1(coords),'shared_cross_branch_edges':cross,'crossings_before':_cross_count(edges,before),'crossings_after':_cross_count(edges,coords),'overlapping_positions':len(names)-len(set(coords.values())), 'expanded_rectangle_overlaps':len(overlaps(coords,own_extents))})
    # Scope ordering is bottom-up for recursive extents; expose root first in receipts.
    metrics.reverse()
    pairs=_brace_pairs(src)
    replacements=[]
    for n,node in nodes.items():
        x,y=raw[n]
        if n in sizes:
            width,height,anchor_x,anchor_y=sizes[n]
            view=(f'ViewInfo = GroupInfo {{ Pos = {{ {x:.3f}, {y:.3f} }}, '
                  f'Flags = {{ AllowPan = true, AutoSnap = true, RemoveRouters = true }}, '
                  f'Size = {{ {width:.3f}, {height:.3f}, {anchor_x:.3f}, {anchor_y:.4f} }}, '
                  'Direction = "Horizontal", PipeStyle = "Direct", Scale = 1, Offset = { 0, 0 } }')
            replacements.append((_generated_group_view_span(src,node,pairs),view))
        else:
            replacements.append((node.span,f'{x:.3f}, {y:.3f}'))
    replacements+=annotations
    output=src
    for (a,b),new in sorted(replacements,reverse=True):output=output[:a]+new+output[b:]
    if _normal_layout_bytes(src,clean_annotations)!=_normal_layout_bytes(output,clean_annotations):
        raise ValueError('Non-position content was altered')
    newnodes,_=parse(output)
    if any(newnodes[n].old!=raw[n] for n in nodes):raise ValueError('Position readback mismatch')
    # Preserve the established host count for clean: Fusion expands each
    # Custom tool into four additional internal tools when imported.
    count=len(nodes)+len(items)+(4*sum(v.reg=='Custom' for v in nodes.values()) if clean_annotations or any(n.startswith(('FolderGroup','Section')) for n in nodes) else 0)
    return output,{'layout_version':VERSION,'nodekit_commit':UPSTREAM_COMMIT,'nodes':count,'processing_nodes':len(nodes),'changed_positions':sum(raw[n]!=nodes[n].old for n in nodes),'folder_underlays':len(items),'scopes':metrics,'non_position_sha256':hashlib.sha256(_normal_layout_bytes(src,clean_annotations).encode('utf8')).hexdigest(),'position_only':True,'group_view_geometry':len(sizes)}

def arrange_file(source,output=None,*,version_fallback=False):
    source=Path(source).resolve(strict=True);target=Path(output) if output else source.with_name(source.stem+'-arranged.comp')
    if target.resolve()==source:raise ValueError('Refusing source overwrite')
    raw=source.read_bytes();src=raw.decode('utf8');new,receipt=arrange_text(src);data=new.encode('utf8')
    if target.exists() and target.read_bytes()!=data:
        # Import retries must not replace a comp that a saved project could
        # still reference. Explicit CLI output paths keep fail-closed behavior.
        if not version_fallback:raise FileExistsError('Existing different layout: '+str(target))
        target=target.with_name(target.stem+'-'+VERSION+target.suffix)
        if target.exists() and target.read_bytes()!=data:raise FileExistsError('Existing different versioned layout: '+str(target))
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():target.write_bytes(data)
    receipt.update({'source_sha256':hashlib.sha256(raw).hexdigest(),'output_sha256':hashlib.sha256(data).hexdigest(),'source':str(source),'output':str(target)})
    return receipt

def _edge_cross(e,f,coords):
    if len({e.source,e.target,f.source,f.target})<4:return 0
    a,b=coords[e.source],coords[e.target];c,d=coords[f.source],coords[f.target]
    def orient(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    return int(orient(a,b,c)*orient(a,b,d)<0 and orient(c,d,a)*orient(c,d,b)<0)

def _cross_count(edges,coords):
    return sum(_edge_cross(e,f,coords) for i,e in enumerate(edges) for f in edges[i+1:])

def _reduce_crossings(coords,edges,spine,labels):
    """Swap existing slots only within a row/folder, never move the rail."""
    result=dict(coords);groups=collections.defaultdict(list);incident=collections.defaultdict(set)
    for n,(x,y) in coords.items():
        if n not in spine:groups[(labels.get(n),y)].append(n)
    for i,e in enumerate(edges):
        incident[e.source].add(i);incident[e.target].add(i)
    def score(affected):
        crossing=0;wire=0.
        for i in affected:
            e=edges[i];a=result[e.source];b=result[e.target]
            wire+=abs(a[0]-b[0])/110+abs(a[1]-b[1])/33
            for j,f in enumerate(edges):
                if i==j or (j in affected and j<i):continue
                crossing+=_edge_cross(e,f,result)
        return crossing,round(wire,8)
    # Deterministic bounded passes prevent large live graphs from stalling.
    if len(edges)>350:return result
    for sweep in range(3):
        changed=False
        for group in groups.values():
            order=sorted(group,key=lambda n:(result[n][0],n))
            for k,a in enumerate(order):
                for b in order[k+1:]:
                    affected=incident[a]|incident[b]
                    if not affected:continue
                    before=score(affected);result[a],result[b]=result[b],result[a]
                    if score(affected)<before:changed=True
                    else:result[a],result[b]=result[b],result[a]
        if not changed:break
    return result

def main(argv=None):
    p=argparse.ArgumentParser(description='PSD2Fusion layout-only arrangement')
    p.add_argument('source');p.add_argument('-o','--output')
    p.add_argument('--plan',action='store_true',help='report a layout-only candidate without writing a composition')
    a=p.parse_args(argv)
    if a.plan:
        if a.output is not None:p.error('--plan does not accept --output')
        from .graph_plan import plan_text
        try:receipt=plan_text(Path(a.source).read_bytes().decode('utf8'))
        except (ValueError,OSError) as exc:p.error(str(exc))
    else:receipt=arrange_file(a.source,a.output)
    print(json.dumps(receipt,ensure_ascii=False));return 0
if __name__=='__main__':raise SystemExit(main())
