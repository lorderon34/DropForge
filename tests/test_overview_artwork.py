import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from PIL import Image, ImageTk
from dropforge_artwork import ArtTiles, banner, thumbnail
import test_close_behavior

class Campaign(NS):
    __hash__=object.__hash__

class ArtworkTests(unittest.TestCase):
    def test_wide_and_portrait_keep_size_and_blend_into_panel(self):
        for source in (Image.new("RGB",(108,144),"#5086bd"),Image.new("RGB",(330,155),"#be52a8")):
            result=banner(source,(178,140),"#262034")
            self.assertEqual(result.size,(178,140))
            self.assertEqual(result.getpixel((0,10)),(38,32,52,255))
            self.assertNotEqual(result.getpixel((170,50)),result.getpixel((0,50)))
            self.assertEqual(thumbnail(source,(27,27),"#1d1f2d","#323445").size,(27,27))

    def test_tk_and_pillow_photos_work_with_bounded_cache(self):
        root=tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        tile=ArtTiles(root,limit=2)
        legacy=tk.PhotoImage(master=root,width=96,height=128)
        legacy.put("#4575a6",to=(0,0,96,128))
        pil=ImageTk.PhotoImage(master=root,image=Image.new("RGB",(90,120),"#b06b9b"))
        self.assertIsNotNone(tile.get(legacy,"thumb",(27,27),"#1d1f2d"))
        first=tile.get(pil,"banner",(140,130),"#262034")
        self.assertIs(first,tile.get(pil,"banner",(140,130),"#262034"))
        self.assertIsNotNone(tile.get(pil,"thumb",(40,40),"#262034"))
        self.assertEqual(len(tile._images),2)
        self.assertIsNone(tile.get(None,"thumb",(27,27),"#1d1f2d"))

class OverviewArtTests(unittest.TestCase):
    def setUp(self):
        f=test_close_behavior.CloseBehaviorUITest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.gui=f.gui
        self.root=f.root
        self.view=self.gui.overview
        self.root.geometry("1080x720")
        self.root.update()
        self.a=self.campaign("a","Jogo Aurora")
        self.b=self.campaign("b","Jogo Oceano")
        f.twitch.inventory=[self.a,self.b]
        self.red=self.photo("#963e7c")
        self.blue=self.photo("#4a88b8")

    def campaign(self,key,game):
        c=Campaign(id=key,game=NS(name=game),name=f"Campanha {key}",active=True,finished=False,
                   eligible=True,progress=.25,remaining_minutes=60,claimed_drops=0,total_drops=1)
        c.drops=[NS(campaign=c,progress=.25,remaining_minutes=60,can_claim=False,
                    rewards_text=lambda:"Recompensa exemplo")]
        return c

    def photo(self,color):
        return ImageTk.PhotoImage(master=self.root,image=Image.new("RGB",(108,144),color))

    def test_drop_events_update_banner_and_thumbnail_without_manual_refresh(self):
        self.gui.inv._campaigns={self.a:{"art":self.red},self.b:{"art":self.blue}}
        self.gui.display_drop(self.a.drops[0],countdown=False)
        self.root.update()
        last=self.view._hero_photo
        self.assertIsNotNone(last)
        self.assertEqual(self.view.hero_game.cget("text"),self.a.game.name)
        self.assertIsNotNone(self.view.hero_thumb.art_image)
        self.assertIsNotNone(self.view._row_thumbs[1].art_image)
        self.gui.display_drop(self.b.drops[0],countdown=False)
        self.root.update()
        self.assertEqual(self.view.hero_game.cget("text"),self.b.game.name)
        self.assertIs(self.view._hero_source,self.blue)
        self.assertIsNot(self.view._hero_photo,last)
        self.assertEqual(self.view.hero_label.cget("text"),"CAMPANHA ACOMPANHADA")
        # Clearing the tracked reward leaves an explicitly labeled suggestion.
        self.gui.clear_drop()
        self.root.update()
        self.assertEqual(self.view.hero_label.cget("text"),"CAMPANHA SUGERIDA")

    def test_missing_and_late_art_never_keep_the_previous_campaign_cover(self):
        self.gui.inv._campaigns={self.a:{"art":self.red},self.b:{}}
        self.gui.display_drop(self.a.drops[0],countdown=False)
        self.root.update()
        self.assertIsNotNone(self.view._hero_photo)
        self.gui.display_drop(self.b.drops[0],countdown=False)
        self.root.update()
        self.assertIsNone(self.view._hero_photo)
        self.assertFalse(self.view.hero_thumb.winfo_ismapped())
        self.assertEqual(self.view._row_thumbs[1].cget("text"),"J")
        self.gui.inv._campaigns[self.b]={"art":self.blue}
        self.gui.schedule_catalog_refresh()
        self.root.update()
        self.assertIsNotNone(self.view._hero_photo)
        self.assertTrue(self.view.hero_thumb.winfo_ismapped())
        old=self.view._hero_photo
        self.gui.apply_theme(False)
        self.root.update()
        self.assertIsNot(self.view._hero_photo,old)

    def test_keeps_cache_art_when_same_campaign_is_reloaded_under_new_instance(self):
        same=self.campaign("b",self.b.game.name)
        self.gui.inv._campaigns={self.a:{"art":self.red},same:{"art":self.blue}}
        self.gui.display_drop(self.b.drops[0],countdown=False)
        self.root.update()
        self.assertIs(self.view._hero_source,self.blue)
        self.assertIsNotNone(self.view._hero_photo)
