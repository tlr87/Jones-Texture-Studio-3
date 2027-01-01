import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from PIL import Image, ImageTk
from mat_format import (Material, RGB565, ARGB1555, read_mat, write_mat,
                        gob_entries, read_entry, cnd_materials, read_cnd_material)
from upscale import upscale
from assets import replace_image, validate_size
from batch_ui import BatchWindow


class Picker(tk.Toplevel):
    def __init__(self, parent, title, items, multi=False):
        super().__init__(parent)
        self.title(title)
        self.geometry("640x480")
        self.transient(parent)
        self.items = sorted(items, key=str.lower)
        self.result = None
        self.multi = multi
        self.query = tk.StringVar()
        ttk.Label(self, text="Filter by name").pack(anchor="w", padx=12, pady=(12, 2))
        entry = ttk.Entry(self, textvariable=self.query)
        entry.pack(fill="x", padx=12)
        self.list = tk.Listbox(self, exportselection=False, selectmode="extended" if multi else "browse")
        self.list.pack(fill="both", expand=True, padx=12, pady=10)
        self.query.trace_add("write", lambda *_: self.refresh())
        self.list.bind("<Double-Button-1>", lambda _: self.choose())
        self.list.bind("<Return>", lambda _: self.choose())
        buttons = ttk.Frame(self)
        buttons.pack(pady=(0, 12))
        if multi:
            ttk.Button(buttons, text="Select all visible",
                       command=lambda: self.list.selection_set(0, "end")).pack(side="left", padx=4)
        ttk.Button(buttons, text="Open selected", command=self.choose).pack(side="left", padx=4)
        self.refresh()
        self.grab_set()
        entry.focus_set()
        self.wait_window()

    def refresh(self):
        self.filtered = [x for x in self.items if self.query.get().lower() in x.lower()]
        self.list.delete(0, "end")
        for x in self.filtered:
            self.list.insert("end", x)
        if self.filtered:
            self.list.selection_set(0)

    def choose(self):
        if self.list.curselection():
            selected = [self.filtered[i] for i in self.list.curselection()]
            self.result = selected if self.multi else selected[0]
            self.destroy()


class Studio:
    def __init__(self, root):
        self.root = root
        root.title("Jones Texture Studio 3")
        root.geometry("1060x690")
        root.minsize(780, 540)
        self.source = self.result = None
        self.events = queue.Queue()
        self.busy = False
        self.scale = tk.StringVar(value="4")
        self.tile = tk.StringVar(value="128")
        self.limit = tk.StringVar(value="2048")
        self.status = tk.StringVar(value="Open a MAT, PNG, CND or GOB to begin.")
        self.info = tk.StringVar(value="No texture loaded")
        top = ttk.Frame(root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text="Jones Texture Studio 3", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(top, text="Local AI texture upscaling • Jones3D EX materials").pack(anchor="w")
        bar = ttk.Frame(root, padding=(12, 4))
        bar.pack(fill="x")
        self.actions = []
        for label, func in [("Open texture / archive", self.open_file),
                            ("Replace with PNG", self.replace_png), ("Batch studio", self.open_batch),
                            ("Export PNG", self.export_png), ("Save MAT", self.save_mat)]:
            b = ttk.Button(bar, text=label, command=func)
            b.pack(side="left", padx=(0, 8))
            self.actions.append(b)
        options = ttk.Frame(root, padding=(12, 8))
        options.pack(fill="x")
        ttk.Label(options, text="Scale").pack(side="left")
        ttk.Combobox(options, textvariable=self.scale, values=("2", "4"), width=4,
                     state="readonly").pack(side="left", padx=8)
        ttk.Label(options, text="GPU tile").pack(side="left")
        ttk.Combobox(options, textvariable=self.tile, values=("64", "128", "256"),
                     width=5, state="readonly").pack(side="left", padx=8)
        ttk.Label(options, text="Max pixels").pack(side="left")
        ttk.Combobox(options, textvariable=self.limit, values=("1024", "2048"),
                     width=6, state="readonly").pack(side="left", padx=8)
        self.run = ttk.Button(options, text="AI upscale", command=self.run_ai)
        self.run.pack(side="left", padx=8)
        self.actions.append(self.run)
        ttk.Label(root, textvariable=self.info, padding=(12, 4)).pack(fill="x")
        panes = ttk.Frame(root, padding=12)
        panes.pack(fill="both", expand=True)
        panes.columnconfigure((0, 1), weight=1)
        panes.rowconfigure(0, weight=1)
        self.canvases = []
        self.photos = []
        for col, title in enumerate(("Source / custom · first frame", "AI result · first frame")):
            box = ttk.LabelFrame(panes, text=title, padding=6)
            box.grid(row=0, column=col, sticky="nsew", padx=4)
            canvas = tk.Canvas(box, background="#252932", highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            canvas.bind("<Configure>", lambda e: self.redraw())
            self.canvases.append(canvas)
        progress = ttk.Frame(root, padding=(12, 4))
        progress.pack(fill="x")
        self.progress = tk.DoubleVar(value=0)
        self.percent = tk.StringVar(value="0%")
        ttk.Progressbar(progress, variable=self.progress, maximum=100).pack(side="left", fill="x", expand=True)
        ttk.Label(progress, textvariable=self.percent, width=5, anchor="e").pack(side="left", padx=8)
        ttk.Label(root, textvariable=self.status, padding=12, wraplength=950).pack(fill="x")
        root.after(150, self.poll)

    def redraw(self):
        self.photos = []
        for canvas, mat in zip(self.canvases, (self.source, self.result)):
            canvas.delete("all")
            if mat:
                im = mat.frames[0].copy()
                factor = min(max(1, canvas.winfo_width()-12) / im.width,
                             max(1, canvas.winfo_height()-12) / im.height)
                im = im.resize((max(1, int(im.width*factor)), max(1, int(im.height*factor))),
                               Image.Resampling.NEAREST if factor >= 1 else Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(im)
                self.photos.append(photo)
                canvas.create_image(canvas.winfo_width()/2, canvas.winfo_height()/2, image=photo)

    def open_file(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(filetypes=[
            ("Textures and archives", "*.mat *.png *.cnd *.gob"),
            ("All files", "*.*")])
        if not path:
            return
        try:
            p = Path(path)
            if p.suffix.lower() == ".gob":
                entries = gob_entries(p)
                mapping = {e[0]: e for e in entries}
                choice = Picker(self.root, "Browse GOB", mapping).result
                if not choice:
                    return
                data = read_entry(p, mapping[choice])
                name = choice
            else:
                data = p.read_bytes() if p.suffix.lower() != ".png" else None
                name = p.name
            suffix = Path(name).suffix.lower()
            if suffix == ".cnd":
                records = cnd_materials(data)
                choice = Picker(self.root, "Browse embedded CND materials", records).result
                if not choice:
                    return
                mat = read_cnd_material(data, choice, records[choice])
            elif suffix == ".mat":
                mat = read_mat(data, Path(name.replace("\\", "/")).name)
            elif suffix == ".png":
                with Image.open(p) as im:
                    frame = im.convert("RGBA")
                validate_size(frame.size)
                color = ARGB1555 if frame.getchannel("A").getextrema()[0] < 255 else RGB565
                mat = Material(p.stem + ".mat", [frame], color)
            else:
                raise ValueError("Unsupported file type.")
            self.source, self.result = mat, None
            self.progress.set(0)
            self.percent.set("0%")
            w, h = mat.frames[0].size
            self.info.set(f"{mat.name}  •  {w} × {h}  •  {len(mat.frames)} frame(s)  •  {mat.color[1]}-bit")
            self.status.set("Texture loaded. Choose AI upscale or save directly as MAT.")
            self.redraw()
        except Exception as exc:
            messagebox.showerror("Cannot open texture", str(exc))

    def run_ai(self):
        if not self.source or self.busy:
            return
        self.busy = True
        self.progress.set(0)
        self.percent.set("0%")
        self.run.configure(text="AI upscale")
        for b in self.actions:
            b.state(["disabled"])
        mat, scale, tile, limit = self.source, int(self.scale.get()), int(self.tile.get()), int(self.limit.get())
        def work():
            try:
                result = upscale(mat, scale, tile, lambda msg: self.events.put(("status", msg)), max_size=limit,
                                 progress=lambda f: self.events.put(("fraction", f)))
                self.events.put(("done", result))
            except Exception as exc:
                self.events.put(("error", str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def replace_png(self):
        if not self.source or self.busy:
            return
        path = filedialog.askopenfilename(filetypes=[("PNG image", "*.png")])
        if not path:
            return
        try:
            self.source = replace_image(self.source, path)
            self.result = None
            self.progress.set(0)
            self.percent.set("0%")
            w, h = self.source.frames[0].size
            self.info.set(f"{self.source.name} · custom PNG · {w} × {h}")
            self.status.set("Custom image loaded under the original material name. Upscale or save MAT.")
            self.redraw()
        except Exception as exc:
            messagebox.showerror("Replacement failed", str(exc))

    def open_batch(self):
        if not self.busy:
            BatchWindow(self.root, Picker)

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.set(value)
                elif kind == "fraction":
                    self.progress.set(value * 100)
                    self.percent.set(f"{value * 100:.0f}%")
                else:
                    self.busy = False
                    for b in self.actions:
                        b.state(["!disabled"])
                    if kind == "done":
                        self.progress.set(100)
                        self.percent.set("100%")
                        self.result = value
                        self.status.set(f"Result ready · {value.frames[0].width} × {value.frames[0].height}. Save MAT to export.")
                        self.redraw()
                    else:
                        self.run.configure(text="Retry AI")
                        self.status.set("Upscaling failed.")
                        messagebox.showerror("Upscale failed", value)
        except queue.Empty:
            pass
        self.root.after(150, self.poll)

    def export_png(self):
        mat = self.result or self.source
        if not mat:
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", initialfile=Path(mat.name).stem + ".png",
                                           filetypes=[("PNG image", "*.png")])
        if path:
            try:
                with open(path, "xb") as f:
                    mat.frames[0].save(f, format="PNG")
                self.status.set("PNG exported (first frame).")
            except Exception as exc:
                messagebox.showerror("Export failed", str(exc))

    def save_mat(self):
        mat = self.result or self.source
        if not mat:
            return
        path = filedialog.asksaveasfilename(defaultextension=".mat", initialfile=mat.name,
                                           filetypes=[("Jones3D material", "*.mat")])
        if path:
            try:
                data = write_mat(mat)
                with open(path, "xb") as f:
                    f.write(data)
                self.status.set(f"Saved {path}")
            except Exception as exc:
                messagebox.showerror("Save failed", str(exc) + "\nChoose a new filename or folder.")


if __name__ == "__main__":
    root = tk.Tk()
    ttk.Style(root).theme_use("vista" if os.name == "nt" else "clam")
    Studio(root)
    root.mainloop()
