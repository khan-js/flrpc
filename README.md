<div align="center">

# FLRPC: FL Rich Presence

**Show what you're making in FL Studio on your Discord profile.**

Project name · Tempo (BPM) · Time signature · Playing / Cooking / Idling

[![Download](https://img.shields.io/badge/Download-flrpc.exe-f7931e?style=for-the-badge&logo=github)](https://github.com/YOUR_USERNAME/flrpc/releases/latest)
[![Discord](https://img.shields.io/badge/Discord-Join%20Community-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.gg/ycZNxqDXve)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](LICENSE)

</div>

---

## ✨ Features

- 🎶 **Project name** read from the FL Studio window title
- 🥁 **Tempo (BPM)** and **time signature** read from your `.flp` file, updated when you save
- 🎧 **Live status:** *Cooking (Playing)*, *Cooking*, or *Idling*, based on audio output and window focus
- 🔘 **"Join Discord Community" button** on your profile (can be turned off)
- 🧊 **Runs quietly** in the system tray
- 🔒 **Privacy toggles:** hide your project name or BPM from the tray menu
- 🔄 **Auto-reconnect** when Discord or FL Studio is closed and reopened
- 🪵 **Error log** you can open from the tray (`View Error Log`)

---

## 🚀 Quick Start

1. Download **`flrpc.exe`** from the [latest release](https://github.com/YOUR_USERNAME/flrpc/releases/latest).
2. Double-click it. A tray icon appears in the bottom-right of your taskbar.
3. Open FL Studio and make some music. Your Discord profile will update automatically.

No Python, no setup, and no Discord developer account needed.

> **Requirements:** Windows 10 or 11, the **Discord desktop app** (the browser version doesn't support Rich Presence), and FL Studio 2023 or newer.

### ⚠️ "Windows protected your PC" warning

Because flrpc is a free, unsigned app, Windows SmartScreen may show this the first time you run it:

1. Click **More info**
2. Click **Run anyway**

This is normal for independent software. You can review the full source code in this repository.

---

## 🖥️ Using flrpc

Right-click the tray icon to access the menu:

| Menu item | What it does |
|-----------|--------------|
| **Status** | Shows the current state (disabled line, for information only) |
| **Hide Project Name** | Replaces your project name with *Secret Project* |
| **Hide Tempo (BPM)** | Removes the BPM from your status |
| **Join Discord Server** | Opens the flrpc community in your browser |
| **View Error Log** | Opens `fl_rpc_error.log` |
| **Reload config.json** | Applies changes you made to the config file |
| **Quit** | Closes flrpc |

The tray icon turns **red** if something needs attention. Open **View Error Log** for details.

### Start with Windows (optional)

1. Press `Win + R`, type `shell:startup`, and press Enter.
2. Right-click `flrpc.exe` → **Show more options** → **Send to** → **Desktop (create shortcut)**.
3. Move the shortcut into the Startup folder.

---

## ⚙️ Advanced Configuration

Most people never need this. To customize flrpc, create a `config.json` file in:

```
%APPDATA%\flrpc\config.json
```

Paste that path into the File Explorer address bar to open the folder. The file is created with defaults the first time flrpc runs, so you can edit it directly.

| Option | Default | Description |
|--------|---------|-------------|
| `details_format` | `"Working on {project}"` | Top line of your status. `{project}` is replaced by the project name |
| `status_text` | `Cooking (Playing)` / `Cooking` / `Idling` | Labels for each state |
| `show_discord_button` | `true` | Show or hide the Discord button |
| `discord_button_label` | `"Join Discord Community"` | Button text (max 32 characters) |
| `discord_invite_url` | `https://discord.gg/ycZNxqDXve` | Link used by the button and tray menu |
| `hide_project_name` | `false` | Start with project name hidden |
| `hide_bpm` | `false` | Start with BPM hidden |
| `audio_detection` | `true` | Detect playback via Windows audio output |
| `update_interval_seconds` | `15` | How often presence refreshes (minimum 15) |
| `project_folders` | `[]` | Extra folders to search for `.flp` files |
| `log_level` | `"INFO"` | `DEBUG`, `INFO`, `WARNING`, or `ERROR` |

After editing, click **Reload config.json** in the tray menu. You don't need to restart the app.

<details>
<summary><b>Example config</b></summary>

```json
{
  "details_format": "Making beats in {project}",
  "show_discord_button": true,
  "hide_bpm": false,
  "project_folders": ["D:\\Music\\FL Projects"]
}
```

</details>

---

## 🛠️ Troubleshooting

| Problem | Solution |
|---------|----------|
| Red tray icon | Right-click → **View Error Log** and read the most recent entry |
| Status stuck on *Waiting for Discord...* | Make sure the **Discord desktop app** is open (not the browser) |
| Nothing shows on my profile | In Discord: **Settings → Activity Privacy → Share my detected activity** should be on |
| I can't see my own button | Discord hides your own Rich Presence buttons from you. Check the card from another account |
| Project name shows *Untitled Project* | Save your project at least once so it has a name |
| No BPM or time signature | Save the project. If it's in an unusual folder, add that folder to `project_folders` |
| Always *Cooking*, never *Playing* | Some ASIO or exclusive audio drivers don't appear in the Windows mixer. Set `audio_detection` to `false` if needed |
| `config.json` error in the log | Check the JSON syntax (quotes and commas), or delete the file to reset to defaults |
| Antivirus flags `flrpc.exe` | A common false positive for PyInstaller builds. Add an exception or build from source |

Still stuck? Ask in the community: **https://discord.gg/ycZNxqDXve**

---

## 🧑‍💻 For Developers

<details>
<summary><b>Run from source</b></summary>

Requires Python 3.10+.

```bash
git clone https://github.com/YOUR_USERNAME/flrpc.git
cd flrpc
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

</details>

<details>
<summary><b>Build a standalone .exe</b></summary>

```bash
pyinstaller --onefile --noconsole --name flrpc --collect-all pyflp --hidden-import pystray._win32 --hidden-import win32timezone main.py
```

The executable is created at `dist\flrpc.exe`.

</details>

<details>
<summary><b>Use your own Discord application</b></summary>

If you fork flrpc and want your own app name and images:

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create a new application.
2. Copy the **Application ID** from *General Information*.
3. Under *Rich Presence → Art Assets*, upload images with these keys (lowercase): `fl_studio`, `playing`, `cooking`, `idle`.
4. In `main.py`, replace the value of `DEFAULT_CLIENT_ID` with your Application ID.

</details>

---

## 🤝 Community & Support

Join the Discord for help, feature requests, and release announcements:

**👉 https://discord.gg/ycZNxqDXve**

Found a bug? Open an [issue](https://github.com/YOUR_USERNAME/flrpc/issues) and attach the contents of `fl_rpc_error.log`, with any personal paths removed.

---

## 📄 License

Released under the [MIT License](LICENSE).

<div align="center">

Made for producers, by producers. 🎵

</div>
```
