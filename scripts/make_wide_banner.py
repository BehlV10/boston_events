#!/usr/bin/env python3
"""Draw banner_wide.jpg, the computer banner: a strip about 20 times as wide as it is tall.

It is banner.jpg (the picture itself stays exactly as it is) with the sky, water, shore and bridge
carried on to both sides, so the whole skyline fits a banner 220px tall on any window and the site's
name sits left of the Zakim Bridge. The middle of the strip is left of the skyline's, so with
"background-position: center" the skyline stays right of the name at every width.

    python scripts/make_wide_banner.py && python static_art.py     # needs numpy

A larger version of the same picture works too: it is scaled to the size the numbers below are for.
For a different picture, save a wide strip as banner_wide.jpg yourself and run  python static_art.py.
"""
import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = np.asarray(Image.open(os.path.join(ROOT, "banner.jpg")).convert("RGB").resize((1344, 756), Image.LANCZOS)).astype(float)
H, W0 = S.shape[:2]


def sm(col, s):
    """a column of pixels, blurred up and down"""
    r = int(4 * s) + 1
    k = np.exp(-.5 * (np.arange(-r, r + 1) / s) ** 2)
    k /= k.sum()
    p = np.pad(col, ((r, r), (0, 0)), mode="edge")
    return np.stack([np.convolve(p[:, i], k, "valid") for i in range(3)], 1)


X0,WW=3600,7600; R0=X0+W0
def carry(col,n,far=None,reach=1400):
    """a column of sky or water carried sideways, its texture smoothed out, easing toward a far color"""
    far=col if far is None else far; t=np.clip(np.arange(n)/reach,0,1); t=(t*t*(3-2*t))[None,:,None]
    return col[:,None]*(1-t)+far[:,None]*t
def soft(mask,r): return np.asarray(Image.fromarray((mask*255).astype('uint8')).filter(ImageFilter.GaussianBlur(r))).astype(float)[...,None]/255
def bumps(w,h,base,lo,hi,seed,step=9,taper=0):
    """a tree line's outline: 1 below it, 0 above"""
    k=3; im=Image.new('L',(w*k,h*k),0); d=ImageDraw.Draw(im); r=random.Random(seed); x=-10
    while x<w+10:
        q=r.uniform(lo,hi)*(1-taper*x/w); b=base(x); d.ellipse([(x-q*1.2)*k,(b-q)*k,(x+q*1.2)*k,(b+q)*k],fill=255); x+=step*r.uniform(.6,1.3)
    d.polygon([(0,h*k)]+[(x*k,base(x)*k) for x in range(0,w+8,8)]+[(w*k,h*k)],fill=255)
    return np.asarray(im.resize((w,h),Image.LANCZOS)).astype(float)/255
def build():
    rng=np.random.default_rng(3); C=np.zeros((H,WW,3)); C[:,X0:R0]=S
    HZ=486
    # left: sky above the shore, water below
    c=S[:,1:14].mean(1).copy(); c[380:HZ]=np.linspace(c[372:380].mean(0),S[395:405,60:70].mean((0,1))*.5+c[372:380].mean(0)*.5,HZ-380)
    c[HZ:640]=S[560:640,150:260].mean((0,1)); c[640:]=S[640:,1:60].mean(1); c=np.r_[c[:HZ],sm(c[HZ:],14)]; c[:HZ]=sm(c[:HZ],5); L=carry(c,X0)
    # right
    c=S[:,-14:-1].mean(1).copy(); c[398:HZ]=S[392:398,-14:-1].mean((0,1)); c[462:530]=S[528:540,-14:-1].mean((0,1)); c[:450]=sm(c[:450],5); c[453:]=sm(c[453:],8); R=carry(c,WW-R0)
    grain=rng.normal(0,1,(H,WW))[...,None]*2.2
    C[:,:X0]=L[:,::-1]; C[:,R0:]=R; C+=grain*np.r_[np.ones(X0),np.zeros(W0),np.ones(WW-R0)][None,:,None]
    Y=np.arange(H)[:,None]
    def rewater(M,base,shore):
        """keep the ripples and reflections of M, on the color of the carried water"""
        lowf=np.asarray(Image.fromarray(M.clip(0,255).astype('uint8')).filter(ImageFilter.GaussianBlur(28))).astype(float)
        a=(np.clip((Y-shore[None]-2)/10,0,1)*np.clip(np.arange(M.shape[1])/300,0,1)[None])[...,None]; return M*(1-a)+(M-lowf+base)*a
    tx=[0,90,98,200,300,460,600,640,705]; ty=[398,398,462,464,456,456,460,464,486]; bx=[0,190,290,560,705]; by=[526,508,494,487,487]
    # left shore: the tree-lined bank, mirrored, tapering off like its twin
    n=705; xx=np.arange(n); M=rewater(S[:,:n],C[:,X0-n:X0][:,::-1],np.interp(xx,bx,by))
    m=bumps(n,H,lambda x:np.interp(x,tx,ty) if x>97 else 470,5,10,5)
    m[:470]=np.where(xx[None]>97,m[:470],0); m[402:480,:93]=1; m[392:402,:62]=1; m[402:411,70:93]=0
    m=m*np.clip((640-Y)/80,0,1)*np.clip((n-xx)/120+(Y<np.interp(xx,bx,by)[None]),0,1)
    a=soft(m,.6); C[:,X0-n:X0]=(C[:,X0-n:X0][:,::-1]*(1-a)+M*a)[:,::-1]
    # round the corner in the bank where the halves meet
    w=230; off=.15*(w-np.abs(np.arange(-w,w)+.5))**2/w; g=np.interp(np.arange(H),[470,505,560,640],[0,1,1,0]); src=C[:,X0-w:X0+w].copy()
    for q in range(2*w):
        yy=np.arange(H)+off[q]*g; lo=np.minimum(yy.astype(int),H-2); f=(yy-lo)[:,None]; C[:,X0-w+q]=src[lo,q]*(1-f)+src[lo+1,q]*f
    # right: the far bank carried on, then the bridge and the bank it lands on, mirrored
    n=WW-R0; k=np.arange(n)%252; k=np.where(k<126,k,251-k); M=S[:,W0-1-k]
    m=bumps(n,H,lambda x:434,2.5,5,9,7); m[454:]=0; m[424:454,:30]=1; a=soft(m,.6); C[:,R0:]=C[:,R0:]*(1-a)+M*a
    n=960; xs=W0-1-np.arange(n); shore=np.where(xs>760,500,np.interp(xs,bx,by)); M=rewater(S[:,W0-n:][:,::-1],C[:,R0:R0+n],shore)
    m=np.zeros((H,n)); m[453:]=1
    for a_,b_ in ((1174,1206),(1050,1093)): m[431:453,(xs>=a_)&(xs<b_)]=1
    m[400:453,:73]=1
    t=bumps(n,H,lambda x:np.interp(x,[0,584,600,680,860,960],[453,453,460,456,466,487]),3,8,4); m=np.where((xs<765)[None],t,m)
    m=m*np.clip((640-Y)/80,0,1)*np.clip((n-np.arange(n))/120+(Y<shore[None]),0,1)
    a=soft(m,.5); C[:,R0:R0+n]=C[:,R0:R0+n]*(1-a)+M*a
    C[:,X0+w:R0]=S[:,w:]
    return Image.fromarray(C.clip(0,255).astype('uint8'))


if __name__ == "__main__":
    top, bottom = 203, 568                       # the rows shown: a little sky over the towers, some water below
    middle = X0 + 672 - 282                      # the skyline's middle sits 282px right of the strip's
    half = min(middle, WW - middle)
    build().crop((middle - half, top, middle + half, bottom)).save(os.path.join(ROOT, "banner_wide.jpg"), quality=92)
