"""Local visual treatment of game art already available in the Tk image cache."""

from collections import OrderedDict
import tkinter as tk

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps, ImageTk


def _rgba(color):
    return (*ImageColor.getrgb(color),255)


def banner(source, size, surface):
    """Fill the artwork area while keeping portrait covers legible and unstretched."""
    w,h=size
    tint = Image.new("RGBA",size,_rgba(surface))
    src=source.convert("RGBA")
    # For wide art use the original crop; for a vertical cover use it as a
    # reflected color field, then put the original proportions back on top.
    wide=src.width*2>=src.height*3
    backdrop=ImageOps.fit(src,size,Image.Resampling.BICUBIC,centering=(0.55,0.36))
    if not wide:
        backdrop=backdrop.filter(ImageFilter.GaussianBlur(max(4,w//18)))
    mask=Image.new("L",(w,1))
    mask.putdata([round(255*(0.88 if wide else 0.50)*min(1,(x/max(1,w-1))*1.25)**1.8) for x in range(w)])
    # Preserve transparent source regions without bringing in black bars.
    layer=Image.alpha_composite(tint,backdrop)
    result=Image.composite(layer,tint,mask.resize(size))
    if not wide:
        cover=ImageOps.contain(src,(max(1,round(w*.57)),max(1,h-12)),Image.Resampling.LANCZOS)
        x=max(0,w-cover.width-10)
        y=(h-cover.height)//2
        shadow=Image.new("RGBA",size)
        ImageDraw.Draw(shadow).rounded_rectangle(
            (x-2,y-2,x+cover.width+1,y+cover.height+2),radius=6,fill=(8,5,16,115))
        result=Image.alpha_composite(result,shadow)
        result.alpha_composite(cover,(x,y))
    return result


def thumbnail(source, size, surface, border):
    """Fit the full artwork inside a rounded tile without treating it as a logo."""
    w,h=size
    result=Image.new("RGBA",size,_rgba(surface))
    fg=ImageOps.contain(source.convert("RGBA"),(max(1,w-4),max(1,h-4)),Image.Resampling.LANCZOS)
    result.alpha_composite(fg,((w-fg.width)//2,(h-fg.height)//2))
    ImageDraw.Draw(result).rounded_rectangle((0,0,w-1,h-1),radius=6,outline=_rgba(border))
    return result


class ArtTiles:
    """Bounded UI-only image variants. Does not read disk or fetch URLs."""

    def __init__(self, master, limit=16):
        self.master=master
        self.limit=limit
        self._images=OrderedDict()

    def get(self, photo, kind, size, surface, border=None):
        if photo is None or min(size)<2:
            return None
        key=(str(photo),kind,size,surface,border)
        if key not in self._images:
            try:
                if min(photo.width(),photo.height()) < 8:
                    return None
                raw=ImageTk.getimage(photo)
                output=(banner(raw,size,surface) if kind=="banner"
                        else thumbnail(raw,size,surface,border or surface))
                self._images[key]=ImageTk.PhotoImage(master=self.master,image=output)
            except (tk.TclError,AttributeError,OSError,ValueError):
                # A source cache can be cleared between a render and a refresh.
                return None
            if len(self._images)>self.limit:
                self._images.popitem(last=False)
        self._images.move_to_end(key)
        return self._images[key]
