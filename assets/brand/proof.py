import os, sys
sys.path.insert(0,'/downloads/drishti-peak')
from PIL import Image, ImageDraw, ImageFont
INK=(21,27,43); CREAM=(251,241,222); MAR=(233,161,59)
INKH='#151B2B'; CREAMH='#FBF1DE'
FB='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
FR='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
OUT='/downloads/drishti-peak'
def f(p,s): return ImageFont.truetype(p,s)
def load(p,mode='RGBA'): return Image.open(p).convert(mode)

# ---------- 1a. small sizes at 8x ----------
def flat(path, bg=(255,255,255)):
    im=Image.open(path).convert('RGBA')
    out=Image.new('RGB',im.size,bg); out.paste(im,(0,0),im); return out
SMALL=[16,24,32,48]
grounds=[('cream',CREAM),('ink',INK),('marigold',MAR)]
pad=26; cellw=8*48+30; rowh=8*48+70
W=pad+150+len(SMALL)*cellw+pad; H=110+len(grounds)*rowh+pad
sh=Image.new('RGB',(W,H),'white'); d=ImageDraw.Draw(sh)
d.text((pad,24),'Drishti Peak - app icon at the sizes that decide it',fill=INKH,font=f(FB,26))
d.text((pad,60),'Each is the real PNG, upscaled 8x nearest neighbour, so one block is one pixel of the actual file. Drawn for each grid, not downsampled.',fill=(110,110,110),font=f(FR,12))
y=110
for gname,bg in grounds:
    d.text((pad,y+8*48//2-8),gname,fill=INKH,font=f(FB,16))
    x=pad+150
    for N in SMALL:
        im=flat(f'{OUT}/png/app-icon/app-icon-{gname}-{N}.png',bg if gname!='cream' else (255,255,255))
        big=im.resize((N*8,N*8),Image.NEAREST)
        cell=Image.new('RGB',(cellw-16,rowh-40),'white')
        cell.paste(big,((cellw-16-N*8)//2,0))
        sh.paste(cell,(x,y))
        d.text((x,y+8*48+8),f'{N} px',fill=(110,110,110),font=f(FR,12))
        x+=cellw
    y+=rowh
sh.save(f'{OUT}/png/proof-icon-small.png'); print('small sheet',sh.size)

# ---------- 1b. large sizes ----------
BIG=[64,128,256,512,1024]
pad=26; cellw=190; rowh=250
W=pad+150+len(BIG)*cellw+pad; H=110+len(grounds)*rowh+pad
sh=Image.new('RGB',(W,H),'white'); d=ImageDraw.Draw(sh)
d.text((pad,24),'Drishti Peak - app icon, large sizes',fill=INKH,font=f(FB,26))
d.text((pad,60),'64 to 1024, the master geometry. Every cell is a 160 px preview of the real file.',fill=(110,110,110),font=f(FR,12))
y=110
for gname,bg in grounds:
    d.text((pad,y+90),gname,fill=INKH,font=f(FB,16))
    x=pad+150
    for N in BIG:
        im=flat(f'{OUT}/png/app-icon/app-icon-{gname}-{N}.png')
        prev=im.resize((160,160),Image.LANCZOS)
        sh.paste(prev,(x,y+10))
        d.text((x,y+178),f'{N} px',fill=(110,110,110),font=f(FR,12))
        x+=cellw
    y+=rowh
sh.save(f'{OUT}/png/proof-icon-large.png'); print('large sheet',sh.size)

# ---------- 2. lockup sheet ----------
meta={}
rows=[('horizontal','light','#FBF1DE'),('horizontal','dark','#151B2B'),
      ('stacked','light','#FBF1DE'),('stacked','dark','#151B2B')]
cellh=470
W2=1500; H2=130+len(rows)*cellh
s2=Image.new('RGB',(W2,H2),'white'); d2=ImageDraw.Draw(s2)
d2.text((pad,26),'Drishti Peak - lockups',fill=INKH,font=f(FB,28))
d2.text((pad,64),'Horizontal and stacked, light and dark. Mark height 0.98x the wordmark cap height (horizontal) and 0.85x (stacked). Clear space 0.5x mark height on every side.',
        fill=(110,110,110),font=f(FR,12))
y=120
for kind,name,bg in rows:
    p=f'{OUT}/png/lockup/lockup-{kind}-{name}-2x.png'
    im=load(p)
    tw=980; sc=min(tw/im.width,(cellh-80)/im.height)
    prev=im.resize((int(im.width*sc),int(im.height*sc)),Image.LANCZOS)
    tile=Image.new('RGB',(tw+40,prev.height+40),(255,255,255) if bg=='#FBF1DE' else (240,240,240))
    tile.paste(prev,(20,20),prev)
    s2.paste(tile,(pad,y))
    d2.text((pad+tw+70,y+10),f'{kind} / {name}',fill=INKH,font=f(FB,16))
    # clear space guide
    d2.text((pad+tw+70,y+40),'clear space = 0.5 x mark height',fill=(110,110,110),font=f(FR,12))
    # true-size minimums
    mins=[('min width 120px',120),('min width 96px',96)]
    yy=y+80
    for label,wpx in mins:
        small=im.resize((wpx,int(im.height*wpx/im.width)),Image.LANCZOS)
        tt=Image.new('RGB',(wpx+8,small.height+8),bg)
        tt.paste(small,(4,4),small)
        s2.paste(tt,(pad+tw+70,yy))
        d2.text((pad+tw+70+wpx+14,yy+2),label,fill=(110,110,110),font=f(FR,11))
        yy+=small.height+16
    y+=cellh
s2.save(f'{OUT}/png/proof-lockups.png'); print('lockup sheet',s2.size)

# ---------- 3. dock mock ----------
study=Image.open('/downloads/skydive-marks-head-to-head-fb6b772a.png').convert('RGB')
bands=[(188,243),(388,443),(588,643),(788,843),(988,1043),(1188,1243),(1388,1443)]
def crops(colx0,colx1,px):
    out=[]
    for (y0,y1) in bands:
        box=study.crop((colx0,y0,colx1,y1))
        px_=box.load(); w,h=box.size
        xs=[];ys=[]
        for yy in range(h):
            for xx in range(w):
                r,g,b=px_[xx,yy]
                if abs(r-251)+abs(g-241)+abs(b-222)>40: xs.append(xx); ys.append(yy)
        if not xs: continue
        crop=box.crop((min(xs),min(ys),max(xs)+1,max(ys)+1))
        crop=crop.resize((px,px),Image.LANCZOS)
        out.append(crop)
    return out
c48=crops(1100,1345,48); c32=crops(900,1090,32)
print('competitor crops',len(c48),len(c32))
ours=[('marigold',f'{OUT}/png/app-icon/app-icon-marigold-48.png'),
      ('ink',f'{OUT}/png/app-icon/app-icon-ink-48.png'),
      ('cream',f'{OUT}/png/app-icon/app-icon-cream-48.png')]
def dock(px, icons, bar_bg, wall, slot=None):
    slot=slot or int(px*1.55)
    n=len(icons); w=slot*(n+1)+slot
    h=int(px*1.9)
    bar=Image.new('RGB',(w,h),wall)
    ImageDraw.Draw(bar).rounded_rectangle([0,0,w-1,h-1],radius=int(px*0.55),fill=bar_bg)
    x=slot//2+slot//2
    for im in icons:
        bar.paste(im,(x,(h-px)//2),im if im.mode=='RGBA' else None)
        x+=slot
    return bar
strip=Image.new('RGB',(1,1))
rows=[]
for label,bar_bg,wall in (('dock on a light wallpaper',(236,232,224),(214,209,199)),
                          ('dock on a dark wallpaper',(40,44,58),(26,29,40))):
    icons48=c48[:3]+[load(ours[0][1])]+c48[3:]
    icons32=c32[:3]+[load(f'{OUT}/png/app-icon/app-icon-marigold-32.png')]+c32[3:]
    d48=dock(48,icons48,bar_bg,wall); d32=dock(32,icons32,bar_bg,wall)
    w=max(d48.width,d32.width)+60; h=d48.height+d32.height+90
    band=Image.new('RGB',(w,h),wall)
    band.paste(d48,((w-d48.width)//2,30))
    band.paste(d32,((w-d32.width)//2,30+d48.height+20))
    ImageDraw.Draw(band).text((30,h-30),label+'  -  ours (marigold) in the middle, 48 px above, 32 px below',fill=(255,255,255) if 'dark' in label else (60,60,60),font=f(FR,12))
    rows.append(band)
W3=max(r.width for r in rows); H3=sum(r.height for r in rows)+40
dockimg=Image.new('RGB',(W3,H3),'white'); y=0
for r in rows: dockimg.paste(r,(0,y)); y+=r.height
dockimg.save(f'{OUT}/png/proof-dock.png'); print('dock',dockimg.size)
