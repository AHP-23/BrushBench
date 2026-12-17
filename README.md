# Brush Bench

---

## About

Brush Bench is a companion application built for the idle game **Rejected Drawing (v0.9782)**.

This application does **NOT** write anything to your save file. It is a purely visual helper.

Given a Rejected Drawing save file, Brush Bench can:

- Track your pending QE production in real time through an interactive graph.
- Track your conceptual milestones throughout your current run.
- Calculate which softcap to aim for based on your own time-wasting decisions.
- Determine the optimal brush strategy for your chosen softcap.
- Predict what your QE production graph will look like in the future.

Special thanks to **cf40** on the KuzziGames Discord for allowing me to use his brush optimizer calculator.

> **P.S.** *I highly suspect the application will stop working correctly once double brushes come into play. Unfortunately, I haven't unlocked them yet, so I cannot address this issue at the moment.*

---

# Screenshots

<p align="center">
  <img src="images/dashboard.png" width="59%" align="top">
  <img src="images/optimizer.png" width="39%" align="top">
</p>

---

# How to download

The source code is available in this repository. Regardless of how you choose to download Brush Bench, you're welcome to look through the code.

If getting the application to work becomes too complicated, another member of the KuzziGames Discord community, **snoɯʎuouǝɥd**, maintains a web-based version of the brush calculator, available at [rd-brush-optimizer.minya.ninja](https://rd-brush-optimizer.minya.ninja/).

## The quick and easy way (Windows only)

WIP
Windows defender believes the exe is a danger to the computer.
I do not want people to worry about the integrity of their machine so for now this option is diseabled

## For everyone else

Brush Bench can also be run directly from its Python source code.

### 1. Download the source code

Clone the repository if you know how, or simply [click here to download it as a ZIP file](https://github.com/ahp-23/BrushBench/archive/refs/heads/main.zip).

### 2. Extract the ZIP file

Extract it anywhere you want, but remember the folder location.

### 3. Install Python

Download and install [Python 3.10 or newer](https://www.python.org/downloads/).

Windows users should enable **Add Python to PATH** during installation if prompted.

Linux users may already have Python installed.

### 4. Open a terminal

Open a terminal inside the extracted folder containing `brushBench.py`.

- **Windows:** Right-click an empty area inside the folder and select **Open in Terminal**.
- **Linux:** Right-click inside the folder and select **Open in Terminal**, if available.
- **macOS:** Open Terminal, type `cd` followed by a space, drag the extracted folder into the terminal and press Enter.

### 5. Install NumPy

Copy and paste the appropriate command into your terminal and press Enter.

**Windows**

```powershell
python -m pip install numpy
```

**macOS (using Python from python.org)**

```bash
python3 -m pip install numpy
```

**Linux (Ubuntu/Debian)**

```bash
sudo apt install python3 python3-numpy python3-tk
```

You only need to complete this step once.

### 6. Launch Brush Bench

Once the installation is complete, enter the following command.

**Windows**

```powershell
python brushBench.py
```

**Linux and macOS**

```bash
python3 brushBench.py
```

Select your game save file and enjoy!

---

**For all future launches, you only need to repeat step 6 from a terminal opened inside the Brush Bench folder.**
