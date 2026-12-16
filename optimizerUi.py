"""Optimizer settings, background worker and results window for Brush Bench."""

import json
import re
import subprocess
import tkinter as tk
from decimal import Decimal, InvalidOperation
from queue import Queue
from threading import Thread
from tkinter import messagebox

optimizerWindow = None


def bindScrolling(widget, canvas, recursive=False):
    """Bind one results window or only the cells of the dashboard's strategy table."""

    def scroll(event):
        if canvas.yview() == (0.0, 1.0):
            return
        if event.num == 4 or event.delta > 0:
            canvas.yview_scroll(-1, "units")
        elif event.num == 5 or event.delta < 0:
            canvas.yview_scroll(1, "units")
        return "break"

    def bind(target):
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            target.bind(sequence, scroll)
        if recursive:
            for child in target.winfo_children():
                bind(child)

    bind(widget)


def readOutput(job, messages):
    """Drain the worker pipe without touching Tk from the reader thread."""
    try:
        with job.stdout:
            for line in job.stdout:
                messages.put(line)
    finally:
        messages.put(job.wait())


def openOptimizer(root, getSaveContext, applyPlan, centerWindow, workerCommand):
    """Read live save information on GO and again before applying a strategy."""
    global optimizerWindow

    if optimizerWindow is not None and optimizerWindow.winfo_exists():
        optimizerWindow.deiconify()
        optimizerWindow.lift()
        return
    optimizerWindow = tk.Toplevel(root)
    optimizerWindow.title("Brush Bench")
    centerWindow(optimizerWindow, 500, 400, parent=root)
    optimizerWindow.resizable(False, False)
    optimizerWindow.configure(bg="#181818")
    tk.Label(
        optimizerWindow,
        text="Calculations will stop as soon as any of the three limits is reached.",
        bg="#181818",
        fg="white",
        font=("Arial", 10),
        wraplength=400,
        justify="left",
        anchor="w",
    ).pack(fill="x", padx=20, pady=(15, 0))
    inputFrame = tk.Frame(optimizerWindow, bg="#181818")
    inputFrame.pack(anchor="w", padx=20, pady=20)
    fields = [
        ("softcap", "Max Softcap", "20"),
        ("runHours", "Max Run Time (hours)", "5"),
        ("gapHours", "Max Time Gap (hours)", "3"),
    ]
    entries = {}

    for row, (key, label, default) in enumerate(fields):
        tk.Label(
            inputFrame, text=label, bg="#181818", fg="white", font=("Arial", 11, "bold"), anchor="w"
        ).grid(row=row, column=0, padx=(0, 25), pady=10, sticky="w")
        entry = tk.Entry(
            inputFrame,
            bg="#282828",
            fg="white",
            insertbackground="white",
            relief="flat",
            justify="left",
            font=("Arial", 11),
            width=10,
        )
        entry.insert(0, default)
        entry.grid(row=row, column=1, pady=10, ipady=5, sticky="w")
        entries[key] = entry
    tk.Label(
        optimizerWindow,
        text=(
            "⚠ Optimization can be computationally intensive. "
            "\nHigher limits may increase processing time and CPU usage. "
            "\nChoose settings appropriate for your computer."
        ),
        bg="#181818",
        fg="#ff4444",
        font=("Arial", 10),
        wraplength=400,
        justify="left",
        anchor="w",
    ).pack(fill="x", padx=20, pady=10)
    buttonFrame = tk.Frame(optimizerWindow, bg="#181818")
    buttonFrame.pack(anchor="w", padx=20, pady=10)
    resultsWindow = None
    process = None
    cancelled = False

    def stopOptimizer():
        nonlocal cancelled

        if process is not None and process.poll() is None:
            cancelled = True
            process.terminate()

    def startOptimizer():
        nonlocal resultsWindow, process, cancelled

        if process is not None:
            return
        filePath, generation, _ = getSaveContext()

        if not filePath:
            messagebox.showerror(
                "Optimizer", "Please select a save file first.", parent=optimizerWindow
            )
            return

        try:
            sc = int(entries["softcap"].get())
            hours = Decimal(entries["runHours"].get())
            gap = Decimal(entries["gapHours"].get())

            if sc < 1 or any(not x.is_finite() or x <= 0 for x in (hours, gap)):
                raise ValueError
        except (ValueError, InvalidOperation):
            messagebox.showerror(
                "Invalid settings",
                "Enter a positive whole softcap and positive hours.",
                parent=optimizerWindow,
            )
            return

        if resultsWindow and resultsWindow.winfo_exists():
            resultsWindow.destroy()
        win = resultsWindow = tk.Toplevel(optimizerWindow)
        win.title("Optimization Results")
        centerWindow(win, 850, 650, parent=optimizerWindow)
        win.resizable(True, True)
        win.minsize(700, 400)
        win.configure(bg="#181818")
        backgroundColor = "#181818"
        rowBg = "#202020"
        selectedBg = "#163842"
        cyan = "#00d4ff"
        green = "#00ff88"
        grey = "#999999"
        selectedSc = tk.IntVar(master=win, value=0)
        resultRows = {}
        plans = {}

        def displayPlan():
            plan = plans.get(selectedSc.get())
            _, currentGeneration, currentRedraw = getSaveContext()

            if not plan or generation != currentGeneration or plan["redraw"] != currentRedraw:
                messagebox.showwarning(
                    "Strategy", "Run the optimizer again for this save.", parent=win
                )
                return

            try:
                applyPlan(plan)
            except (
                ArithmeticError,
                ImportError,
                LookupError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
                tk.TclError,
            ) as error:
                messagebox.showerror("Projection", str(error), parent=win)
                return
            win.iconify()
            optimizerWindow.iconify()
            root.deiconify()
            root.lift()

        container = tk.Frame(win, bg=backgroundColor)
        container.pack(fill="both", expand=True, padx=25, pady=20)
        tk.Label(
            container,
            text="Optimization Results",
            bg=backgroundColor,
            fg="white",
            font=("Arial", 18, "bold"),
        ).pack(anchor="w")
        executionTime = None
        infoFrame = tk.Frame(container, bg=backgroundColor)
        infoFrame.pack(fill="x", pady=(8, 5))
        currentLabel = tk.Label(
            infoFrame,
            text="Reading save...",
            bg=backgroundColor,
            fg="white",
            font=("Arial", 11, "bold"),
        )
        currentLabel.pack(side="left")
        statusLabel = tk.Label(
            infoFrame,
            text="● Calculating...",
            bg=backgroundColor,
            fg="#ff4444",
            font=("Arial", 10, "bold"),
        )
        statusLabel.pack(side="right")
        settingsFrame = tk.Frame(container, bg=backgroundColor)
        settingsFrame.pack(fill="x", pady=(0, 20))
        settings = [("Max Softcap", sc), ("Max Run Time", f"{hours}h"), ("Max Gap", f"{gap}h")]

        for label, value in settings:
            tk.Label(
                settingsFrame,
                text=f"{label}: {value}",
                bg=backgroundColor,
                fg="#bbbbbb",
                font=("Arial", 10),
            ).pack(side="left", padx=(0, 25))
        footer = tk.Frame(container, bg=backgroundColor)
        footer.pack(side="bottom", fill="x")
        tk.Frame(footer, bg="#333333", height=1).pack(fill="x", pady=10)
        executionLabel = tk.Label(
            footer,
            text="",
            bg=backgroundColor,
            fg=grey,
            font=("Arial", 9),
            wraplength=700,
            anchor="w",
            justify="left",
        )
        executionLabel.pack(fill="x")
        tk.Label(
            footer,
            text="Select a row to view its brush strategy.",
            bg=backgroundColor,
            fg="white",
            font=("Arial", 10),
        ).pack(pady=(5, 10))
        strategyButton = tk.Button(
            footer,
            text="Show Brush Strategy",
            bg="#333333",
            fg="#181818",
            disabledforeground="#777777",
            activebackground="#00b9dd",
            activeforeground="#181818",
            font=("Arial", 11, "bold"),
            relief="flat",
            state="disabled",
            cursor="arrow",
            padx=25,
            pady=8,
            command=displayPlan,
        )
        strategyButton.pack(pady=(0, 10))
        headers = ["", "SOFTCAP REACHED", "TOTAL WAIT TIME", "TIME GAP", "PENDING TOTAL QE"]
        columnWeights = [1, 4, 4, 3, 4]

        def configureColumns(frame):
            for col, weight in enumerate(columnWeights):
                frame.grid_columnconfigure(col, weight=weight, uniform="columns")

        headerFrame = tk.Frame(container, bg=backgroundColor)
        headerFrame.pack(fill="x", padx=(0, 16))
        configureColumns(headerFrame)

        for col, title in enumerate(headers):
            tk.Label(
                headerFrame, text=title, bg=backgroundColor, fg=grey, font=("Arial", 9, "bold")
            ).grid(row=0, column=col, sticky="ew", pady=10)
        tk.Frame(container, bg="#333333", height=1).pack(fill="x")
        tableContainer = tk.Frame(container, bg=backgroundColor)
        tableContainer.pack(fill="both", expand=True)
        resultCanvas = tk.Canvas(tableContainer, bg=backgroundColor, highlightthickness=0)
        scrollbar = tk.Scrollbar(
            tableContainer, orient="vertical", command=resultCanvas.yview, width=14
        )
        scrollbar.pack(side="right", fill="y")
        resultCanvas.pack(side="left", fill="both", expand=True)
        resultCanvas.configure(yscrollcommand=scrollbar.set)
        rowsFrame = tk.Frame(resultCanvas, bg=backgroundColor)
        tableWindow = resultCanvas.create_window((0, 0), window=rowsFrame, anchor="nw")
        rowsFrame.bind(
            "<Configure>",
            lambda event: resultCanvas.configure(scrollregion=resultCanvas.bbox("all")),
        )
        resultCanvas.bind(
            "<Configure>", lambda event: resultCanvas.itemconfig(tableWindow, width=event.width)
        )

        bindScrolling(win, resultCanvas)

        def selectSoftcap(scNumber):
            selectedSc.set(scNumber)

            for number, (frame, originalBg) in resultRows.items():
                color = selectedBg if number == scNumber else originalBg
                frame.configure(bg=color)

                for widget in frame.winfo_children():
                    widget.configure(bg=color)

                    if isinstance(widget, tk.Radiobutton):
                        widget.configure(activebackground=color)
            strategyButton.config(state="normal", bg=cyan, fg="#181818", cursor="hand2")

        def addResultRow(sc, eta, extra, qe):
            rowNumber = len(resultRows)
            bg = rowBg if rowNumber % 2 == 0 else backgroundColor
            row = tk.Frame(rowsFrame, bg=bg, cursor="hand2")
            row.pack(fill="x")
            configureColumns(row)
            resultRows[sc] = (row, bg)
            radio = tk.Radiobutton(
                row,
                variable=selectedSc,
                value=sc,
                bg=bg,
                fg=cyan,
                selectcolor="#333333",
                activebackground=bg,
                activeforeground=cyan,
                highlightthickness=0,
                borderwidth=0,
                cursor="hand2",
                command=lambda: selectSoftcap(sc),
            )
            radio.grid(row=0, column=0, pady=8)
            cells = [
                (f"SC {sc}", "white", ("Arial", 11, "bold")),
                (eta, "#bbbbbb", ("Arial", 11)),
                (extra, "#bbbbbb", ("Arial", 11)),
                (qe, "white", ("Arial", 11, "bold")),
            ]

            for col, (text, color, font) in enumerate(cells, start=1):
                label = tk.Label(row, text=text, bg=bg, fg=color, font=font, cursor="hand2")
                label.grid(row=0, column=col, sticky="nsew", pady=8)
                label.bind("<Button-1>", lambda event, n=sc: selectSoftcap(n))
            row.bind("<Button-1>", lambda event, n=sc: selectSoftcap(n))

        def handleOutput(text):
            nonlocal executionTime
            text = text.strip()

            if not text:
                return

            if text.startswith("PLAN "):
                plan = json.loads(text[5:])
                plans[plan["sc"]] = plan
                return
            match = re.match(r"^SC\s+(\d+)\s+(\S+)\s+(\S+)\s+(\S+)$", text)

            if match:
                addResultRow(int(match[1]), match[2], match[3], match[4])
            elif text.startswith("Current SC"):
                currentLabel.config(text=text.split("|")[0].strip())
            elif text.startswith("Execution time"):
                timeMatch = re.search(r"Execution time:\s*([\d.]+)", text)

                if timeMatch:
                    executionTime = float(timeMatch.group(1))
            elif text.startswith(("Target", "-", "=", "Optimizer calls")):
                pass
            else:
                executionLabel.config(text=text)

        try:
            process = subprocess.Popen(
                [*workerCommand, filePath, str(sc), str(hours), str(gap)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            statusLabel.config(text="● Failed")
            handleOutput(str(error))
            return
        cancelled = False
        job = process
        messages = Queue()
        goButton.config(state="disabled")
        stopButton.pack(side="left", padx=5)
        win.bind(
            "<Destroy>",
            lambda event: job.terminate() if event.widget == win and job.poll() is None else None,
        )

        def update():
            nonlocal process

            while not messages.empty():
                item = messages.get_nowait()

                if isinstance(item, int):
                    if win.winfo_exists():
                        if item == 0:
                            elapsed = (
                                f" ({executionTime:.2f} seconds)"
                                if executionTime is not None
                                else ""
                            )
                            statusLabel.config(text="● Complete" + elapsed, fg=green)
                        elif cancelled:
                            statusLabel.config(text="● Stopped", fg="#ff4444")
                        else:
                            statusLabel.config(text=f"● Failed (exit {item})", fg="#ff4444")
                    process = None
                    stopButton.pack_forget()
                    goButton.config(state="normal")
                    return

                if win.winfo_exists():
                    handleOutput(item)
            optimizerWindow.after(100, update)

        Thread(target=readOutput, args=(job, messages), daemon=True).start()
        update()

    goButton = tk.Button(buttonFrame, text="GO", width=12, command=startOptimizer)
    goButton.pack(side="left", padx=(0, 5))
    stopButton = tk.Button(
        buttonFrame,
        text="STOP",
        width=12,
        bg="#cc2222",
        fg="white",
        activebackground="#ff4444",
        activeforeground="white",
        font=("Arial", 10, "bold"),
        command=stopOptimizer,
    )
