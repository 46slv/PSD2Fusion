"""Rectangle-aware, scope-local Fusion layout; no processing changes.
GroupInfo Size is (width,height,anchorX,anchorY) in saved flow coordinates.
An expanded group occupies its whole window, not its collapsed node header.
"""
from dataclasses import dataclass

GAP_X=56.0
GAP_Y=40.0
FRAME_X=42.0
FRAME_TOP=54.0
FRAME_BOTTOM=42.0
ANCHOR_Y=24.2424

@dataclass(frozen=True)
class Extent:
    left:float=55.0
    top:float=20.0
    right:float=55.0
    bottom:float=25.0

    @classmethod
    def group(cls, size):
        w,h,ax,ay=map(float,size)
        if w<=0 or h<=0: raise ValueError('Invalid GroupInfo Size')
        return cls(max(55.,ax),max(20.,ay),max(55.,w-ax),max(25.,h-ay))

def bounds(pos,e):
    x,y=pos
    return x-e.left,y-e.top,x+e.right,y+e.bottom

def overlaps(positions,extents,margin=0.):
    names=list(positions); rect={n:bounds(positions[n],extents[n]) for n in names}
    return [(a,b) for i,a in enumerate(names) for b in names[i+1:]
            if rect[a][0]<rect[b][2]+margin and rect[b][0]<rect[a][2]+margin
            and rect[a][1]<rect[b][3]+margin and rect[b][1]<rect[a][3]+margin]

def pack(positions,extents,rail_y):
    """Reserve asymmetric full extents across columns. Independently stack
    each column upward/downward from the shared horizontal rail; a large
    background folder must not push every unrelated clipping branch away.
    The input grid preserves semantic column order and producer rank.
    """
    if not positions:return {}
    cols={}
    for n,(x,y) in positions.items():cols.setdefault(x,[]).append(n)
    xs=sorted(cols);xx={};out={}
    for i,x in enumerate(xs):
        left=max(extents[n].left for n in cols[x])
        if not i:xx[x]=x
        else:
            last=xs[i-1];right=max(extents[n].right for n in cols[last])
            xx[x]=xx[last]+max(x-last,right+left+GAP_X)
        members=cols[x]
        centers=[n for n in members if positions[n][1]==rail_y]
        if len(centers)>1:raise ValueError('Duplicate rail position')
        core=extents[centers[0]] if centers else Extent()
        if centers:out[centers[0]]=(xx[x],rail_y)
        next_y=rail_y; next_e=core
        for n in sorted((n for n in members if positions[n][1]<rail_y), key=lambda n:-positions[n][1]):
            e=extents[n];v=min(positions[n][1],next_y-next_e.top-e.bottom-GAP_Y)
            out[n]=(xx[x],v);next_y=v;next_e=e
        next_y=rail_y;next_e=core
        for n in sorted((n for n in members if positions[n][1]>rail_y), key=lambda n:positions[n][1]):
            e=extents[n];v=max(positions[n][1],next_y+next_e.bottom+e.top+GAP_Y)
            out[n]=(xx[x],v);next_y=v;next_e=e
    out={n:(round(x,3),round(y,3)) for n,(x,y) in out.items()}
    if overlaps(out,extents):raise ValueError('Expanded rectangles overlap')
    return out

def enclosing_view(positions,extents):
    """Native local coordinates are x-centered and y from frame top.
    Include frame/header margin and all child rectangle borders, not centers.
    """
    rect=[bounds(p,extents[n]) for n,p in positions.items()]
    l=min(v[0] for v in rect)-FRAME_X;r=max(v[2] for v in rect)+FRAME_X
    t=min(v[1] for v in rect)-FRAME_TOP;b=max(v[3] for v in rect)+FRAME_BOTTOM
    mid=(l+r)/2; w=round(r-l,3);h=round(b-t,3)
    out={n:(round(x-mid,3),round(y-t,3)) for n,(x,y) in positions.items()}
    return out,(w,h,w/2,ANCHOR_Y)

def fits_view(positions,extents,size,margin=0.):
    w,h,_,_=size
    return all(l>=-w/2+margin and r<=w/2-margin and t>=margin and b<=h-margin
               for l,t,r,b in (bounds(p,extents[n]) for n,p in positions.items()))
