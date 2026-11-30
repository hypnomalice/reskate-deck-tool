# Using Deck Tool 2.1.0

1. Install SDEC 3.6.1 or newer and keep one copy enabled first in ReSkate's mod list.
2. Download and run **ReSkate.Deck.Tool.exe** from [GitHub Releases](https://github.com/hypnomalice/reskate-deck-tool/releases/latest).
3. Add a deck and choose its effect in **Info**. Add images in **Artwork**. Save the project to keep settings and image paths.
4. Choose **Mod ZIP**, **Install to game**, or **FBMOD**, then use **Export deck** for the selected deck or **Export pack** for the full project. ZIP and direct installation ask for your game folder and a compatible Studio reskate_cli.exe on first use. The compiler must support `--board-loader-from-core` and is installed separately.
5. Import the ZIP with the launcher, or close the game/launcher and use direct installation. Enable the exported pack alongside SDEC.

For Shaker in Glass, choose a background and one to three PNG pieces. Set each piece's width, relative weight, collision shape and optional acrylic rim. Background blur and equipped grip tape are optional. PNG transparency defines an outline collision; a square image can use Rectangle. Pieces collide on one plane.

Use **All decks** to open the Project Library. Select a deck for a live preview, then choose **Edit this deck** or double-click its tile. The library keeps its search and scroll position when you return to the editor.

Use **Shake** to see movement, **Pause** to inspect a pose, **Dim art** to see clear rims, and **Reset** to restart the preview simulation. Save and reopen to retain piece settings and the grip choice. Pieces hidden by reducing the count stay in the project and are left out of the export.

A deck ZIP contains native content and settings, not another copy of SDEC or a separate physics plugin. Share that ZIP with recipients who have the required core. They do not need the tool or compiler.

File > Convert older packs for SDEC creates content-only copies and preserves originals. Disable the older bundled versions after conversion to avoid duplicate shared effects. SDEC does not bypass the launcher's mod conflict rules.

Preview lighting, glass reflections and shape are approximate. Check authored decks in ReSkate before sharing. Transparent-deck FitCheck capture remains a known limitation.

## Per-layer holographic parallax (1.11.0)

In **Effects → Parallax layer finishes**, choose Normal or Holographic for each image layer. Strength is independent for every layer. Light artwork keeps dark backing normal; Whole layer coats all visible artwork; Mask PNG uses white, black and grey for full, zero and partial foil. The mask follows that layer’s placement. Use SDEC 3.6.0 or newer. See [the full guide](per-layer-holographic.md).

## Disc Tattoo

Select **Disc Tattoo** in **Info**, then choose Full disc or Corner disc in **Effects**. Set the disc colour, artwork softness and foil strength. A foil mask follows artwork placement. White shows full foil, black suppresses foil and grey gives partial foil. Full discs offer a choice of centre hub. Focused Reflections gives a sharper highlight and clearer artwork in bright rainbow bands. Use **Artwork visibility** to choose when the print appears and **Invert artwork colours** to reverse its tones.

For depth, choose **Depth mask** under **Effects** and upload or auto-generate a map under **Artwork**. Set the range in millimetres and choose whether white or black is foreground. Orbit the 3D board to check the foil and apparent depth.

## Liquid in Glass

Choose Glass, then Liquid in glass. The editor uses the artwork as the bottom label and offers liquid colour, opacity, viscosity and rim width. Use File → Enable legacy effects to show CD Hologram [Legacy] and Liquid Bottle [Legacy] in the effect picker. Existing projects open with their saved effect.
