"""Drishti Peak mark - geometry and build helpers."""
import math, os, subprocess, tempfile

INK="#151B2B"; CREAM="#FBF1DE"; MAR="#E9A13B"
OUT="/downloads/drishti-peak"

# master geometry, 100-unit box. ink bbox x 10..96, y 8..90
BIG=[(46,8),(57,8),(84,90),(10,90)]
SMALL=[(70,42),(81,42),(96,90),(54,90)]
BBOX=(10,8,96,90)

def _poly(pts):
    d=f"M {pts[0][0]:.2f} {pts[0][1]:.2f} "+" ".join(f"L {p[0]:.2f} {p[1]:.2f}" for p in pts[1:])
    return d+" Z"

def peak_master():
    return _poly(BIG)+" "+_poly(SMALL)

def peak_grid(N, margin=0.085):
    """Peak drawn for an N-unit grid: vertices mapped from the master bbox and snapped to integers."""
    m=margin*N; bw=N-2*m; bh=N-2*m
    x0,y0,x1,y1=BBOX; sx=bw/(x1-x0); sy=bh/(y1-y0)
    def mp(pts):
        return [(round((x-x0)*sx+m), round((y-y0)*sy+m)) for x,y in pts]
    return _poly(mp(BIG))+" "+_poly(mp(SMALL))

def peak_path_for(N):
    return peak_grid(N) if N<=48 else peak_master()

def svg_mark(N, fg=INK, bg=None, box=100, fill=0.86):
    """Mark only. If box==N the path is in N units already."""
    path = peak_grid(N, 0.0) if box==N else peak_master()
    s = N*fill/box; tx=(N-box*s)/2
    r = f'<rect width="{N}" height="{N}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{N}" height="{N}" viewBox="0 0 {N} {N}">'
            f'{r}<g transform="translate({tx:.3f},{tx:.3f}) scale({s:.6f})"><path d="{path}" fill="{fg}"/></g></svg>')

def svg_tile(N, ground, fg, rx_ratio=0.215, fill=0.68, square=False):
    """App-icon tile: rounded (or square) ground with the mark, drawn for the grid at small sizes."""
    if N<=48:
        path=peak_grid(N, 0.0)
        m=N*(1-fill)/2
        body=f'<g transform="translate({m:.2f},{m:.2f}) scale({fill:.4f})"><path d="{path}" fill="{fg}"/></g>'
        r=f'<rect width="{N}" height="{N}" fill="{ground}"/>'
        if not square:
            r=f'<rect width="{N}" height="{N}" rx="{rx_ratio*N:.2f}" fill="{ground}"/>'
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{N}" height="{N}" viewBox="0 0 {N} {N}">'
                f'{r}{body}</svg>')
    m=N*(1-fill)/2; s=N*fill/100.0
    r=f'<rect width="{N}" height="{N}" fill="{ground}"/>' if square else \
      f'<rect width="{N}" height="{N}" rx="{rx_ratio*N:.2f}" fill="{ground}"/>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{N}" height="{N}" viewBox="0 0 {N} {N}">'
            f'{r}<g transform="translate({m:.2f},{m:.2f}) scale({s:.6f})"><path d="{peak_master()}" fill="{fg}"/></g></svg>')

def render(svg, out, px, bg=None):
    d=tempfile.mkdtemp(); sp=os.path.join(d,"a.svg")
    open(sp,"w").write(svg)
    cmd=["magick","-background","none","-density","600",sp,"-resize",f"{px}x{px}"]
    if bg: cmd += ["-background",bg,"-alpha","remove","-alpha","off"]
    cmd.append(out)
    subprocess.run(cmd,check=True,capture_output=True)
    return out
