# Proof: real pixels, no mockups

`stills/popup-glass-light.png` and `stills/popup-glass-dark.png` show the
actual suggestion list. Same words, layout engine, text renderer, blur, tint,
and shaders as the shipping product, rendered headlessly
(`CompletionistRenderer.exe --still-popup --capture-dir <dir>`) over a
procedural backdrop. Only the wallpaper is synthetic.

`stills/glass-light.png` and `stills/glass-dark.png` show the glass material
alone (blur, lens, and tint, no text) from the same pipeline
(`--still-capture`). `stills/doc-light.png` and `stills/doc-dark.png` are the
backdrops they were shot over.

GIF slots (live use, 20 sec each):

Filenames (exact, lowercase). SVG hero/workflow stay as fallbacks so the README reads fine with zero GIFs.

| # | File | What to show (20 sec each) | How |
|---|---|---|---|
| 1 | `01-notepad-tab.gif` | Notepad: type `I'd like to kno` → popup → `Tab` accepts `know` | Manual capture while away OR `tip\tests\tsf_e2e.ps1` (steals focus — run only when away) |
| 2 | `02-silent-fields.gif` | Browser: types in text field shows popup, password/URL bar stays silent | Manual screen record, 900px wide max |
| 3 | `03-keyboard-list.gif` | Win+Space list showing Completionist keyboard | 10-sec clip or static PNG |
| 4 | `04-tray-viewer.gif` | Tray → viewer: words learned, stats, settings (key never shown back) | Manual |

Rules: GIFs play on GitHub, SVG animation does not — keep the `.svg` sources. Max ~5 MB each, 900px content width, alt text stays in README. Nothing here ships until you approve.

Existing harness output (if any) lives in `tip\out\shots` — run `scripts\capture-proof.ps1 -CollectOnly` to copy whatever is there into this folder without touching focus, UAC, or settings.
