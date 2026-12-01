"""Light desktop theme, raster icons and tooltips for the Tk interface."""

from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

COLORS = {
    "background": "#f3f5f8", "surface": "#ffffff", "text": "#202a35", "muted": "#7b8795",
    "border": "#e1e6ec", "accent": "#2469df", "accent_hover": "#1857c4",
    "selection": "#eaf1fe", "stripe": "#fafbfd", "success": "#21866b", "error": "#c84b60",
}


def apply_theme(root):
    scale = max(1, root.winfo_fpixels("1i") / 96)
    px = lambda value: round(value * scale)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Microsoft YaHei UI", 10), background=COLORS["background"], foreground=COLORS["text"])
    style.configure("TFrame", background=COLORS["background"])
    style.configure("Surface.TFrame", background=COLORS["surface"])
    style.configure("TLabel", background=COLORS["background"])
    style.configure("Surface.TLabel", background=COLORS["surface"])
    style.configure("Muted.TLabel", foreground=COLORS["muted"])
    style.configure("SurfaceMuted.TLabel", background=COLORS["surface"], foreground=COLORS["muted"])
    style.configure("Meta.TLabel", background=COLORS["surface"], foreground=COLORS["muted"], font=("Microsoft YaHei UI", 9))
    style.configure("TSeparator", background=COLORS["border"])
    style.layout("TButton", [("Button.border", {"sticky": "nswe", "children": [("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
    style.configure("TButton", padding=(px(14), px(10)), background=COLORS["surface"], foreground=COLORS["text"], borderwidth=1, relief="flat", bordercolor=COLORS["border"], lightcolor=COLORS["surface"], darkcolor=COLORS["surface"], anchor="center")
    style.map("TButton", background=[("disabled", "#f5f6f8"), ("active", "#edf1f6")], foreground=[("disabled", "#acb4bf")], bordercolor=[("focus", "#9dbcf2")])
    for name in ("Accent.TButton", "Download.TButton"):
        style.configure(name, background=COLORS["accent"], foreground="white", bordercolor=COLORS["accent"], borderwidth=0, padding=(px(20), px(11)), font=("Microsoft YaHei UI", 10, "bold"))
        style.map(name, background=[("disabled", "#e5ebf5"), ("active", COLORS["accent_hover"])], foreground=[("disabled", "#a1aec1"), ("!disabled", "white")], bordercolor=[("!disabled", COLORS["accent"])])
    style.configure("Danger.TButton", background="#c7364b", foreground="white", bordercolor="#c7364b", borderwidth=0, padding=(px(14), px(11)), font=("Microsoft YaHei UI", 10, "bold"))
    style.map("Danger.TButton", background=[("disabled", "#eef1f5"), ("pressed", "#982338"), ("active", "#b12b3f")], foreground=[("disabled", "#7b8795"), ("!disabled", "white")], bordercolor=[("!disabled", "#c7364b")])
    root._theme_images = []
    for color in (COLORS["accent"], COLORS["accent_hover"], "#154dae", "#e5ebf5"):
        size = px(20)
        image = Image.new("RGB", (size * 4, size * 4), COLORS["surface"])
        ImageDraw.Draw(image).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius=px(5) * 4, fill=color)
        root._theme_images.append(ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS)))
    normal, hover, pressed, disabled = root._theme_images
    style.element_create("Primary.surface", "image", normal, ("disabled", disabled), ("pressed", pressed), ("active", hover), border=px(6), padding=0, sticky="nswe")
    for name in ("Accent.TButton", "Download.TButton"):
        style.layout(name, [("Primary.surface", {"sticky": "nswe", "children": [("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
    style.configure("Ghost.TButton", background=COLORS["background"], foreground="#667382", borderwidth=0, padding=(px(10), px(7)))
    style.map("Ghost.TButton", background=[("active", "#e8ecf2"), ("disabled", COLORS["background"])])
    style.configure("SurfaceGhost.TButton", background=COLORS["surface"], foreground="#667382", borderwidth=0, padding=(px(10), px(7)))
    style.map("SurfaceGhost.TButton", background=[("active", "#f1f4f8"), ("disabled", COLORS["surface"])])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, padding=(px(12), px(10)), fieldbackground=COLORS["surface"], background=COLORS["surface"], bordercolor=COLORS["border"], lightcolor=COLORS["surface"], darkcolor=COLORS["surface"], borderwidth=1, relief="flat", arrowsize=px(12), arrowcolor="#748292", selectbackground=COLORS["accent"], selectforeground="white")
        style.map(name, fieldbackground=[("disabled", "#f6f7f9"), ("readonly", COLORS["surface"])], bordercolor=[("focus", "#8ab0ed"), ("!focus", COLORS["border"])], lightcolor=[("focus", "#8ab0ed")], darkcolor=[("focus", "#8ab0ed")], foreground=[("disabled", "#a2acb8")])
    style.configure("Path.TEntry", padding=(px(12), px(9)), foreground="#637080")
    style.configure("Treeview", rowheight=px(32), background=COLORS["surface"], fieldbackground=COLORS["surface"], foreground=COLORS["text"], borderwidth=0, relief="flat", font=("Microsoft YaHei UI", 11))
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [("Treeitem.image", {"sticky": ""})]})])
    style.configure("Treeview.Heading", background="#eef1f5", foreground="#798593", bordercolor="#eef1f5", lightcolor="#eef1f5", darkcolor="#eef1f5", padding=(0, px(8)), borderwidth=0, relief="flat", font=("Microsoft YaHei UI", 9))
    style.map("Treeview.Heading", background=[("active", "#e9edf3")], relief=[("active", "flat")])
    style.map("Treeview", background=[("selected", "#dfeaff")], foreground=[("selected", "#1e4e9c")])
    for orientation in ("Vertical", "Horizontal"):
        style.layout(f"{orientation}.TScrollbar", [(f"{orientation}.Scrollbar.trough", {"sticky": "nswe", "children": [(f"{orientation}.Scrollbar.thumb", {"sticky": "nswe", "expand": 1})]})])
        style.configure(f"{orientation}.TScrollbar", background="#ccd3de", troughcolor=COLORS["surface"], bordercolor=COLORS["surface"], lightcolor="#ccd3de", darkcolor="#ccd3de", borderwidth=0, arrowsize=px(8), gripcount=0, relief="flat")
        style.map(f"{orientation}.TScrollbar", background=[("active", "#aeb9c9")])
    style.configure("TProgressbar", background=COLORS["accent"], troughcolor="#edf1f7", borderwidth=0, thickness=px(3), lightcolor=COLORS["accent"], darkcolor=COLORS["accent"])
    style.configure("Horizontal.TProgressbar", background=COLORS["accent"], troughcolor="#edf1f7", bordercolor="#edf1f7", borderwidth=0, thickness=px(3), lightcolor=COLORS["accent"], darkcolor=COLORS["accent"])
    root.option_add("*TCombobox*Listbox.font", ("Microsoft YaHei UI", 10))
    root.option_add("*TCombobox*Listbox.background", "#ffffff")
    root.option_add("*TCombobox*Listbox.selectBackground", "#e8f0ff")
    root.option_add("*TCombobox*Listbox.selectForeground", "#235fc3")
    return scale


class Icons:
    def __init__(self, assets, scale):
        self.assets, self.scale, self.images = Path(assets), scale, {}

    def get(self, name, color="muted", size=18):
        key = (name, color, size)
        if key not in self.images:
            path = self.assets / "ui" / f"{name}-{color}.png"
            dimensions = round(size * self.scale)
            with Image.open(path) as image:
                self.images[key] = ImageTk.PhotoImage(image.convert("RGBA").resize((dimensions, dimensions), Image.Resampling.LANCZOS))
        return self.images[key]

    def brand(self):
        with Image.open(self.assets / "musicdl.png") as image:
            size = round(38 * self.scale)
            self.images["brand"] = ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS))
        return self.images["brand"]


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.pending, self.window = widget, text, None, None
        widget.bind("<Enter>", self.schedule, add=True)
        widget.bind("<Leave>", self.hide, add=True)
        widget.bind("<ButtonPress>", self.hide, add=True)
        widget.bind("<Destroy>", self.hide, add=True)

    def schedule(self, event=None):
        self.hide()
        self.pending = self.widget.after(550, self.show)

    def show(self):
        self.pending = None
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.geometry(f"+{self.widget.winfo_rootx()}+{self.widget.winfo_rooty() + self.widget.winfo_height() + 6}")
        tk.Label(self.window, text=self.text, bg="#25303c", fg="white", font=("Microsoft YaHei UI", 9), padx=10, pady=6).pack()

    def hide(self, event=None):
        if self.pending:
            self.widget.after_cancel(self.pending)
            self.pending = None
        if self.window:
            self.window.destroy()
            self.window = None
