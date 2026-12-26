#!/usr/bin/env python3
"""Draw banner_wide.jpg, the computer banner: a strip about 14 times as wide as it is tall.

It is banner.jpg (the skyline, bridge to Prudential, stays exactly as drawn) with the sky, water and
shore carried on to both sides, so the whole skyline fits a banner 220px tall on any window and the
site's name sits over calm sky. The middle of the picture is left of the skyline: with
"background-position: center", the skyline stays in the right half at every width.

    python scripts/make_wide_banner.py && python static_art.py     # needs numpy

To use another picture instead: save it as banner_wide.jpg (same idea: the scene small and low, right
of the middle, the left third calm) and run  python static_art.py.
"""

import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'banner.jpg')
S=np.asarray(Image.open(SRC).convert('RGB')).astype(float).copy(); H,W0=S.shape[:2]
def lift(x0,x1,y0,y1):   # paint a boat out: carry the water across it, row by row
    a=S[y0:y1,x0-8:x0].mean(1)[:,None]; b=S[y0:y1,x1:x1+8].mean(1)[:,None]; t=np.linspace(0,1,x1-x0)[None,:,None]; S[y0:y1,x0:x1]=a*(1-t)+b*t
lift(326,428,512,710)
X0,WW=3400,7100; R0=X0+W0
def sm(col,s):
    r=int(4*s)+1; k=np.exp(-.5*(np.arange(-r,r+1)/s)**2); k/=k.sum()
    p=np.pad(col,((r,r),(0,0)),mode='edge'); return np.stack([np.convolve(p[:,i],k,'valid') for i in range(3)],1)
def ping(n,a,b):
    L=b-a; k=np.arange(n)%(2*L); return np.where(k<L,a+k,b-1-(k-L))
def spread(col,n,s1=22,reach=900):
    lv=[col]+[sm(col,s) for s in np.linspace(2,s1,14)]
    t=np.clip(np.arange(n)/reach,0,1)*14; j=np.minimum(13,t.astype(int)); f=np.minimum(1,t-j)[None,:,None]
    lv=np.stack(lv); return lv[j].transpose(1,0,2)*(1-f)+lv[j+1].transpose(1,0,2)*f
def build():
    C=np.zeros((H,WW,3)); C[:,X0:R0]=S
    HZ=477                                   # where the river meets the far shore
    # ---- left: sky, then calm water ----
    n=X0
    col=np.empty((H,3)); col[:]=S[:,0:4].mean(1)
    col[414:HZ]=np.linspace(S[413,0:4].mean(0),S[462,232:240].mean(0),HZ-414)
    col[HZ:]=S[HZ:,297:303].mean(1); col[HZ:500]=S[500:512,297:303].mean((0,1)); 
    L=spread(col,n)
    m=S[:300][:,ping(n,0,540)]; a=np.clip((285-np.arange(300))/50,0,1)[:,None,None]
    L[:300]=m*a+L[:300]*(1-a)
    C[:,:X0]=L[:,::-1]
    # ---- right: sky mirrored, water carried on ----
    n=WW-R0
    col=np.empty((H,3)); col[:]=S[:,-4:].mean(1)
    col[398:HZ]=np.linspace(S[398,-4:].mean(0),S[462,232:240].mean(0),HZ-398); col[HZ:]=S[HZ:,-4:].mean(1); col[HZ:535]=S[535:540,-4:].mean((0,1))
    R=spread(col,n); idx=W0-1-ping(n,0,322); a=np.clip((356-np.arange(396))/22,0,1)[:,None,None]; R[:396]=S[:396][:,idx]*a+R[:396]*(1-a)
    C[:,R0:]=R
    # ---- shapes, drawn 3x and shrunk ----
    k=3; y0,y1=380,H; rng=random.Random(7)
    im=Image.fromarray(C[y0:y1].clip(0,255).astype('uint8')).resize((WW*k,(y1-y0)*k),Image.BICUBIC); d=ImageDraw.Draw(im)
    NAVY=(13,15,50); PUR=(120,66,84); LAMP=(255,214,110)
    P=lambda x,y:((X0+x)*k,(y-y0)*k)
    def poly(p,c): d.polygon([P(*q) for q in p],fill=c)
    def ell(x,y,rx,ry,c): d.ellipse([*P(x-rx,y-ry),*P(x+rx,y+ry)],fill=c)
    def rect(a,b,c_,e,c): d.rectangle([*P(a,b),*P(c_,e)],fill=c)
    def shore(xa,xb,y,r0,r1,c,step=9):
        x=xa
        while x<xb:
            r=rng.uniform(r0,r1); ell(x,y,r*1.25,r,c); x+=step*rng.uniform(.6,1.3)
    # far hills and tree line
    for a,b,y,c in ((-3400,-150,470,(150,84,80)),(-3400,-330,476,(74,42,72))):
        poly([(a,y)]+[(x,y-4*np.sin(x/90)-3*np.sin(x/37+1)-2*np.sin(x/13)) for x in range(a,b-240,6)]+[(b,483),(a,483)],c)
    shore(W0+300,2320,470,5,11,(44,28,66),11); rect(W0+300,468,2320,486,(30,22,60))
    # low buildings after the right edge of the picture
    x=W0-6
    while x<W0+760:
        w=rng.randint(26,70); t=max(0,(x-W0)/760); h=rng.uniform(18,62)*(1-.6*t)
        base=(54,38,78) if rng.random()<.45 else (24,22,60)
        top=462-h; rect(x,top,x+w,475,base); 
        if rng.random()<.5: rect(x+w*.3,top-5,x+w*.6,top,base)
        for wy in np.arange(top+6,456,7):
            for wx in np.arange(x+4,x+w-5,6):
                if rng.random()<.3: rect(wx,wy,wx+2.4,wy+2.6,(255,196,112) if rng.random()<.7 else (170,110,90))
        x+=w+rng.randint(-8,7)
    shore(W0-8,W0+840,464,7,13,NAVY,12); rect(W0-8,464,W0+840,482,NAVY)
    img=im.resize((WW,y1-y0),Image.LANCZOS); C[y0:y1]=np.asarray(img).astype(float); C[:,X0:R0]=S
    # ---- the bridge, mirrored, until it lands on the far bank ----
    m=W0-1198; C[466:530,R0:R0+m]=S[466:530,W0-m:][:,::-1]
    im=Image.fromarray(C[y0:y1].clip(0,255).astype('uint8')).resize((WW*k,(y1-y0)*k),Image.BICUBIC); d=ImageDraw.Draw(im)
    e=W0+m-26
    poly([(e,466),(e+900,466),(e+900,484),(e+300,488),(e+120,500),(e+30,508),(e-14,508),(e-4,490)],NAVY)
    poly([(e-14,508),(e+30,508),(e+120,500),(e+300,488),(e+260,494),(e+60,516),(e,516)],(176,92,66))
    for q in range(9): x=e+20+q*62; ell(x,470,1.8,1.8,LAMP)
    img=np.asarray(im.resize((WW,y1-y0),Image.LANCZOS)).astype(float)
    C[y0:y1,R0+m-60:R0+m+1000]=img[:,R0+m-60:R0+m+1000]
    # ---- the park, mirrored into a point of land; the big trees stay a clump in its middle ----
    old=C[:,X0-296:X0].copy(); new=S[:,:296][:,::-1].copy(); xs=np.arange(295,-1,-1); lum=new@np.array([.3,.59,.11])
    keep=np.zeros((H,296))
    keep[HZ+4:]=1
    tree=(lum<74)&(new[...,0]<new[...,2]*2.6); keep[414:HZ+4]=tree[414:HZ+4]
    keep[414:463,xs>64]=0; keep[414:467,(xs>124)&(xs<178)]=0; keep[414:HZ+4,(xs>150)&(lum[414:HZ+4].min(0)>50)]=0
    keep[414:HZ+4]=np.where((lum[414:HZ+4]>42)&(xs[None]>100),0,keep[414:HZ+4])
    ki=Image.fromarray((keep*255).astype('uint8')); kd=ImageDraw.Draw(ki)
    for cx,cy,rx,ry in ((97,474,21,22),(129,474,16,18)): kd.ellipse([295-cx-rx,cy-ry,295-cx+rx,cy],fill=255); new[cy-ry-1:460,295-cx-rx:295-cx+rx+1]=(13,15,50)
    ks=np.asarray(ki.filter(ImageFilter.GaussianBlur(.8))).astype(float)/255; keep[:HZ+4]=ks[:HZ+4]
    keep[:494,xs>262]=0
    fade=np.clip((292-xs)/70,0,1)[None]; water=(lum>84)&(np.arange(H)[:,None]>HZ+16+xs[None]*0)
    edge=490+(296-xs)*.31                                       # below the embankment it's all water
    below=np.arange(H)[:,None]>edge[None]+22
    keep=np.where(water|below,np.minimum(keep,fade),keep)
    nw=222; q=(np.arange(nw)+.5)*296/nw-.5; lo=np.clip(q.astype(int),0,294); f=(q-lo)[None,:,None]   # a little shorter than its twin
    new=new[:,lo]*(1-f)+new[:,lo+1]*f; keep=keep[:,lo]*(1-f[...,0])+keep[:,lo+1]*f[...,0]
    C[:,X0-nw:X0]=C[:,X0-nw:X0]*(1-keep[...,None])+new*keep[...,None]
    # round the corner where the two halves meet
    w=170; X=np.arange(X0-w,X0+w); off=.18*(w-np.abs(X-X0+.5))**2/w; Y=np.arange(H)
    g=np.interp(Y,[495,560,600,720],[0,1,1,0]); src=C[:,X0-w:X0+w].copy()
    for q in range(2*w):
        yy=Y+off[q]*g; lo=np.minimum(yy.astype(int),H-2); f=(yy-lo)[:,None]; C[:,X0-w+q]=src[lo,q]*(1-f)+src[lo+1,q]*f
    im=Image.fromarray(C.clip(0,255).astype('uint8'))
    return im
if __name__ == '__main__':
    top, bottom, right_of_middle = 122, 586, 576      # rows shown; how far the skyline's middle sits right of the picture's
    middle = X0 + W0 // 2 - right_of_middle
    half = min(middle, WW - middle)
    build().crop((middle - half, top, middle + half, bottom)).save(os.path.join(ROOT, 'banner_wide.jpg'), quality=90)
