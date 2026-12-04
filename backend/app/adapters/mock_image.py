import hashlib
import io
from PIL import Image, ImageDraw


def render_sample(size, seed):
    w,h=map(int,size.split('x')); colors=hashlib.sha256(seed.encode()).digest()
    im=Image.new('RGB',(w,h),(235,240,234)); pen=ImageDraw.Draw(im)
    for i in range(4):
        x=w*colors[i]//255; y=h*colors[i+4]//255; r=min(w,h)//(i+2)
        pen.ellipse((x-r,y-r,x+r,y+r),fill=tuple(colors[8+3*i:11+3*i]))
    pen.rectangle((0,h-42,w,h),fill=(28,54,49)); pen.text((12,h-33),'BAOTUO   /   MOCK SAMPLE',fill='white',font_size=16)
    out=io.BytesIO(); im.save(out,'PNG'); return out.getvalue()
