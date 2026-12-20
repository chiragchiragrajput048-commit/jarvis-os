# Zypher Code AI Voice Assistant

Open-source (MIT), minimalist desktop voice, text, and screen automation assistant with a customizable always-on-top **Companion Dot**.

## Key Features

1. **"Show Once, Repeat Forever" (Voice Macro Recorder):**
   - Say `"ye record karo"` (or press `Ctrl+Shift+R`, or right-click the dot → `Record Macro`), perform your morning routine once, then say `"stop recording"` / `"save as work mode"`.
   - Next time, just say **`"Work mode on"`** to replay your saved routine locally in seconds (stored in `backend/macros.json`).
2. **PC "Circle to Ask" (Instant Screen X-Ray):**
   - Press **`Ctrl+Shift+X`**, right-click the dot → `Circle to Ask`, or say `"circle to ask"`.
   - Circle or drag around any area (code error, PDF, English article, Excel sheet) and pick **`Explain in Hindi`**, **`Fix Error`**, **`Summarize`**, or ask anything.
   - Answers pop up right next to your selection with **`Copy`** and **`Type Fix`** (types the corrected code straight into your active window).
3. **"Guide Me" Spotlight Mode (On-Screen Teacher):**
   - Say `"Guide me: where is Dark mode?"` or `"mujhe settings kahan hai dikhao"`, or right-click the dot → `Guide Me...`.
   - Highlights each target button/menu with a smooth, **click-through breathing spotlight ring** and a step-by-step coach card (`Back`, `Next`, `Done`) so you can click the real button right through the spotlight.
4. **Customizable Floating Companion Dot:**
   - Freely draggable anywhere on your desktop (optional `Snap to screen edges` toggle, `OFF` by default).
   - Live customization in **Settings → Companion Dot**: Size (`36–88px`), Shape (`Circle` / `Rounded` / `Pill`), Color Theme (`Obsidian` / `Pearl` / `Slate` / `Sage` / `Rosewood`), Expression (`Pill Eyes` / `Mini Dots` / `Core Dot`), Opacity, Action Captions, and `Reset position`.
5. **Instant Offline PC Automation:**
   - English, Hindi & Hinglish commands work instantly with zero latency: open apps/websites, search Google or YouTube, type text (Unicode/Hindi safe), scroll, adjust volume, copy/paste, shortcuts, and system info.
6. **Safety & Privacy First:**
   - Global **`Esc × 2`** emergency stop, top-left mouse fail-safe, approval gate before destructive commands, and zero mic/screen capture when toggled OFF.

## Quick Start

- **Windows:** Double-click `scripts\start.bat`
- **macOS / Linux:** `chmod +x scripts/start.sh && ./scripts/start.sh`

Open **`http://localhost:5173`** or simply click the **Companion Dot** in the corner of your screen.

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl + Shift + Space` (`Cmd + Shift + Space`) | Toggle voice listening globally |
| `Ctrl + Shift + X` (`Cmd + Shift + X`) | Open **Circle to Ask** (Screen X-Ray) |
| `Ctrl + Shift + R` (`Cmd + Shift + R`) | Start / stop & save a voice macro routine |
| `Esc` × 2 (within 1s) | Emergency stop (cancels voice, overlays, macros & queued actions) |

## Hosting & Installable PWA (GitHub Pages)

The frontend is fully configured as an installable **Progressive Web App (PWA)** with subpath-safe relative URLs (`base: "./"`), web app manifest, maskable/iOS icons, offline fallback page, and a ready-to-run GitHub Actions workflow (`.github/workflows/deploy-pages.yml`).

1. Create a new GitHub repository and push this project to the `main` branch (`backend/.env`, `backend/macros.json`, `backend/.dot_state.json`, and `backend/.last_organize.json` are already gitignored).
2. In your GitHub repo, open **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.
3. Wait for the **Deploy Zypher Code PWA to GitHub Pages** action to finish — your hosted HTTPS URL will be live and installable from Chrome, Edge, Android, and iOS.

> **Note:** The hosted web PWA serves the UI shell and offline assets directly from GitHub Pages. Full local PC control (mouse, keyboard, floating companion mascot, local files) runs when paired with the local `backend/` server on your machine (`scripts\start.bat` or `scripts/start.sh`).

## License

MIT — see [LICENSE](LICENSE).
