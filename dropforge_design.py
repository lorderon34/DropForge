"""Shared native Fluent-inspired design tokens and navigation glyphs."""

from __future__ import annotations

from tkinter import font
from PIL import Image, ImageDraw
from PIL.ImageTk import PhotoImage

NIGHT = dict(bg="#13141F",nav="#10111B",card="#1D1F2D",edge="#323445",
             purple="#7C3AED",violet="#A855F7",link="#CCA5FF",
             fg="#F5F5FA",muted="#A1A1B5",green="#34D399",red="#EF4444",yellow="#FBBF24",
             field="#171925",track="#36384A",focus="#D4BCFF",hover="#292B3D")
DAY = dict(bg="#F6F4FA",nav="#EEEAF5",card="#FFFFFF",edge="#DCD5E8",
           purple="#6D28D9",violet="#7C3AED",link="#542898",
           fg="#241C32",muted="#564D64",green="#176749",red="#A02129",yellow="#754709",
           field="#FFFFFF",track="#DED6E9",focus="#5C2AA1",hover="#EEE5FA")

GLYPHS = {
    "home": (((3,11),(12,4),(21,11)),((6,10),(6,20),(10,20),(10,15),(14,15),(14,20),(18,20),(18,10))),
    "campaigns": (((12,4),(21,8),(12,12),(3,8),(12,4)),((4,12),(12,16),(20,12)),((4,16),(12,20),(20,16))),
    "inventory": (((4,8),(20,8),(20,20),(4,20),(4,8)),((4,8),(7,4),(17,4),(20,8)),((9,12),(15,12))),
    "games": (((5,16),(7,8),(17,8),(20,16),(18,18),(14,15),(10,15),(6,18),(5,16)),((8,12),(12,12)),((10,10),(10,14)),((16,11),(16,12)),((17,13),(18,13))),
    "projects": (((3,8),(3,20),(21,20),(21,8),(13,8),(10,5),(3,5),(3,8)),),
    "monitor": (((3,13),(7,13),(9,7),(13,18),(16,10),(18,13),(21,13)),),
    "account": (((12,12),(9,11),(8,8),(10,5),(14,5),(16,8),(15,11),(12,12)),((5,20),(5,17),(8,14),(16,14),(19,17),(19,20),(5,20))),
    "history": (((5,9),(4,13),(6,18),(11,21),(16,20),(20,16),(20,10),(16,6),(10,5),(5,9)),((4,5),(4,10),(9,10)),((12,8),(12,13),(16,15))),
    "agenda": (((4,7),(20,7),(20,21),(4,21),(4,7)),((8,4),(8,10)),((16,4),(16,10)),((4,12),(20,12))),
    "diagnostics": (((12,4),(20,7),(20,14),(18,18),(12,21),(6,18),(4,14),(4,7),(12,4)),((8,12),(11,15),(16,9))),
    "settings": (((12,4),(15,4),(16,7),(19,7),(21,10),(19,12),(20,15),(18,18),(15,18),(14,21),(10,21),(9,18),(6,18),(4,15),(5,12),(3,10),(5,7),(8,7),(9,4),(12,4)),((12,9),(15,11),(14,15),(10,15),(9,11),(12,9))),
    "help": (((9,9),(10,6),(14,6),(16,8),(15,11),(12,13),(12,15)),((12,19),(12,20))),
}

def navigation_icon(master, key, color):
    scale = 3
    image = Image.new("RGBA", (24*scale,24*scale))
    draw = ImageDraw.Draw(image)
    for path in GLYPHS.get(key, ()):
        draw.line([(x*scale,y*scale) for x,y in path], fill=color, width=5, joint="curve")
    return PhotoImage(master=master, image=image.resize((19,19),Image.Resampling.LANCZOS))

def suite_locale(pt, en):
    from translate import _
    return pt if _.current in ("Português","Português (Brasil)") else en

def _element(style, name, template):
    if name not in style.element_names():
        style.element_create(name, "from", "clam", template)

def _surface_image(master, fill, edge, radius=8):
    scale=3
    tile=Image.new("RGBA",(32*scale,24*scale))
    draw=ImageDraw.Draw(tile)
    draw.rounded_rectangle((1,1,32*scale-2,24*scale-2),radius=radius*scale,
                           fill=fill,outline=edge,width=scale)
    return PhotoImage(master=master,image=tile.resize((32,24),Image.Resampling.LANCZOS))


def _surface_element(style, owner, key, fill, edge, states=()):
    """Tk draws a nine-slice image; widget remains a native keyboard target."""
    dark_suffix="Dark" if getattr(owner,"_suite_dark",True) else "Light"
    name=f"Suite.{key}{dark_suffix}.border"
    cache=getattr(owner,"_suite_images",None)
    if cache is None:
        owner._suite_images=cache={}
    cachekey=(style.theme_use(),name)
    if cachekey not in cache:
        images=[_surface_image(owner._root,fill,edge)]
        spec=[images[0]]
        for state,statefill,stateedge in states:
            image=_surface_image(owner._root,statefill,stateedge)
            images.append(image)
            spec.append((state,image))
        style.element_create(name,"image",*spec,border=(9,9,9,9),padding=(1,1,1,1),sticky="nswe")
        cache[cachekey]=images
    return name

def configure_suite(style, dark, owner):
    """Set one palette after every native ttk theme switch."""
    p=NIGHT if dark else DAY
    owner._suite_dark=dark
    fonts=getattr(owner,"_suite_fonts",{})
    if not fonts:
        families=set(font.families(owner._root))
        family=next((f for f in ("Segoe UI Variable Text","Segoe UI","TkDefaultFont") if f in families),"TkDefaultFont")
        base=font.nametofont("TkDefaultFont").copy()
        if family!="TkDefaultFont":
            base.configure(family=family)
        for key,size,weight in (("title",24,"bold"),("subtitle",10,"normal"),
               ("heading",12,"bold"),("text",10,"normal"),("small",9,"normal"),
               ("nav",10,"normal"),("metric",17,"bold")):
            fonts[key]=base.copy()
            fonts[key].configure(size=size,weight=weight)
        owner._suite_fonts=fonts

    for name,key in (("Suite","bg"),("SuiteNav","nav"),("SuiteCard","card"),("SuiteTop","nav")):
        style.configure(f"{name}.TFrame",background=p[key])
    for name,face,fg,bg in (
       ("Title","title","fg","bg"),("Sub","subtitle","muted","bg"),
       ("CardTitle","heading","fg","card"),("CardText","text","fg","card"),
       ("Muted","small","muted","card"),("Good","small","green","card"),
       ("Warn","small","yellow","card"),("Error","small","red","card"),
       ("TopText","text","fg","nav"),("TopSub","small","muted","nav"),
       ("NavText","small","muted","nav"),("NavGood","small","green","nav"),
       ("Metric","metric","fg","card"),
    ):
        style.configure(f"Suite{name}.TLabel",background=p[bg],foreground=p[fg],font=fonts[face])

    card_element=_surface_element(style,owner,"Card",p["card"],p["edge"])
    for name in ("SuiteCard.TFrame","SettingsCard.TFrame","Card.TFrame"):
        style.layout(name,[(card_element,{"sticky":"nswe"})])
    button_styles=(
        ("Suite.TButton","card","fg","edge","hover",(11,6),"center"),
        ("SuitePrimary.TButton","purple","white","purple","violet",(12,6),"center"),
        ("SuiteDanger.TButton","card","red","edge","hover",(11,6),"center"),
        ("SuiteFilter.TButton","card","muted","edge","hover",(10,5),"center"),
        ("SuiteFilterActive.TButton","purple","white","purple","violet",(10,5),"center"),
        ("SuiteNav.TButton","nav","muted","nav","hover",(9,4),"w"),
        ("SuiteNavActive.TButton","purple","white","purple","violet",(9,4),"w"),
    )
    for name,bg,fg,edge,hover,pad,anchor in button_styles:
        color=p.get(fg,"#FFFFFF")
        tile=_surface_element(style,owner,name.split(".")[0],p[bg],p[edge],(
            ("disabled",p["card"],p["edge"]),
            ("focus",p[bg],p["focus"]),
            ("pressed",p[hover],p[edge]),
            ("active",p[hover],p[edge]),
        ))
        style.layout(name,[(tile,{"sticky":"nswe","children":[
            ("Button.padding",{"sticky":"nswe","children":[("Button.label",{"sticky":"nswe"})]}),
        ]})])
        style.configure(name,background=p[bg],foreground=color,bordercolor=p[edge],
                        lightcolor=p[edge],darkcolor=p[edge],focuscolor=p["focus"],
                        anchor=anchor,padding=pad,font=fonts["nav" if anchor=="w" else "text"])
        style.map(name,background=[("disabled",p["card"]),("active",p[hover])],
                  foreground=[("disabled",p["muted"]),("!disabled",color)])

    _element(style,"Suite.Horizontal.Progressbar.trough","Horizontal.Progressbar.trough")
    _element(style,"Suite.Horizontal.Progressbar.pbar","Horizontal.Progressbar.pbar")
    style.layout("Suite.Horizontal.TProgressbar",[
        ("Suite.Horizontal.Progressbar.trough",{"sticky":"nswe","children":[
            ("Suite.Horizontal.Progressbar.pbar",{"side":"left","sticky":"ns"}),
        ]}),
    ])
    style.configure("Suite.Horizontal.TProgressbar",background=p["violet"],troughcolor=p["track"],
                    bordercolor=p["track"],lightcolor=p["violet"],darkcolor=p["violet"],thickness=8)
    style.configure("Suite.Treeview",background=p["card"],fieldbackground=p["card"],
                    foreground=p["fg"],bordercolor=p["edge"],rowheight=35,font=fonts["text"])
    style.configure("Suite.Treeview.Heading",background=p["field"],foreground=p["fg"],
                    relief="flat",padding=(8,7),font=fonts["small"])
    style.map("Suite.Treeview",background=[("selected",p["purple"])],
              foreground=[("selected","#FFFFFF")])
    return p
