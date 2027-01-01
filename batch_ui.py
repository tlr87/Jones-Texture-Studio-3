from pathlib import Path
from datetime import datetime
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from assets import Asset, run_batch
from mat_format import gob_entries, read_entry, cnd_materials


class BatchWindow(tk.Toplevel):
    def __init__(self, parent, picker):
        super().__init__(parent)
        self.title("Jones Texture Studio · Batch")
        self.geometry("900x600")
        self.minsize(720, 460)
        self.picker = picker
        self.assets = []
        self.outcomes = {}
        self.rows = {}
        self.active = []
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.running = False
        self.output = tk.StringVar()
        self.custom = tk.StringVar()
        self.scale = tk.StringVar(value="4")
        self.limit = tk.StringVar(value="2048")
        self.tile = tk.StringVar(value="128")
        self.ai = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Add textures or browse an archive.")
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        self.edit_buttons = []
        for title, action in [("Add files", self.add_files), ("Browse GOB / CND", self.browse),
                              ("Remove selected", self.remove), ("Clear queue", self.clear)]:
            b = ttk.Button(top, text=title, command=action)
            b.pack(side="left", padx=3)
            self.edit_buttons.append(b)
        body = ttk.Frame(self, padding=(10, 0))
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("source", "status"), selectmode="extended")
        self.tree.heading("#0", text="Material")
        self.tree.heading("source", text="Source")
        self.tree.heading("status", text="Status")
        self.tree.column("#0", width=220)
        self.tree.column("source", width=390)
        self.tree.column("status", width=110)
        self.tree.bind("<Double-Button-1>", self.show_details)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        settings = ttk.Frame(self, padding=10)
        settings.pack(fill="x")
        settings.columnconfigure(1, weight=1)
        for row, label, var, action in [(0, "Output folder", self.output, self.choose_output),
                                        (1, "Custom PNG folder (optional)", self.custom, self.choose_custom)]:
            ttk.Label(settings, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(settings, textvariable=var).grid(row=row, column=1, sticky="ew", padx=8)
            ttk.Button(settings, text="Browse", command=action).grid(row=row, column=2)
        ttk.Label(settings, text="PNG replacements match material names, e.g. wall.png → wall.mat.").grid(
            row=2, column=0, columnspan=3, sticky="w")
        opts = ttk.Frame(settings)
        opts.grid(row=3, column=0, columnspan=3, sticky="w", pady=8)
        ttk.Checkbutton(opts, text="AI upscale", variable=self.ai).pack(side="left", padx=4)
        for label, var, values in [("Scale", self.scale, ("2", "4")),
                                   ("Max pixels", self.limit, ("1024", "2048")),
                                   ("GPU tile", self.tile, ("64", "128", "256"))]:
            ttk.Label(opts, text=label).pack(side="left", padx=(12, 3))
            ttk.Combobox(opts, textvariable=var, values=values, state="readonly", width=5).pack(side="left")
        progress = ttk.Frame(self, padding=(10, 0, 10, 8))
        progress.pack(fill="x")
        self.progress_value = tk.DoubleVar(value=0)
        self.progress_text = tk.StringVar(value="0 / 0 · 0%")
        ttk.Progressbar(progress, maximum=100, variable=self.progress_value,
                        mode="determinate").pack(side="left", fill="x", expand=True)
        ttk.Label(progress, textvariable=self.progress_text, width=20, anchor="e").pack(side="left", padx=8)
        bottom = ttk.Frame(self, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        self.start = ttk.Button(bottom, text="Run batch", command=self.run)
        self.start.pack(side="left")
        self.retry = ttk.Button(bottom, text="Retry failed", command=lambda: self.run(retry=True), state="disabled")
        self.retry.pack(side="left", padx=4)
        self.cancel = ttk.Button(bottom, text="Stop after current", command=self.stop.set, state="disabled")
        self.cancel.pack(side="left", padx=8)
        ttk.Label(bottom, textvariable=self.status, wraplength=570).pack(side="left", padx=8)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(150, self.poll)

    def choose_output(self):
        p = filedialog.askdirectory(parent=self)
        if p:
            self.output.set(p)

    def choose_custom(self):
        p = filedialog.askdirectory(parent=self)
        if p:
            self.custom.set(p)

    def add(self, asset):
        if any(a.name.lower() == asset.name.lower() for a in self.assets):
            return
        self.assets.append(asset)
        source = str(asset.path)
        if asset.entry:
            source += " · " + asset.entry[0]
        row = self.tree.insert("", "end", text=asset.name, values=(source, "Pending"))
        self.rows[asset.name] = row
        self.outcomes[asset.name] = "Pending"
        self.status.set(f"{len(self.assets)} texture(s) queued.")

    def add_files(self):
        for path in filedialog.askopenfilenames(parent=self, filetypes=[("MAT / PNG", "*.mat *.png")]):
            self.add(Asset(Path(path)))

    def browse(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("GOB / CND", "*.gob *.cnd")])
        if not path:
            return
        try:
            p = Path(path)
            entry = None
            if p.suffix.lower() == ".gob":
                entries = gob_entries(p)
                mapping = {e[0]: e for e in entries}
                name = self.picker(self, "Choose a MAT or CND", mapping).result
                if not name:
                    return
                entry = mapping[name]
                if name.lower().endswith(".mat"):
                    self.add(Asset(p, entry))
                    return
                data = read_entry(p, entry)
            else:
                data = p.read_bytes()
            records = cnd_materials(data)
            selected = self.picker(self, "Select materials · Ctrl / Shift for multiple", records, multi=True).result
            for name in selected or []:
                self.add(Asset(p, entry, name))
        except Exception as exc:
            messagebox.showerror("Archive error", str(exc), parent=self)

    def remove(self):
        if self.running:
            return
        selected = [(self.tree.index(item), item) for item in self.tree.selection()]
        for index, item in selected:
            name = self.assets[index].name
            self.rows.pop(name, None)
            self.outcomes.pop(name, None)
            self.assets[index] = None
            self.tree.delete(item)
        self.assets = [a for a in self.assets if a is not None]
        self.status.set(f"{len(self.assets)} texture(s) queued.")
        self.update_retry()

    def clear(self):
        if not self.running:
            self.assets.clear()
            self.rows.clear()
            self.outcomes.clear()
            self.tree.delete(*self.tree.get_children())
            self.set_progress(0, 0)
            self.update_retry()
            self.status.set("Queue cleared.")

    def set_progress(self, done, total):
        percent = 100 * done / total if total else 0
        self.progress_value.set(percent)
        self.progress_text.set(f"{int(done)} / {total} · {percent:.0f}%")

    def show_details(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            name = self.tree.item(row, "text")
            messagebox.showinfo(name, self.outcomes.get(name, "Pending"), parent=self)

    def mark(self, name, status):
        self.outcomes[name] = status
        row = self.rows.get(name)
        if row:
            label = "Failed" if status.startswith("FAILED:") else "Skipped" if status.startswith("SKIPPED:") else "Saved" if status == "OK" else status
            self.tree.set(row, "status", label)

    def update_retry(self):
        failed = any(s.startswith("FAILED:") for s in self.outcomes.values())
        self.retry.state(["!disabled"] if failed and not self.running else ["disabled"])

    def run(self, retry=False):
        if self.running or not self.assets:
            return
        if not self.output.get().strip():
            self.choose_output()
            if not self.output.get().strip():
                return
        custom = self.custom.get().strip()
        if custom and not Path(custom).is_dir():
            messagebox.showerror("Invalid folder", "Choose an existing custom PNG folder.", parent=self)
            return
        folder = Path(self.output.get().strip())
        settings = (int(self.scale.get()), int(self.tile.get()), int(self.limit.get()), self.ai.get(), custom)
        assets = [a for a in self.assets if not retry or self.outcomes.get(a.name, "").startswith("FAILED:")]
        if not assets:
            return
        self.active = assets
        self.set_progress(0, len(assets))
        for asset in assets:
            self.mark(asset.name, "Queued")
        self.running = True
        self.stop.clear()
        for b in self.edit_buttons + [self.start]:
            b.state(["disabled"])
        self.retry.state(["disabled"])
        self.cancel.state(["!disabled"])
        def work():
            try:
                results = run_batch(
                    assets, folder, *settings, lambda msg: self.events.put(("status", msg)), self.stop,
                    lambda done, total, name, status: self.events.put(("progress", (done, total, name, status))),
                    lambda done, total, name: self.events.put(("detail", (done, total, name))))
                self.events.put(("done", (folder, results)))
            except Exception as exc:
                self.events.put(("error", str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.set(value)
                    continue
                if kind == "progress":
                    done, total, name, status = value
                    self.set_progress(done, total)
                    self.mark(name, status)
                    if status.startswith("FAILED:"):
                        self.status.set(f"{name} · {status}")
                    continue
                if kind == "detail":
                    done, total, name = value
                    self.set_progress(done, total)
                    if self.outcomes.get(name) == "Queued":
                        self.mark(name, "Processing")
                    continue
                self.running = False
                for b in self.edit_buttons + [self.start]:
                    b.state(["!disabled"])
                self.cancel.state(["disabled"])
                if kind == "error":
                    for asset in self.active:
                        self.mark(asset.name, "FAILED: " + value)
                    self.status.set("Batch failed.")
                    messagebox.showerror("Batch failed", value, parent=self)
                else:
                    folder, results = value
                    for asset in self.active[len(results):]:
                        self.mark(asset.name, "Pending")
                    good = sum(status == "OK" for _, status in results)
                    self.status.set(f"Finished · {good} saved, {len(results)-good} failed or skipped.")
                    report = folder / ("batch-report-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".txt")
                    try:
                        with report.open("x", encoding="utf-8") as f:
                            f.write("\n".join(f"{name}: {status}" for name, status in results))
                        self.status.set(self.status.get() + " Report saved.")
                    except OSError as exc:
                        messagebox.showwarning("Report unavailable", str(exc), parent=self)
                self.update_retry()
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def close(self):
        if self.running:
            self.stop.set()
            self.status.set("Stopping after the current texture. Close when finished.")
            return
        self.destroy()
