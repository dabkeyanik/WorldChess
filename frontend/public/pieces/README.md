# Custom piece images

There are two ways to use custom piece graphics with the "Images" theme in
the piece-theme picker (top of the page):

1. **Upload from the UI (recommended)** — select the "Images" theme, click
   "Upload Piece Folder", and pick a folder containing your piece PNGs. They
   are matched by filename, stored in your browser (IndexedDB), and used
   immediately — no server restart needed.
2. **Drop files in this folder** — files placed here are served as static
   fallbacks for any piece not covered by an uploaded image.

Files must be named `{color}-{type}.png`, 12 total:

```
white-pawn.png    black-pawn.png
white-knight.png  black-knight.png
white-bishop.png  black-bishop.png
white-rook.png    black-rook.png
white-queen.png   black-queen.png
white-king.png    black-king.png
```

Square images work best (transparent background recommended). Any size is
fine — they're scaled to fit the board squares automatically.

If a file is missing, the board automatically falls back to the matching
Unicode chess symbol.
