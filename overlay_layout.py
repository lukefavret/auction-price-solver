"""Fixed window geometry and bounded, scrollable Tk content."""
import tkinter as tk
from tkinter import ttk


def dimensions(settings, default, screen):
    saved = settings.get('window_size')
    if (not isinstance(saved, (list, tuple)) or len(saved) != 2 or
            any(type(value) is not int or value <= 0 for value in saved)):
        saved = default
    return tuple(max(minimum, min(value, available - 40))
                 for value, available, minimum in zip(saved, screen, (460, 430)))


class ScrollRegion(tk.Frame):
    def __init__(self, parent, background, height=None):
        super().__init__(parent, bg=background)
        options = {'height': height} if height else {}
        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0, **options)
        self.scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set, yscrollincrement=18)
        self.scrollbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.content = tk.Frame(self.canvas, bg=background)
        self.item = self.canvas.create_window(0, 0, anchor='nw', window=self.content)
        self.content.bind('<Configure>', self.content_changed)
        self.canvas.bind('<Configure>', self.width_changed)
        self.winfo_toplevel().bind('<MouseWheel>', self.wheel, add='+')

    def content_changed(self, event):
        rect = self.canvas.bbox(self.item)
        if rect:
            self.canvas.configure(scrollregion=rect)

    def width_changed(self, event):
        self.canvas.itemconfigure(self.item, width=event.width)

    def wheel(self, event):
        widget = event.widget
        if isinstance(widget, ttk.Treeview) or isinstance(widget, (tk.Text, tk.Listbox)):
            return
        while widget is not None:
            if widget is self:
                self.canvas.yview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), 'units')
                return 'break'
            widget = widget.master
