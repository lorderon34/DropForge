"""Small interface icons drawn at double resolution for the desktop shell."""

from PIL import Image, ImageDraw, ImageTk


def icon(master, name, color, size=20):
    image = Image.new("RGBA", (72, 72))
    draw = ImageDraw.Draw(image)

    def coords(points):
        return tuple(round(n * 3) for n in points)

    def line(*points):
        draw.line(coords(points), fill=color, width=5, joint="curve")

    def circle(*points):
        draw.ellipse(coords(points), outline=color, width=5)

    def rect(*points):
        draw.rounded_rectangle(coords(points), radius=5, outline=color, width=5)

    if name == "home":
        line(2, 11, 12, 3, 22, 11)
        line(5, 9, 5, 21, 10, 21, 10, 15, 14, 15, 14, 21, 19, 21, 19, 9)
    elif name == "layers":
        line(2, 8, 12, 3, 22, 8, 12, 13, 2, 8)
        line(2, 12, 12, 17, 22, 12)
        line(2, 16, 12, 21, 22, 16)
    elif name == "box":
        rect(4, 7, 20, 21)
        rect(3, 4, 21, 9)
        line(10, 12, 14, 12)
    elif name == "user":
        circle(8, 3, 16, 11)
        draw.arc(coords((3, 13, 21, 28)), 180, 360, fill=color, width=5)
        line(3, 21, 21, 21)
    elif name == "settings":
        for x, y in ((7, 7), (16, 12), (10, 18)):
            line(3, y, x - 2, y)
            line(x + 2, y, 21, y)
            circle(x - 2, y - 2, x + 2, y + 2)
    elif name == "clock":
        circle(2, 2, 22, 22)
        line(12, 5, 12, 12, 17, 15)
    elif name == "pulse":
        line(2, 13, 7, 13, 10, 5, 14, 20, 17, 11, 22, 11)
    elif name == "monitor":
        rect(2, 3, 22, 17)
        line(12, 17, 12, 21)
        line(7, 21, 17, 21)
    elif name == "help":
        circle(2, 2, 22, 22)
        draw.arc(coords((8, 6, 16, 13)), 170, 445, fill=color, width=5)
        line(12, 13, 12, 15)
        circle(11, 17, 13, 19)
    elif name == "bell":
        line(
            4,
            17,
            6,
            14,
            6,
            10,
            7,
            7,
            9,
            5,
            12,
            4,
            15,
            5,
            17,
            7,
            18,
            10,
            18,
            14,
            20,
            17,
            4,
            17,
        )
        draw.arc(coords((9, 16, 15, 22)), 0, 180, fill=color, width=5)
    elif name == "gift":
        rect(4, 10, 20, 21)
        rect(2, 7, 22, 11)
        line(12, 7, 12, 21)
        circle(5, 2, 12, 8)
        circle(12, 2, 19, 8)
    elif name == "check":
        circle(2, 2, 22, 22)
        line(6, 12, 10, 16, 18, 8)
    elif name == "calendar":
        rect(3, 5, 21, 21)
        line(3, 10, 21, 10)
        line(8, 2, 8, 7)
        line(16, 2, 16, 7)
        line(8, 15, 11, 18, 16, 12)
    return ImageTk.PhotoImage(
        image.resize((size, size), Image.Resampling.LANCZOS), master=master
    )
