# `peak` sits beside this file, so the script runs from a checkout of this
# repository and not only from the machine where it was first written.
import sys, os, re, json, subprocess, tempfile
import peak
from peak import INK, CREAM, MAR, OUT, render, svg_tile, svg_mark
from PIL import Image

for d in ("svg","png","png/app-icon","png/favicon","png/lockup","png/mark","tokens","docs"):
    os.makedirs(f"{OUT}/{d}",exist_ok=True)

# ---------- wordmark ----------
WS=open('/downloads/brand/svg/drishti-wordmark.svg').read()
inner=re.search(r'(<g transform="[^"]*">.*</g>)', WS, re.S).group(1)
inner_cream=inner.replace('#151B2B', CREAM)
# measure ink bbox of the wordmark at native size
tmp=f'{OUT}/png/.wm.png'
open(f'{OUT}/.wm.svg','w').write(WS)
render(WS, tmp, 1222, bg=CREAM)
im=Image.open(tmp).convert('RGB'); px=im.load(); W,H=im.size
xs=[];ys=[]
for y in range(H):
    for x in range(W):
        if px[x,y]!=(251,241,222): xs.append(x); ys.append(y)
wx0,wx1,wy0,wy1=min(xs),max(xs),min(ys),max(ys)
print('wordmark bbox',wx0,wy0,wx1,wy1,'size',wx1-wx0,wy1-wy0)
Ww=wx1-wx0+1; Wh=wy1-wy0+1
# mark bbox aspect
bx0,by0,bx1,by1=peak.BBOX; MW=bx1-bx0; MH=by1-by0

def lockup_h(fg, dot, ground=None, mark_ratio=0.98, gap_ratio=0.42, pad_ratio=0.5):
    mh=Wh*mark_ratio; mw=mh*MW/MH; gap=mh*gap_ratio; pad=mh*pad_ratio
    w=pad*2+mw+gap+Ww; h=pad*2+Wh
    base=pad+Wh                      # wordmark baseline
    # wordmark: its own coordinate space, shifted so bbox top-left is at (pad+mw+gap, pad)
    wm_t = f'translate({pad+mw+gap-wx0:.2f},{pad-wy0:.2f})'
    # mark: base on the baseline, height mh
    s=mh/MH
    mx=pad; my=base-mh
    mark_t=f'translate({mx-bx0*s:.2f},{my-by0*s:.2f}) scale({s:.6f})'
    r=f'<rect width="{w:.2f}" height="{h:.2f}" fill="{ground}"/>' if ground else ""
    body=inner if fg==INK else inner_cream
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}" height="{h:.2f}" viewBox="0 0 {w:.2f} {h:.2f}">{r}'
            f'<g transform="{mark_t}"><path d="{peak.peak_master()}" fill="{fg}"/></g>'
            f'<g transform="{wm_t}">{body}</g></svg>'), (w,h,mh)

def lockup_v(fg, ground=None, mark_ratio=0.85, gap_ratio=0.34, pad_ratio=0.5):
    mh=Wh*mark_ratio; mw=mh*MW/MH; gap=mh*gap_ratio; pad=mh*pad_ratio
    w=max(Ww, mw)+pad*2; h=pad*2+mh+gap+Wh
    s=mh/MH
    mx=(w-mw)/2; my=pad
    mark_t=f'translate({mx-bx0*s:.2f},{my-by0*s:.2f}) scale({s:.6f})'
    wm_t=f'translate({(w-Ww)/2-wx0:.2f},{pad+mh+gap-wy0:.2f})'
    r=f'<rect width="{w:.2f}" height="{h:.2f}" fill="{ground}"/>' if ground else ""
    body=inner if fg==INK else inner_cream
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}" height="{h:.2f}" viewBox="0 0 {w:.2f} {h:.2f}">{r}'
            f'<g transform="{mark_t}"><path d="{peak.peak_master()}" fill="{fg}"/></g>'
            f'<g transform="{wm_t}">{body}</g></svg>'), (w,h,mh)

combos=[("light",INK,CREAM),("dark",CREAM,INK),("mono-ink",INK,None),("mono-cream",CREAM,None)]
meta={}
for name,fg,ground in combos:
    for kind,fn in (("horizontal",lockup_h),("stacked",lockup_v)):
        s,dims=fn(fg,ground)
        open(f'{OUT}/svg/lockup-{kind}-{name}.svg','w').write(s)
        w,h,mh=dims
        render(s, f'{OUT}/png/lockup/lockup-{kind}-{name}-2x.png', int(round(w*2)), bg=ground)
        meta[f'{kind}-{name}']=dict(w=round(w,2),h=round(h,2),mark_h=round(mh,2))
print('lockups', json.dumps(meta,indent=1)[:600])

# ---------- marks ----------
open(f'{OUT}/svg/peak-mark-mono-ink.svg','w').write(svg_mark(1024, INK, None))
open(f'{OUT}/svg/peak-mark-mono-cream.svg','w').write(svg_mark(1024, CREAM, None))
render(svg_mark(1024, INK, None), f'{OUT}/png/mark/peak-1024-transparent-ink.png',1024)
render(svg_mark(1024, CREAM, None), f'{OUT}/png/mark/peak-1024-transparent-cream.png',1024)
render(svg_mark(1024, INK, CREAM), f'{OUT}/png/mark/peak-1024-cream.png',1024, bg=CREAM)
render(svg_mark(1024, CREAM, INK), f'{OUT}/png/mark/peak-1024-ink.png',1024, bg=INK)

# ---------- app icons: 3 grounds x 9 sizes ----------
grounds={"cream":(CREAM,INK),"ink":(INK,CREAM),"marigold":(MAR,INK)}
SIZES=[16,24,32,48,64,128,256,512,1024]
for gname,(bg,fg) in grounds.items():
    for N in SIZES:
        s=svg_tile(N,bg,fg)
        open(f'{OUT}/svg/app-icon-{gname}-{N}.svg','w').write(s)
        render(s, f'{OUT}/png/app-icon/app-icon-{gname}-{N}.png', N, bg=None)
print('icons ok')

# ---------- favicons ----------
for N in (16,24,32,48):
    s=svg_tile(N,INK,CREAM)
    open(f'{OUT}/svg/favicon-{N}.svg','w').write(s)
    render(s, f'{OUT}/png/favicon/favicon-{N}.png', N)
s=svg_tile(64,INK,CREAM); open(f'{OUT}/svg/favicon.svg','w').write(s)
render(s, f'{OUT}/png/favicon/favicon.svg.png',64)
render(svg_tile(180,INK,CREAM,square=True), f'{OUT}/png/favicon/apple-touch-icon-180.png',180)
render(svg_tile(192,INK,CREAM,square=True), f'{OUT}/png/favicon/android-chrome-192.png',192)
render(svg_tile(512,INK,CREAM,square=True), f'{OUT}/png/favicon/android-chrome-512.png',512)
subprocess.run(["magick",
  f'{OUT}/png/favicon/favicon-16.png',f'{OUT}/png/favicon/favicon-24.png',
  f'{OUT}/png/favicon/favicon-32.png',f'{OUT}/png/favicon/favicon-48.png',
  f'{OUT}/png/favicon/favicon.ico'],check=True,capture_output=True)
print('favicons ok')

# ---------- tokens ----------
tokens={
 "color":{"ink":"#151B2B","cream":"#FBF1DE","marigold":"#E9A13B"},
 "colorNote":"Ink and Cream are the identity. Marigold is the one accent: icon ground, rules, highlight.",
 "type":{"wordmark":{"family":"Quicksand","weight":700,"tracking":"-0.012em"},
         "telugu":{"family":"Noto Sans Telugu","weight":500},
         "body":{"family":"Noto Sans","weight":400}},
 "scale":{"display":48,"h1":32,"h2":24,"h3":20,"body":16,"small":14,"caption":12},
 "mark":{"minSizePx":16,"clearSpaceRatio":0.5,"clearSpaceOf":"mark height"},
 "lockup":{"horizontal":{"minWidthPx":120},"stacked":{"minWidthPx":96}}
}
json.dump(tokens, open(f'{OUT}/tokens/tokens.json','w'), indent=2)
open(f'{OUT}/tokens/tokens.css','w').write(""":root{
  --ink:#151B2B;
  --cream:#FBF1DE;
  --marigold:#E9A13B;
  --font-wordmark:"Quicksand",system-ui,sans-serif;
  --font-telugu:"Noto Sans Telugu",system-ui,sans-serif;
  --font-body:"Noto Sans",system-ui,sans-serif;
  --tracking-wordmark:-0.012em;
  --size-display:48px; --size-h1:32px; --size-h2:24px; --size-h3:20px;
  --size-body:16px; --size-small:14px; --size-caption:12px;
  --mark-min:16px; --mark-clearspace:0.5;   /* x mark height */
  --lockup-h-min:120px; --lockup-v-min:96px;
}
""")
print('tokens ok')
