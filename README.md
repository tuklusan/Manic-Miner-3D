# Manic Miner 3D — Isometric remake for the 48K ZX Spectrum

Manic Miner 3D is an unofficial remake of Matthew Smith's [1983 platform game](https://worldofspectrum.net/item/0003012/) for the Sinclair ZX Spectrum. At SANYALnet Labs, we rebuilt all 20 caverns with isometric 3D graphics.

![Manic Miner 3D ZX Spectrum gameplay showing Miner Willy meets the Kong Beast in black and white](MM3D-RC7-hero-Kong-3x.png)

We wrote a new graphics engine in Z80 assembly language to draw the game in black and white, with platforms that have height and depth. Willy still moves left and right, jumps, collects keys and dodges guardians, just as before. The change of perspective has done absolutely nothing to improve his working conditions.

We redesigned the opening, replaced the in-game music and adapted the [original ending](https://skoolkid.github.io/manicminer/dec/reference/facts.html) to use black-and-white flashes in place of the original color effects. The game is designed for the 48K ZX Spectrum, and we have tested it from start to finish in the [Fuse ZX Spectrum emulator](https://fuse-emulator.sourceforge.net/). This 8-bit computer still has only 48K of RAM, which is a rather unforgiving budget for an extra dimension.

## How to build your Manic Miner 3D TZX

You need Python 3, our little Python script and your own copy of the original Manic Miner tape in TZX format. The script also accepts a ZIP file containing that tape, with no additional Python packages to install.

### 1. Install Python

If you don't have a recent version of Python 3, download and install it from the official website:

https://www.python.org/downloads/

### 2. Download the Python tape builder

Open [build_mm3d.py](https://github.com/tuklusan/Manic-Miner-3D/blob/main/build_mm3d.py) and use GitHub's download button to save the file to your computer.

### 3. Get your original Manic Miner tape

We tested the script with a copy of the original Manic Miner tape from World of Spectrum, in an archive called `ManicMiner.tzx.zip`:

https://worldofspectrum.net/pub/sinclair/games/m/ManicMiner.tzx.zip

Our test ZIP is 14,220 bytes and contains a 33,205-byte file named `Manic Miner.tzx`. You can leave the tape inside the ZIP. Please use a copy you have permission to use for this purpose.

### 4. Build the tape

Save the script and your original Manic Miner file in the same folder, then open a terminal or command prompt in that folder.

If you have the ZIP file, type this command and press Enter:

```bash
python build_mm3d.py ManicMiner.tzx.zip
```

If you have the extracted TZX file, use this command instead:

```bash
python build_mm3d.py "Manic Miner.tzx"
```

Use the actual name of your file if it differs from the example. Keep the quotation marks around names that contain spaces. If your computer uses `python3` or `py -3` to run Python 3, use that in place of `python`.

The script checks the parts of the original tape that it needs, builds the new game and checks the result before saving it. It creates this file in the current folder:

```text
Manic-Miner-3D-48K.tzx
```

On completion, the script displays the file size of 35,363 bytes and its SHA-256 checksum, which is a digital fingerprint of the result. The script reads your original tape without editing it. A successful build will replace any existing file with the output name, so save a copy of that file first if you want to keep it. Once the script and the original tape are on your computer, the build runs without an internet connection.

### 5. Play on a ZX Spectrum emulator

Load the new TZX file in a ZX Spectrum emulator configured for the 48K model, then press Enter when prompted. Use Q to move left, P to move right and Space to jump.

## Help with the tape builder

Run the script without any arguments to display its help text:

```bash
python build_mm3d.py
```

The builder accepts supported TZX tapes, but not the TAP file format. If it rejects your tape, check that you have a compatible version of the original game. The checks are based on the contents rather than the filename, so giving the wrong tape the right name will accomplish precisely nothing.

## Manic Miner 3D gameplay

The animation below shows the last three caverns in real time: Amoebatrons' Revenge, Solar Power Generator and The Final Barrier. It includes the complete celebration and five more seconds after Willy returns to Central Cavern. The game and GIF contain flashing images. If you'd rather find out what happens at the end by playing the game, stop scrolling here.

![Monochrome gameplay of the last three caverns of Manic Miner 3D, the ending and return to Central Cavern](MM3D-RC7-last-three-caverns.gif)

## A note from SANYALnet Labs

We owe a great deal to Matthew Smith and the game he created. The finished tape is not included in this repository.

Rights to the original game and other third-party material remain with their respective owners. We have yet to confirm permission to distribute some of the music and artwork. Please respect those rights when using or sharing the game.

## AI Disclosure

We greatly appreciate the AI assistance we received during development, which saved us a great deal of time and manual work.
