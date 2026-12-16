import os, sys
sys.path.insert(0,'/downloads/drishti-peak')
from PIL import Image, ImageDraw, ImageFont
INKH='#151B2B'; FB='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'; FR='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
OUT='/downloads/drishti-peak'
def f(p,s): return ImageFont.truetype(p,s)
def flat(p):
    im=Image.open(p).convert('RGBA'); o=Image.new('RGB',im.size,(255,255,255)); o.paste(im,(0,0),im); return o

def clearspace(kind,name,ground,mark_h,label,target_w=760):
    im=flat(f'{OUT}/png/lockup/lockup-{kind}-{name}-2x.png')
    sc=target_w/im.width
    im=im.resize((int(im.width*sc),int(im.height*sc)),Image.LANCZOS)
    mark_h=mark_h*sc
    cs=int(mark_h*0.5)
    W=im.width+2*cs; H=im.height+2*cs
    tile=Image.new('RGB',(W,H),ground)
    tile.paste(im,(cs,cs))
    d=ImageDraw.Draw(tile)
    # dashed rect at the content edge and at the clear-space edge
    def dash(box,color,w=2):
        x0,y0,x1,y1=box
        for x in range(x0,x1,16): d.line([(x,y0),(min(x+8,x1),y0)],fill=color,width=w); d.line([(x,y1),(min(x+8,x1),y1)],fill=color,width=w)
        for y in range(y0,y1,16): d.line([(x0,y),(x0,min(y+8,y1))],fill=color,width=w); d.line([(x1,y),(x1,min(y+8,y1))],fill=color,width=w)
    dash([cs,cs,cs+im.width-1,cs+im.height-1],'#C2402E')
    dash([0,0,W-1,H-1],'#1E5B45')
    # mark-height measure
    return tile

tiles=[clearspace('horizontal','light','#FBF1DE',297.92,'h',760),
       clearspace('stacked','light','#FBF1DE',258.4,'s',420)]
pad=26
W=max(t.width for t in tiles)+2*pad
H=120+sum(t.height+90 for t in tiles)+pad
sh=Image.new('RGB',(W,H),'white'); d=ImageDraw.Draw(sh)
d.text((pad,26),'Clear space and minimum size',fill=INKH,font=f(FB,28))
d.text((pad,64),'Green: the clear-space boundary, half the mark height from the artwork. Red: the artwork edge.',
       fill=(110,110,110),font=f(FR,12))
y=110
for t,lab in zip(tiles,['Horizontal lockup - clear space = half the mark height on all four sides. Minimum width 112 px.',
                        'Stacked lockup - same rule. Minimum width 128 px.']):
    sc=1.0
    tt=t.resize((int(t.width*sc),int(t.height*sc)),Image.LANCZOS)
    sh.paste(tt,(pad,y)); y+=tt.height+8
    d.text((pad,y),lab,fill=INKH,font=f(FR,13)); y+=82
sh.save(f'{OUT}/png/proof-clearspace.png'); print('clearspace',sh.size)

# ---------- usage note ----------
open(f'{OUT}/docs/USAGE.md','w').write('''# Drishti - the Peak mark

One shape: two peaks, one tall one low, chisel-cut tops. Ink on cream, cream on ink,
or ink on marigold. Nothing else.

## What to use where

| Need | File |
|---|---|
| Anything vector, light ground | `svg/peak-mark-mono-ink.svg` |
| Anything vector, dark ground | `svg/peak-mark-mono-cream.svg` |
| Transparent master, 1024 | `png/mark/peak-1024-transparent-ink.png` (also `-cream`) |
| App icon, any ground, any size | `png/app-icon/app-icon-{cream,ink,marigold}-{16..1024}.png` |
| Favicon | `png/favicon/favicon.ico` plus `favicon-16/24/32/48.png` and `svg/favicon.svg` |
| iOS home screen | `png/favicon/apple-touch-icon-180.png` |
| Android / PWA | `png/favicon/android-chrome-192.png`, `-512.png`, `site.webmanifest` |
| Header, horizontal | `svg/lockup-horizontal-light.svg` (or `-dark`) |
| Header, stacked | `svg/lockup-stacked-light.svg` (or `-dark`) |
| One colour, print, stamp, embroidery | `svg/lockup-*-mono-ink.svg` and `svg/lockup-*-mono-cream.svg` |
| Tokens | `tokens/tokens.json`, `tokens/tokens.css` |

## Rules

**Clear space.** Half the mark's height on every side of any lockup or mark, measured from
the artwork edge. Nothing enters it: no type, no rule, no edge of the page.

**Minimum size.** The mark alone holds to 16 px. The horizontal lockup needs 112 px of width;
below that the wordmark stops resolving and the mark has to carry it alone. The stacked lockup
needs 128 px. In a favicon, use the icon tile, never the lockup.

**The 16 px cut is drawn, not shrunk.** At 16, 24, 32 and 48 the geometry is snapped to that
grid (see `src/peak.py`, `peak_grid`). Do not scale the 1024 master down to 16 - it goes soft
and the second peak disappears.

**Icon grounds.** Cream tile with ink mark is the default. Ink tile with cream mark is for dark
docks and toolbars. Marigold tile with ink mark is the one that wins in a crowded dock; it is
the accent, so use it for the app icon and nothing else.

## Do not

- Do not add a third peak, a sun, a ray, or an eye.
- Do not outline it, add a stroke, or round the chisel tops.
- Do not put it on a gradient or a photograph.
- Do not rotate it, squash it, or stretch it. The peaks stay upright and the base stays level.
- Do not set it in marigold on cream: the contrast is not there.
- Do not put the mark inside a circle or a squircle of a different radius than the icon tile.
- Do not pair it with the Telugu letter mark. Only one mark at a time.
- Do not recolour the mark to Kumkum or Leaf. Those are UI state colours, not logo colours.

## Rebuild

`src/peak.py` holds the geometry and the grid snapping. `src/build.py` writes every asset.
`python3 src/build.py` from the project root reproduces the whole set.
''')
print('usage ok')
