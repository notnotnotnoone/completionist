# Proof — GIF slots + pipeline-rendered stills

`stills/` holds real output of the production glass pipeline, rendered headlessly:
`CompletionistRenderer.exe --still-capture --capture-dir <dir>` produces
`doc-light/dark.png` (procedural backdrops) and `glass-light/dark.png` (blur +
lens + tint through the actual shaders). No window, no screen recorder, no
typing needed. These prove the material. Live in-app captures replace them
when available.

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
