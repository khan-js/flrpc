# FL Studio Discord Rich Presence

A lightweight Windows tray app that shows your FL Studio activity on Discord:
project name, tempo (BPM), time signature, and whether you're **Cooking (Playing)**,
**Cooking**, or **Idling**, with an optional **Join Discord Community** button.

> 💬 **Community & support:** https://discord.gg/ycZNxqDXve

## Features

- Reads the project name from the FL Studio window title (`FL64.exe` / `FL.exe`), falls back to *Untitled Project*
- Finds the `.flp` (Image-Line registry → Windows Recent → project folders) and reads **Tempo** and **Time Signature** with `pyflp`; re-reads whenever you save
- Active/idle detection using audio output (`pycaw`, optional) and window focus
- Clickable *Join Discord Community* button (toggle in `config.json`)
- Tray menu: Status, Hide Project Name, Hide Tempo (BPM), Join Discord Server, View Error Log, Reload config.json, Quit
- Red warning badge on the tray icon on config/connection errors; everything is logged to `fl_rpc_error.log`
- Silently waits and reconnects when Discord or FL Studio are closed/restarted

## Requirements

- Windows 10/11, Python 3.10+ (only if running from source)
- Discord **desktop** app (not the browser version)

## Setup

### 1. Create the Discord application

1. Go to <https://discord.com/developers/applications> → **New Application**.
2. Name it **FL Studio**. This name appears as *"Playing FL Studio"* on your profile.
3. On **General Information**, copy the **Application ID**. This is your Client ID.
4. Open **Rich Presence → Art Assets** and upload images with these keys:

   | Key         | Used for                       |
   |-------------|--------------------------------|
   | `fl_studio` | Large image                    |
   | `playing`   | Small image – Cooking (Playing)|
   | `cooking`   | Small image – Cooking          |
   | `idle`      | Small image – Idling           |

   Asset keys must be lowercase. New assets can take a few minutes to appear.

### 2. Configure the app

```bash
copy config.example.json config.json
```

Edit `config.json` and set `client_id`. Key options:

| Option | Description |
|--------|-------------|
| `client_id` | Your Discord Application ID (required) |
| `details_format` | Top line. `{project}` is replaced by the project name |
| `status_text` | Text for `playing` / `cooking` / `idle` |
| `large_image_key`, `small_image_keys` | Asset keys from the Developer Portal |
| `show_discord_button` | `true`/`false`: show the Discord button on your card |
| `discord_button_label`, `discord_invite_url` | Button text and link (default `https://discord.gg/ycZNxqDXve`) |
| `hide_project_name`, `hide_bpm` | Start with these hidden (also toggleable from the tray) |
| `audio_detection` | Use Windows audio output to detect playback |
| `update_interval_seconds` | Presence refresh rate (minimum 15) |
| `project_folders` | Extra folders to search for `.flp` files |

Use the tray's **Reload config.json** after editing; no restart needed.

### 3. Run from source

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Build a standalone .exe

```bash
pip install -r requirements.txt
pyinstaller --onefile --noconsole --name FL-Studio-RPC --collect-all pyflp --hidden-import pystray._win32 --hidden-import win32timezone main.py
```

The executable is created at `dist\FL-Studio-RPC.exe`. Put `config.json` **next to the .exe**;
`fl_rpc_error.log` is also written there. To start with Windows, press `Win+R`, run `shell:startup`,
and drop a shortcut to the .exe in that folder.

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Red tray icon / "Missing or invalid Discord Client ID" | Check `client_id` in `config.json` (numbers only), then **Reload config.json** |
| "Invalid config.json" | Fix JSON syntax (quotes, commas). Validate at any JSON linter |
| Nothing on my profile | Discord desktop must be running; enable *User Settings → Activity Privacy → Share detected activity* |
| I can't see my own button | Discord hides your own Rich Presence buttons from you; check with another account |
| Images missing | Asset keys must match exactly; wait a few minutes after uploading |
| No BPM / time signature | Save the project at least once. Check **View Error Log** for ".flp not found" or read errors; add your folder to `project_folders` |
| Always "Cooking", never "Playing" | ASIO/exclusive audio drivers may not show up in Windows' mixer. Use FL's shared-mode output or set `audio_detection` to `false` |
| Antivirus flags the .exe | Common false positive with PyInstaller one-file builds; build from source yourself |

All errors are written to `fl_rpc_error.log` (tray → **View Error Log**).

## Support

Join the community for help and updates: **https://discord.gg/ycZNxqDXve**

## License

MIT, see [LICENSE](LICENSE).
