"""Original print ornaments, drawn locally at cover or masthead proportions."""
from functools import lru_cache
from io import BytesIO
from math import cos, pi, sin
from random import Random
from PIL import Image, ImageDraw, ImageColor


def mix(a,b,t):
    return tuple(round(x+(y-x)*t) for x,y in zip(ImageColor.getrgb(a),ImageColor.getrgb(b)))


def grove(draw,w,h,rng):
    for y in range(h):
        draw.line((0,y,w,y), mix("#BBCFC2","#FFE9BF",min(1,y/h*1.65)))
    x, y, radius = .63*w, .36*h, min(.19*w,.235*h)
    draw.ellipse((x-radius,y-radius,x+radius,y+radius),"#F6B460")
    for i in range(5):
        bx,by = .26*w + i*.035*w, (.22 - .042*sin(i*1.9))*h
        s = min(w,h)*(.016+i*.0015)
        draw.line([(bx-s,by-s*.32),(bx-s*.4,by-s*.21),(bx,by+s*.22),
                   (bx+s*.38,by-s*.22),(bx+s,by-s*.42)],"#224F47",max(2,int(s*.11)))
    for i,color in enumerate(["#B2BA9B","#89A797","#548878","#326F63","#15534B","#0C3936"]):
        ridge = []
        for index in range(901):
            f=index/900
            z=.42+i*.093+.09*sin(5*f+i*1.9)+.048*sin(13*f+i)+.02*sin(28*f+1.3*i)
            z+=sum(.006*sin(f*k+k*i) for k in (53,71,113,186))
            ridge.append((round(w*f),round(z*h)))
        draw.polygon(ridge+[(w,h),(0,h)],color)
        if i < 3:
            continue
        for _ in range(230):
            px, base=rng.choice(ridge)
            size=rng.uniform(.012,.029)*h*(i-2)**1.9
            if i==5 and px < w*.24:
                size*=1.8
            size=min(size,.53*h)
            for j in range(6):
                tip=base-size*(1-j*.13)
                spread=size*(.04+.022*j)
                draw.polygon([(px,tip),(px+spread,tip+size*.35),(px,tip+size*.31),
                              (px-spread,tip+size*.35)],color)


def atelier(draw,w,h,rng):
    draw.rectangle((0,0,w,h),"#431529")
    s=min(w,h)
    cx,cy=w*.54,h*.5
    # Engraved rosette with two displaced sets of ruled petals.
    centers=[(cx,cy,.55*s,0)]
    if w>h:
        centers.extend([(cx-1.32*h,.79*h,.64*s,.55),(cx+1.3*h,.15*h,.73*s,-.35)])
    else:
        for j in range(4):
            gap=.038*s+j*.037*s
            draw.rounded_rectangle((gap,gap,w-gap,h-gap),radius=w/2-gap,outline="#955042",width=2)
    for x,y,r,phase in centers:
        for i in range(91):
            t=i/90
            points=[]
            for j in range(541):
                angle=j*pi/270
                width=r*(.1+.86*t)*(.80+.16*cos(8*angle+phase)+.04*sin(3*angle))
                theta=angle+t*.82+phase
                points.append((x+width*cos(theta),y+width*sin(theta)))
            color=mix("#9B414D","#FFE1A6",.49+.46*cos(t*14))
            draw.line(points,color,max(2,int(s*.00165)))
        for radius in (.055,.077):
            a=r*radius
            draw.ellipse((x-a,y-a,x+a,y+a),outline="#EFC584",width=3)


def bauhaus(draw,w,h,rng):
    draw.rectangle((0,0,w,h),"#FAEFD7")
    columns,rows=(8,2) if w>h else (2,3)
    paper,ink,blue,red,gold="#FAEFD7","#191F25","#214DAA","#E34625","#F5B630"
    for j in range(rows):
        for i in range(columns):
            x,y=w*i/columns,h*j/rows
            a,b=w/columns,h/rows
            box=(x,y,x+a,y+b)
            k=(i+j*columns)%8
            if k==0:
                draw.rectangle(box,blue)
                draw.pieslice((x-a,y,x+a,y+2*b),270,360,paper)
            elif k==1:
                draw.rectangle(box,ink)
                draw.ellipse(box,red)
            elif k in (2,6):
                for n in range(16):
                    f=1-n/16
                    draw.pieslice((x+a-a*f,y-b*f,x+a+a*f,y+b*f),90,180,ink if n%2==0 else paper)
            elif k==3:
                draw.rectangle(box,gold)
                draw.polygon([(x,y),(x+a,y),(x,y+b)],blue)
            elif k==4:
                draw.rectangle(box,red)
                for n in range(3):
                    l=x+n*a/3
                    draw.pieslice((l-a/3,y,l+a/3,y+b),270,90,ink)
            elif k==5:
                draw.rectangle(box,blue)
                draw.polygon([(x,y),(x+a,y+b),(x,y+b)],paper)
            else:
                draw.rectangle(box,ink)
                draw.ellipse((x+.18*a,y+.18*b,x+.82*a,y+.82*b),gold)


def blueprint(draw,w,h,rng):
    draw.rectangle((0,0,w,h),"#11355C")
    s=min(w,h)
    tick=round(s/22)
    for x in range(0,w,tick):
        for y in range(0,h,tick):
            draw.ellipse((x-1.6,y-1.6,x+1.6,y+1.6),"#417096")
    cx,cy=w*.50,h*.5
    scale=s*.47
    def pos(x,y,z):
        return cx+scale*.86*(x-y),cy+scale*(.48*(x+y)-z)
    for i in range(-6,7):
        t=i*.25
        for path in ((pos(-6,t,0),pos(6,t,0)),(pos(t,-6,0),pos(t,6,0))):
            draw.line(path,"#245078",2)
    for x,y in ((-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5)):
        draw.line((pos(x,y,-3),pos(x,y,3)),"#658CAF",2)
    for start,end in ((-.73,-.59),(-.31,-.18),(.12,.28),(.55,.69)):
        def panel(z):
            return [pos(x,y,z) for x,y in ((-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5))]
        top,lower=panel(end),panel(start)
        for idx,shade in ((1,"#1F5487"),(2,"#417CB1")):
            corners=[top[idx],top[idx+1],lower[idx+1],lower[idx]]
            draw.polygon(corners,shade)
            draw.line(corners+[corners[0]],"#B3DFEE",3)
        draw.polygon(top,"#357A9A" if end<.5 else "#73D0CA")
        draw.line(top+[top[0]],"#D6F7F7",3)
        for i in range(-4,5):
            draw.line((pos(-.5,i*.1,end),pos(.5,i*.1,end)),"#B4DEE6",2)
    for i in (-1,1):
        x,y=cx+i*.32*s,cy+i*.47*s
        draw.line((x-14,y,x+14,y),"#8EE4D5",3)
        draw.line((x,y-14,x,y+14),"#8EE4D5",3)


def tide(draw,w,h,rng):
    draw.rectangle((0,0,w,h),"#102944")
    for layer,(a,b) in enumerate([("#163952","#326F94"),("#157174","#7DDCC8"),("#196775","#C4F1E3")]):
        for i in range(92):
            t=i/91
            def wave(x):
                return .42+.10*layer+.20*sin(4.85*x+1.1*layer+2.9*t)+.18*cos(3*x-2*t)+.28*(t-.5)
            draw.line([(x,wave(x/w)*h) for x in range(0,w+5,5)],mix(a,b,t),max(2,w//1000))


def prism(w,h):
    import numpy as np
    y,x=np.mgrid[0:h,0:w].astype(np.float32)
    x,y=x/w,y/h
    base=np.zeros((h,w,3),dtype=np.float32)
    base[:]=[17,12,47]
    def glow(z,color):
        for i,v in enumerate(color):
            base[:,:,i]+=v*z
    glow(np.exp(-5*((x-.2)**2+(y-.53)**2)),(39,9,96))
    for i in range(3):
        u=x+.33*y
        v=y-.16*i+.30*np.sin(4.8*u-.9*i)+.32*x-.23
        a=np.exp(-abs(v)*9)
        b=np.exp(-abs(v)*100)
        t=np.clip((np.cos(u*6+i)+1)*.5,0,1)
        mask=np.where(v>0,1.,.3)
        glow((a*t*mask),(48,137,179))
        glow((a*(1-t)*mask),(117,46,162))
        glow(b,(107,109,85))
        glow(.22*mask*a*(.5+.5*np.sin(390*v+5*y)),(30,85,120))
    return Image.fromarray(np.clip(base,0,255).astype('uint8'))


@lru_cache(maxsize=16)
def ornament(style, banner=False):
    """A reproducible cover panel or a wide banner. No web fonts or remote assets."""
    import numpy as np
    w,h=(1950,510) if banner else (1100,1500)
    if style=="prism":
        page=prism(w,h)
    else:
        page=Image.new("RGB",(w*2,h*2))
        painter={"grove":grove,"atelier":atelier,"bauhaus":bauhaus,"blueprint":blueprint,"tide":tide}[style]
        painter(ImageDraw.Draw(page),w*2,h*2,Random(23))
        page=page.resize((w,h),Image.Resampling.LANCZOS)
    grain=np.random.default_rng(31).normal(0,3.7 if style=="grove" else 1.6,(h,w,1)).astype("int16")
    pixels=np.clip(np.asarray(page).astype("int16")+grain,0,255).astype("uint8")
    result=BytesIO()
    Image.fromarray(pixels).save(result,format="JPEG",quality=93,subsampling=0)
    return result.getvalue()
