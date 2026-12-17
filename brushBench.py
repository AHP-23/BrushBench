"""Brush Bench dashboard. Run this file to start the app."""

import base64
import json
import os
import sys
import tkinter as tk
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog
from softcapOptimizer import softcapThreshold

import optimizerUi

appName = "Brush Bench"
backgroundColor = "#181818"
evenRow = "#202020"
oddRow = "#252525"

filePath = None
lastModified = None
qeHistory = []
saveGeneration = 0
softcapHistory = []
lastSoftcap = None
milestoneHistory = []
lastMilestones = None
lastRedraw = None
projection = []
predictedSoftcaps = []
brushTimeline = []
brushRows = {}
hoveredBrush = None
timelineGeometry = None
markerBindings = []


def getSoftcap(state, pending):
    threshold = softcapThreshold(state)

    if pending < threshold or threshold <= 0:
        return 0

    return int(pending // threshold).bit_length()


def resetGraphs():
    global lastSoftcap, lastMilestones, saveGeneration
    saveGeneration += 1
    clearStrategy(redraw=False)
    qeHistory.clear()
    softcapHistory.clear()
    milestoneHistory.clear()
    lastSoftcap = None
    lastMilestones = None
    canvas.delete("all")


def recordSave(state):
    global lastSoftcap, lastMilestones, lastRedraw
    redraw = int(state["redrawCount"])

    if lastRedraw is not None and redraw != lastRedraw:
        resetGraphs()
    lastRedraw = redraw
    currentTime = datetime.now()
    qe = Decimal(str(state["pendingQuintessence"]))
    softcap = getSoftcap(state, qe)

    if lastSoftcap is not None and softcap > lastSoftcap:
        softcapHistory.append((currentTime, softcap))
    lastSoftcap = softcap
    milestones = state["conceptMilestones"]

    if lastMilestones is not None:
        for concept, level in milestones.items():
            previousLevel = lastMilestones.get(concept, 0)

            if int(level) > int(previousLevel):
                milestoneHistory.append((currentTime, concept, level))
    lastMilestones = milestones.copy()
    updateMilestoneTable(state["conceptMilestones"], state["maxReachedConceptMilestones"])
    logQe = float(qe.log10()) if qe > 0 else None
    qeHistory.append((currentTime, logQe))
    drawQe()


def drawBrushTimeline():
    from tkinter import font as tkfont

    canvas.delete("brushTimeline")

    if not brushTimeline or not showBrushes.get() or timelineGeometry is None:
        return
    left, right, height, startTime, duration = timelineGeometry

    if duration <= 0:
        return
    now = datetime.now()
    top = height - 48
    bottom = height - 20
    textFont = tkfont.Font(family="Arial", size=9, weight="bold")

    def timeX(timestamp):
        elapsed = (timestamp - startTime).total_seconds()
        return left + (elapsed / duration) * (right - left)

    for index, (start, end, name) in enumerate(brushTimeline):
        x1 = timeX(start)
        x2 = timeX(end)
        current = start <= now < end
        background = "#00dd88" if now >= end else "#3a3a3a"

        if index == hoveredBrush:
            background = "#666666"
        canvas.create_rectangle(
            x1, top, x2, bottom, fill=background, outline="#181818", width=1, tags="brushTimeline"
        )

        if current:
            progressX = min(timeX(now), x2 - 1)

            if progressX > x1 + 1:
                canvas.create_rectangle(
                    x1 + 1,
                    top + 1,
                    progressX,
                    bottom - 1,
                    fill="#00dd88",
                    outline="",
                    tags="brushTimeline",
                )
        availableWidth = x2 - x1 - 4
        displayName = name
        fontSize = 9

        for size in range(9, 5, -1):
            textFont.configure(size=size)
            fontSize = size

            if textFont.measure(name) <= availableWidth:
                break

        if textFont.measure(displayName) > availableWidth:
            while displayName and (textFont.measure(displayName + "…") > availableWidth):
                displayName = displayName[:-1]

            if displayName:
                displayName += "…"
            else:
                displayName = str(index + 1)

        if textFont.measure(displayName) <= availableWidth:
            canvas.create_text(
                (x1 + x2) / 2,
                (top + bottom) / 2,
                text=displayName,
                fill="white",
                font=("Arial", fontSize, "bold"),
                tags="brushTimeline",
            )

    if hoveredBrush is not None:
        start, end, name = brushTimeline[hoveredBrush]
        canvas.create_text(
            (left + right) / 2,
            top - 12,
            text=f"{name}   |   {start:%H:%M:%S} – {end:%H:%M:%S}",
            fill="#ffcc55",
            font=("Arial", 10, "bold"),
            tags="brushTimeline",
        )


def highlightBrush(index):
    global hoveredBrush

    if hoveredBrush == index:
        return
    hoveredBrush = index

    for rowIndex, widgets in brushRows.items():
        if rowIndex == index:
            color = "#555555"
        else:
            color = evenRow if rowIndex % 2 == 0 else oddRow

        for widget in widgets:
            widget.configure(bg=color)
    drawBrushTimeline()


def timelineHover(event):
    if not brushTimeline or not showBrushes.get() or timelineGeometry is None:
        return
    left, right, height, startTime, duration = timelineGeometry
    top = height - 48
    bottom = height - 20

    if top <= event.y <= bottom and right > left:
        fraction = (event.x - left) / (right - left)
        timestamp = startTime + timedelta(seconds=fraction * duration)

        for index, (start, end, name) in enumerate(brushTimeline):
            if start <= timestamp < end:
                highlightBrush(index)
                return
    highlightBrush(None)


def drawQe(event=None):
    global timelineGeometry
    timelineGeometry = None

    # Release previous marker callbacks
    for line, sequence, callbackId in markerBindings:
        canvas.tag_unbind(line, sequence, callbackId)

    markerBindings.clear()
    canvas.delete("all")
    width = canvas.winfo_width()
    height = canvas.winfo_height()

    if not (qeHistory or projection) or width < 150 or height < 100:
        return
    left = 110
    right = width - 40
    top = 30
    showTimeline = bool(brushTimeline) and showBrushes.get() and height >= 220

    bottom = height - (145 if showTimeline else 70)
    canvas.create_text(
        20,
        (top + bottom) / 2,
        text="Pending QE",
        angle=90,
        fill="white",
        font=("Arial", 12, "bold"),
    )
    canvas.create_text(
        (left + right) / 2, bottom + 55, text="Time", fill="white", font=("Arial", 12, "bold")
    )
    points = qeHistory + projection
    values = [qe for _, qe in points if qe is not None]

    if not values:
        return
    padding = max(0.01, (max(values) - min(values)) * 0.1)
    minQe = min(values) - padding
    maxQe = max(values) + padding
    startTime = min(t for t, _ in points)
    endTime = max(t for t, _ in points)
    duration = (endTime - startTime).total_seconds()

    for i in range(6):
        fraction = i / 5
        y = bottom - fraction * (bottom - top)
        value = minQe + fraction * (maxQe - minQe)
        canvas.create_line(left, y, right, y, fill="#333333")
        canvas.create_text(
            left - 10,
            y,
            text=f"{10 ** (value % 1):.2f}e{int(value // 1)}",
            anchor="e",
            fill="white",
        )
    ticks = min(5, int(duration))

    for i in range(ticks + 1):
        fraction = i / ticks if ticks else 0
        x = left + fraction * (right - left)
        timestamp = startTime + (endTime - startTime) * fraction
        canvas.create_text(x, bottom + 20, text=timestamp.strftime("%H:%M:%S"), fill="white")

    def timeX(timestamp):
        return left + (timestamp - startTime).total_seconds() / (duration or 1) * (right - left)

    def qeY(level):
        return bottom - (level - minQe) / (maxQe - minQe) * (bottom - top)

    previous = None

    for timestamp, qe in qeHistory:
        if qe is None:
            previous = None
            continue
        x = timeX(timestamp)
        y = qeY(qe)

        if previous:
            canvas.create_line(*previous, x, y, fill="#00d4ff", width=2)
        canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#00d4ff", outline="")
        previous = (x, y)

    if projection:
        coords = []

        for t, level in projection:
            if level is None:
                continue
            coords.extend((timeX(t), qeY(level)))

        if len(coords) >= 4:
            canvas.create_line(*coords, fill="#ffcc55", width=2, dash=(7, 4))

        if coords:
            x, y = coords[-2:]
            canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill="#ffcc55", outline="")
    groupedEvents = {}

    if showSoftcaps.get():
        for timestamp, softcap in softcapHistory:
            groupedEvents.setdefault(timestamp, []).append((f"SC {softcap}", "#ff4444"))

        for timestamp, softcap in predictedSoftcaps:
            if lastSoftcap is not None and softcap <= lastSoftcap:
                continue
            groupedEvents.setdefault(timestamp, []).append((f"Predicted SC {softcap}", "#ffcc55"))

    if showMilestones.get():
        for timestamp, concept, level in milestoneHistory:
            groupedEvents.setdefault(timestamp, []).append((f"{concept} M{level}", "#00ff88"))

    for timestamp, labels in groupedEvents.items():
        x = timeX(timestamp)
        colors = {color for text, color in labels}

        lineColor = "#ffcc00" if len(colors) > 1 else labels[0][1]
        line = canvas.create_line(x, top, x, bottom, fill=lineColor, width=2, dash=(5, 4))
        
        enterId = canvas.tag_bind(
            line, "<Enter>",
            lambda event, data=labels, marker=line:
                showMarker(event, data, marker)
        )

        leaveId = canvas.tag_bind(
            line, "<Leave>",
            lambda event, marker=line:
                hideMarker(event, marker)
        )

        markerBindings.append((line, "<Enter>", enterId))
        markerBindings.append((line, "<Leave>", leaveId))

    if showTimeline:
        timelineGeometry = (left, right, height, startTime, duration)
        drawBrushTimeline()


def projectStrategy(plan):
    """Sample QE inside each retained interval without replaying concept production."""
    import rd_brush_optimizer as engine

    engine.SOFTCAP_THRESHOLD = Decimal(plan["threshold"])
    engine.SOFTCAP_MILESTONE_REDUCTION = plan["reduction"]
    engine.SOFTCAP_TIER_MULTIPLIER = plan["multiplier"]
    pending = Decimal(plan["pending"])
    rates = list(map(Decimal, plan["rates"]))
    origin = datetime.fromtimestamp(plan["origin"])
    points = []
    plan["predictedSoftcaps"] = []
    threshold = engine.SOFTCAP_THRESHOLD
    previousSc = engine.softcap_tier(pending, threshold)

    def add(seconds, value):
        nonlocal previousSc
        timestamp = origin + timedelta(seconds=float(seconds))
        level = float(value.log10()) if value > 0 else None
        points.append((timestamp, level))
        currentSc = engine.softcap_tier(value, threshold)

        if currentSc > previousSc:
            for sc in range(previousSc + 1, currentSc + 1):
                plan["predictedSoftcaps"].append((timestamp, sc))
            previousSc = currentSc

    spacing = Decimal(plan["segments"][-1][1]) / 160

    for a, b, name, raw, state, mults in plan["segments"]:
        a, b, raw = Decimal(a), Decimal(b), Decimal(raw)
        amounts = list(map(Decimal, state))
        boosts = list(map(Decimal, mults))
        t = a

        while t < b:
            extra = engine.qe_gain(t - a, rates, amounts, boosts) if t > a else 0
            gain, _ = engine.apply_softcap(raw + extra, pending)
            add(t, pending + gain)
            t += spacing
    add(b, Decimal(plan["total"]))
    return points


def clearStrategy(redraw=True):
    global hoveredBrush
    projection.clear()
    brushTimeline.clear()
    brushRows.clear()
    hoveredBrush = None
    canvas.delete("brushTimeline")
    predictedSoftcaps.clear()
    panel.pack_forget()

    if redraw:
        drawQe()


def applyPlan(plan):
    """Cache the projection but rebuild the timeline on every plan selection."""

    if "curve" not in plan:
        plan["curve"] = projectStrategy(plan)
    clearStrategy(redraw=False)
    projection[:] = plan["curve"]
    predictedSoftcaps[:] = plan["predictedSoftcaps"]

    for child in panel.winfo_children():
        child.destroy()
    panel.pack(side="bottom", fill="x", before=canvas, padx=16, pady=8)
    origin = datetime.fromtimestamp(plan["origin"])
    white = "#ffffff"
    grey = "#aaaaaa"
    yellow = "#ffcc55"
    blue = "#00d4ff"
    head = tk.Frame(panel, bg=backgroundColor)
    head.pack(fill="x", pady=(0, 8))
    tk.Label(
        head,
        text=f"Brush strategy — SC {plan['sc']}",
        bg=backgroundColor,
        fg=white,
        font=("Arial", 12, "bold"),
    ).pack(side="left")
    tk.Label(
        head, text=f"From {origin:%H:%M:%S}", bg=backgroundColor, fg=grey, font=("Arial", 10)
    ).pack(side="left", padx=15)
    tk.Button(
        head,
        text="Clear strategy",
        command=clearStrategy,
        relief="flat",
        bg="#333333",
        fg=white,
        activebackground="#444444",
        activeforeground=white,
        padx=12,
        cursor="hand2",
    ).pack(side="right")

    for text, color in [("● Actual", blue), ("● Projected", yellow)]:
        tk.Label(head, text=text, bg=backgroundColor, fg=color, font=("Arial", 10)).pack(
            side="left", padx=10
        )

    def elapsed(value, roundUp=False):
        seconds = Decimal(value)
        minutes = int(seconds // 60)

        if roundUp and seconds % 60:
            minutes += 1
        return str(minutes)

    container = tk.Frame(panel, bg=backgroundColor)
    container.pack(fill="x")
    tableCanvas = tk.Canvas(
        container,
        bg=backgroundColor,
        highlightthickness=0,
        yscrollincrement=30,
        height=30 * min(6, len(plan["segments"])) + 30,
    )
    scrollbar = tk.Scrollbar(container, orient="vertical", command=tableCanvas.yview)
    tableCanvas.configure(yscrollcommand=scrollbar.set)

    if len(plan["segments"]) > 6:
        scrollbar.pack(side="right", fill="y")
    tableCanvas.pack(side="left", fill="x", expand=True)
    table = tk.Frame(tableCanvas, bg=backgroundColor)
    tableWindow = tableCanvas.create_window((0, 0), window=table, anchor="nw")
    tableCanvas.bind(
        "<Configure>", lambda event: tableCanvas.itemconfigure(tableWindow, width=event.width)
    )
    table.bind(
        "<Configure>", lambda event: tableCanvas.configure(scrollregion=tableCanvas.bbox("all"))
    )
    weights = [2, 4, 2, 2, 2]

    for column, weight in enumerate(weights):
        table.grid_columnconfigure(column, weight=weight, uniform="columns")
    headers = ["Switch at", "Brush preset", "Start (min)", "End (min)", "Duration (min)"]
    table.grid_rowconfigure(0, minsize=30)

    for column, title in enumerate(headers):
        tk.Label(
            table,
            text=title,
            bg=backgroundColor,
            fg=grey,
            font=("Arial", 10, "bold"),
            anchor="w",
            padx=12,
        ).grid(row=0, column=column, sticky="nsew")

    for index, (a, b, name, *_) in enumerate(plan["segments"]):
        start = Decimal(a)
        end = Decimal(b)
        when = origin + timedelta(seconds=float(start))
        brushTimeline.append((when, origin + timedelta(seconds=float(end)), name))
        duration = end - start
        rowBg = evenRow if index % 2 == 0 else oddRow
        table.grid_rowconfigure(index + 1, minsize=30)
        isLast = index == len(plan["segments"]) - 1
        cells = [
            (when.strftime("%H:%M:%S"), white, "normal"),
            (name, white, "bold"),
            (elapsed(start), white, "bold"),
            (elapsed(end, isLast), grey, "normal"),
            (elapsed(duration, isLast), grey, "normal"),
        ]
        brushRows[index] = []

        for column, (text, color, weight) in enumerate(cells):
            cell = tk.Label(
                table,
                text=text,
                bg=rowBg,
                fg=color,
                font=("Arial", 10, weight),
                anchor="w",
                padx=12,
            )
            cell.grid(row=index + 1, column=column, sticky="nsew")
            brushRows[index].append(cell)
            cell.bind("<Enter>", lambda event, i=index: highlightBrush(i))
            cell.bind("<Leave>", lambda event: highlightBrush(None))

    if len(plan["segments"]) > 6:
        optimizerUi.bindScrolling(container, tableCanvas, recursive=True)
    drawQe()


def showMarker(event, labels, line):
    canvas.delete("markerLabel")
    canvas.itemconfig(line, width=4)
    x = 110

    for text, color in labels:
        label = canvas.create_text(
            x,
            15,
            text=text,
            fill=color,
            font=("Arial", 11, "bold"),
            anchor="w",
            tags="markerLabel",
        )
        x = canvas.bbox(label)[2] + 15


def hideMarker(event, line):
    canvas.delete("markerLabel")
    canvas.itemconfig(line, width=2)


def updateMilestoneTable(currentMilestones, maxMilestones):
    resources = {
        "Graphite": "GRA",
        "Wax": "WAX",
        "Charcoal": "CHA",
        "Coffee": "COF",
        "Ink": "INK",
        "Marker": "MAR",
        "Acrylic": "ACR",
        "Spray": "SPR",
        "Photon": "PHO",
        "Gold Leaf": "GLF",
    }

    for widget in milestoneTable.grid_slaves():
        if int(widget.grid_info()["row"]) > 0:
            widget.destroy()
    row = 1

    for resource, abbreviation in resources.items():
        maximum = int(maxMilestones.get(resource, 0))
        current = int(currentMilestones.get(resource, 0))

        if maximum == 0:
            continue
        color = "#00ff88" if current == maximum else "#ff4444"
        tk.Label(
            milestoneTable,
            text=abbreviation,
            bg=backgroundColor,
            fg="white",
            font=("Arial", 10, "bold"),
        ).grid(row=row, column=0, pady=5)

        for col, value in enumerate([maximum, current], start=1):
            tk.Label(
                milestoneTable, text=value, bg=backgroundColor, fg=color, font=("Arial", 10)
            ).grid(row=row, column=col, pady=5)
        row += 1


def selectFile():
    global filePath, lastModified, lastRedraw
    chosen = filedialog.askopenfilename(filetypes=[("JSON Files", "*.json")])

    if chosen and chosen != filePath:
        filePath = chosen
        lastModified = lastRedraw = None
        resetGraphs()
        updateMilestoneTable({}, {})


def pollSave():
    """Advance the modification timestamp only after reading a complete save."""
    global lastModified

    if filePath:
        try:
            modified = os.stat(filePath).st_mtime_ns

            if modified != lastModified:
                with open(filePath, "r", encoding="utf-8-sig") as file:
                    data = file.read().strip()

                try:
                    saveData = json.loads(data, parse_float=Decimal)
                except json.JSONDecodeError:
                    saveData = json.loads(base64.b64decode(data), parse_float=Decimal)
                recordSave(saveData["state"])
                lastModified = modified
                showDashboard()
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as error:
            if sys.stderr is not None:
                print(f"Cannot read save: {error}", file=sys.stderr)
    root.after(1000, pollSave)


def getSaveContext():
    """The generation changes when the player switches saves or redraws."""
    return filePath, saveGeneration, lastRedraw


def openOptimizer():
    workerCommand = [sys.executable]

    if not getattr(sys, "frozen", False):
        workerCommand.extend(["-u", str(Path(__file__).resolve())])
    workerCommand.append("--optimizer")
    optimizerUi.openOptimizer(root, getSaveContext, applyPlan, centerWindow, workerCommand)


def centerWindow(window, width, height, parent=None):
    if parent is None:
        x = (window.winfo_screenwidth() - width) // 2
        y = (window.winfo_screenheight() - height) // 2
    else:
        parent.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    window.geometry(f"{width}x{height}+{x}+{y}")


def showDashboard():
    if welcomeFrame.winfo_manager():
        root.resizable(True, True)
        centerWindow(root, 1200, 780, parent=root)
        welcomeFrame.pack_forget()
        dashboard.pack(fill="both", expand=True)


def updateTimeline():
    if brushTimeline and showBrushes.get():
        drawBrushTimeline()
    root.after(1000, updateTimeline)


def classicButton(parent, text, command, fontSize, padding):
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg="#c0c0c0",
        fg="black",
        activebackground="#d4d4d4",
        activeforeground="black",
        font=("Arial", fontSize),
        relief="raised",
        borderwidth=3,
        padx=20,
        pady=padding,
        cursor="hand2",
        highlightthickness=0,
    )


def createWelcome():
    global welcomeFrame
    welcomeFrame = tk.Frame(root, bg=backgroundColor)
    welcomeFrame.pack(fill="both", expand=True)
    welcomeContent = tk.Frame(welcomeFrame, bg=backgroundColor)
    welcomeContent.pack(anchor="nw", padx=40, pady=40)
    tk.Label(
        welcomeContent,
        text=appName.upper(),
        bg=backgroundColor,
        fg="white",
        font=("Courier New", 20, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        welcomeContent,
        text="=" * 52,
        bg=backgroundColor,
        fg="#888888",
        font=("Courier New", 11),
        anchor="w",
    ).pack(fill="x", pady=(0, 20))
    tk.Label(
        welcomeContent,
        text=(
            "A brush optimization and tracking utility\n"
            "for Rejected Draft.\n\n"
            "This program helps you determine the best brush\n"
            "settings for long runs."
        ),
        bg=backgroundColor,
        fg="white",
        font=("Courier New", 11),
        justify="left",
        anchor="w",
    ).pack(fill="x", pady=(0, 10))
    tk.Label(
        welcomeContent,
        text="This application is entirely read-only.\nIt does not modify, overwrite, or interfere with your game save file.",
        bg=backgroundColor,
        fg="#00dd88",
        font=("Courier New", 10),
        anchor="w",
        justify="left",
    ).pack(fill="x", pady=(4, 25))
    classicButton(welcomeContent, "Select Save", selectFile, 10, 4).pack(anchor="w", pady=(0, 25))
    tk.Label(
        welcomeContent,
        text="-" * 52,
        bg=backgroundColor,
        fg="#666666",
        font=("Courier New", 11),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        welcomeContent,
        text="Made by Roomba chan\nPowered by cf40's brush optimizer\nMIT License",
        bg=backgroundColor,
        fg="#aaaaaa",
        font=("Courier New", 11),
        justify="left",
        anchor="w",
    ).pack(fill="x", pady=5)
    tk.Label(
        welcomeContent,
        text="-" * 52,
        bg=backgroundColor,
        fg="#666666",
        font=("Courier New", 11),
        anchor="w",
    ).pack(fill="x")


def createDashboard():
    global dashboard, panel, canvas, milestoneTable
    dashboard = tk.Frame(root, bg=backgroundColor)
    mainFrame = tk.Frame(dashboard, bg=backgroundColor)
    mainFrame.pack(fill="both", expand=True, padx=10, pady=10)
    graphFrame = tk.Frame(mainFrame, bg=backgroundColor)
    canvas = tk.Canvas(graphFrame, bg=backgroundColor, highlightthickness=0, closeenough=5)
    tableFrame = tk.Frame(mainFrame, bg=backgroundColor, padx=10, pady=10)
    tableFrame.pack(side="right", fill="y", padx=10)
    graphFrame.pack(side="left", fill="both", expand=True)
    panel = tk.Frame(graphFrame, bg=backgroundColor)
    canvas.pack(side="top", fill="both", expand=True)
    milestoneTable = tk.Frame(tableFrame, bg=backgroundColor)
    milestoneTable.pack(fill="x")

    for col, title in enumerate(["Milestones:", "Max", "Current"]):
        tk.Label(
            milestoneTable,
            text=title,
            bg=backgroundColor,
            fg="white",
            font=("Arial", 10, "bold"),
            width=12 if col == 0 else 8,
            anchor="w" if col == 0 else "center",
        ).grid(row=0, column=col, pady=5)
    classicButton(tableFrame, "Open Optimizer", openOptimizer, 12, 12).pack(fill="x", pady=(25, 15))
    controls = tk.Frame(tableFrame, bg=backgroundColor)
    controls.pack(fill="x")

    for label, variable, color, activeColor in [
        ("Softcaps", showSoftcaps, "#ff4444", "#ff4444"),
        ("Milestones", showMilestones, "#00ff88", "#00ff88"),
        ("Brush Strategy", showBrushes, "#ffffff", "#ffcc55"),
    ]:
        tk.Checkbutton(
            controls,
            text=label,
            variable=variable,
            command=drawQe,
            bg=backgroundColor,
            fg=color,
            selectcolor="#333333",
            activebackground=backgroundColor,
            activeforeground=activeColor,
            font=("Arial", 10),
            highlightthickness=0,
        ).pack(anchor="w", pady=2)
    canvas.bind("<Configure>", drawQe)
    canvas.bind("<Motion>", timelineHover, add="+")
    canvas.bind("<Leave>", lambda event: highlightBrush(None), add="+")


def startApp():
    global root, showSoftcaps, showMilestones, showBrushes
    root = tk.Tk()
    showSoftcaps = tk.BooleanVar(value=True)
    showMilestones = tk.BooleanVar(value=True)
    showBrushes = tk.BooleanVar(value=True)
    root.title(appName)
    centerWindow(root, 650, 500)
    root.resizable(False, False)
    root.configure(bg=backgroundColor)
    createWelcome()
    createDashboard()
    pollSave()
    updateTimeline()
    root.mainloop()


def runWorker(arguments):
    """Stream results down the parent's pipe, including in Windows windowed builds."""

    if sys.stdout is None and sys.platform == "win32":
        import _winapi
        import msvcrt

        handle = _winapi.GetStdHandle(-11)  # STD_OUTPUT_HANDLE inherited from Popen

        if not handle:
            return 1
        sys.stdout = os.fdopen(msvcrt.open_osfhandle(handle, os.O_WRONLY), "w", encoding="utf-8")
    if sys.stdout is None:
        return 1
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

    try:
        import softcapOptimizer

        softcapOptimizer.main(arguments, includePlans=True)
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
        print(f"Optimizer error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--optimizer"]:
        raise SystemExit(runWorker(sys.argv[2:]))
    startApp()
