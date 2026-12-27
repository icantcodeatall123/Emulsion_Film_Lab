<div align="center">
  <img src="media/icons/icon.svg" width="96" height="96" alt="Emulsion Film Lab Logo"><h1>Emulsion Film Lab</h1>
  <p>Turn scans of film negatives and slides into finished pictures, and keep track of your film, gear and chemistry.</p>
  <p><a href="https://github.com/icantcodeatall123/Emulsion_Film_Lab/releases/latest/download/EmulsionFilmLab-Setup.exe"><b>Download for Windows</b></a> · <a href="https://github.com/icantcodeatall123/Emulsion_Film_Lab/releases/latest">Release notes</a></p>

  [![CI](https://github.com/icantcodeatall123/Emulsion_Film_Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/icantcodeatall123/Emulsion_Film_Lab/actions/workflows/ci.yml)
  [![Release](https://img.shields.io/github/v/release/icantcodeatall123/Emulsion_Film_Lab)](https://github.com/icantcodeatall123/Emulsion_Film_Lab/releases)
  [![Downloads](https://img.shields.io/github/downloads/icantcodeatall123/Emulsion_Film_Lab/total)](https://github.com/icantcodeatall123/Emulsion_Film_Lab/releases)
  [![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)

  [![Platform](https://img.shields.io/badge/platform-linux%20%7C%20macos%20%7C%20windows-lightgrey)](#getting-started)
  [![Film](https://img.shields.io/badge/film-C41%20%7C%20B%26W%20%7C%20E6-red?logo=googlephotos&logoColor=white)](docs/PIPELINE.md)

  [![Python](https://img.shields.io/badge/python-3.13%2B-blue)](pyproject.toml)
  [![Rust](https://img.shields.io/badge/rust-negpy__core-orange?logo=rust)](negpy_core)
  [![GPU](https://img.shields.io/badge/GPU-WebGPU-005A9C)](docs/PIPELINE.md)
  [![Qt](https://img.shields.io/badge/UI-PyQt6-41CD52?logo=qt&logoColor=white)](https://www.riverbankcomputing.com/software/pyqt/)
  [![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
  [![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

  [![Stars](https://img.shields.io/github/stars/icantcodeatall123/Emulsion_Film_Lab?style=flat&logo=github)](https://github.com/icantcodeatall123/Emulsion_Film_Lab/stargazers)
  [![Contributors](https://img.shields.io/github/contributors/icantcodeatall123/Emulsion_Film_Lab)](https://github.com/icantcodeatall123/Emulsion_Film_Lab/graphs/contributors)
</div>

Emulsion Film Lab turns scans of film negatives and slides into finished pictures. It is a fork of [NegPy](https://github.com/marcinz606/NegPy) by marcinz606 and contributors, a tool made for film scans that does more than invert them. It models film and photographic paper, and adds the conveniences of a lab scanner. It runs on Linux, macOS and Windows. 

![The editor: an Ektar 100 frame from San Diego, with the Library on the left and the Tone tab on the right](docs/media/editor.webp)

| Light Table | Roll |
| --- | --- |
| ![The Light Table: the whole roll in rows](docs/media/light_table.webp) | ![The Roll tab: film setup and Roll Analysis](docs/media/roll.webp) |
| The whole roll at a glance, for sorting and picking. | One baseline for every frame of a roll. |
| **Develop** | **Inventory** |
| ![The Develop tab: tank, chemistry and development time](docs/media/develop.webp) | ![The Inventory tab: the Gear Bag with the built-in camera catalog](docs/media/inventory.webp) |
| Plan a development run, from tank to time. | Your gear, film stock and chemistry in one place. |

The [User Guide](docs/USER_GUIDE.md) covers every panel and control (the ⓘ on each panel opens it in the app). [PIPELINE.md](docs/PIPELINE.md) explains the math.

## Features

### Inventory

* **Gear Bag**: the cameras, lenses, flash units, filters and accessories you own. Every gear picker reads it.
* **Film Fridge**: the unexposed film you have in stock, with expiry dates, and each roll from the camera it is loaded in to its development.
* **Chemistry**: your mixed batches, how many rolls each has developed, and the development time the next roll needs.

### Conversion

* The orange mask is removed from each channel's own sensitometry: no camera profiles, no border color picking.
* The print is built in density space on an H&D curve (toe, straight section, shoulder) and graded in ISO-R points like darkroom paper.
* Auto Density and Auto Grade meter each frame to adjustable targets.
* Paper profiles from Ilford, Kodak, Foma and Fuji datasheets.
* Color negative, B&W and slide modes. Slides open as captured, with optional Auto Density and Auto Grade for faded film and HDR merging of bracketed exposures.

### Rolls

* The library is a list of rolls: imported folders, or virtual rolls built from any frames.
* Roll-wide defaults for film mode, crop, calibration, metering, raw decode, lens and metadata, with per-frame overrides.
* Roll Analysis gives every frame of a roll, or of a scene within it, the same baseline.
* Keep/reject triage, half-frame splitting, stitching, and search by metadata or (opt-in) content.

### Capture

* Film scanners: Plustek OpticFilm 8200i SE, 8200i, 8100 V2, 8300i SE, 7600i v1 and 7600i v2 over USB, Minolta DiMAGE Scan Elite 5400 and 5400 II over USB, Nikon Coolscan, Reflecta, Pacific Image, and anything SANE supports.
* Tethered camera scanning (macOS and Linux), including narrowband RGB captures with a [Scanlight](https://github.com/jackw01/scanlight) and a sub-pixel Trichrome merge ([guide](docs/CAMERA_SCANNING.md)).
* Flat-field correction, sensor calibration for narrowband light, and lens correction read from the file.
* Camera RAWs, TIFF, DNG, JPEG XL, Sony Pixel Shift ARQ and scanner formats such as Pakon, Coolscan NEF, Flextight FFF and Noritsu.

### Editing

* Dodge and burn with polygon, oval and card-edge masks, each with its own strength, feather, contrast grade and tone limit.
* Dust, hair and scratch removal: automatic, from the IR channel or painted, keeping the film grain.
* Darkroom tools: test strips, ring-around, step wedge, zone overlay, spot densitometer and zone placement.
* Contrast mask, tilt and swing, edge burn, filed carrier and print mats.
* Toners for B&W.
* GPU rendering through wgpu (Vulkan, Metal or DX12), and a multi-core CPU path in Rust that gives the same result.

### Output

* ICC color management, monitor profile detection and soft proofing.
* Export to JPEG, TIFF, PNG, WebP and JPEG XL, with borders, presets, contact sheets and [filename templates](docs/TEMPLATING.md).
* A flat 16-bit TIFF master for other editors, or a linear export that skips the pipeline.
* Gear and capture metadata written to EXIF and XMP.

### Your data

* Non-destructive: source files are never modified.
* Edits live in a local SQLite database keyed by file content, so files can move. Optional `.negpy` sidecars sit next to the scans.
* Undo history and named work prints survive a restart.
* [Keyboard shortcuts](docs/KEYBOARD.md) can be remapped.

## Getting started

### Windows

1. Download **[EmulsionFilmLab-Setup.exe](https://github.com/icantcodeatall123/Emulsion_Film_Lab/releases/latest/download/EmulsionFilmLab-Setup.exe)** (Windows 10 or 11, 64-bit). The link always gets the newest version.
2. Run it. It installs for your user account, with no administrator prompt, and adds a Start menu shortcut. The installer is not code-signed, so Windows SmartScreen can say that it "protected your PC". Click **More info**, then **Run anyway**.
3. Open Emulsion Film Lab from the Start menu.

After that, nothing needs a manual download. Emulsion Film Lab checks for a new version at startup and every hour. When one is out, a window shows its release notes: **Install Update** downloads it, closes the app, installs it and opens the new version. After **Later**, the green dot on ⋯ and **Update to vX.Y.Z…** in its Help menu open the window again. To remove the app, use Windows Settings, Apps, Installed apps.

Plustek OpticFilm scanners need the WinUSB driver, installed with [Zadig](https://zadig.akeo.ie/) in place of the SilverFast driver. See [PLUSTEK_WINDOWS.md](docs/PLUSTEK_WINDOWS.md). The DiMAGE Scan Elite 5400 and 5400 II need the same, see [DIMAGE5400.md](docs/DIMAGE5400.md). Camera scanning is not available on Windows.

### From source (Linux, macOS and Windows)

[CONTRIBUTING.md](CONTRIBUTING.md#development-setup) has the steps: install `uv` and `rustup`, then run `make install` and `make run`.

Optional, for SANE and camera scanning:
```
sudo apt install libsane        # Debian/Ubuntu
sudo pacman -S sane libgphoto2  # Arch
brew install sane-backends libgphoto2  # macOS, with Homebrew
```

`build.py` makes an AppImage on Linux and a DMG on macOS. For the DMG, set `NEGPY_MACOS_ARCH=x86_64` (Intel) or `NEGPY_MACOS_ARCH=arm64` (Apple Silicon).

### Nix

```bash
nix run github:icantcodeatall123/Emulsion_Film_Lab
```
Or add it as a flake input:
```nix
{
  inputs.negpy.url = "github:icantcodeatall123/Emulsion_Film_Lab";
  outputs = { self, nixpkgs, negpy, ... }: {
    # negpy.packages.<system>.default
  };
}
```

### Releases

To publish a new Windows version:

1. Set the version in `VERSION`.
2. Run `uv run python build.py`. It builds the app and, with [NSIS](https://nsis.sourceforge.io/) installed, the installer `dist/EmulsionFilmLab-Setup.exe`.
3. Commit, tag `vX.Y.Z`, and push both.
4. Publish a GitHub release for the tag, marked latest, with that installer. The download link above needs its name. Every running copy finds the release within the hour and opens the update window.

## Data location

Everything is in `Documents/Emulsion Film Lab`. On Windows, if that folder is blocked, Emulsion Film Lab asks for another and suggests Local AppData. `NEGPY_USER_DIR` overrides both.

* `edits.db`: your edits.
* `settings.db`: app settings.
* `cache/`: thumbnails. Safe to delete.
* `export/`: default export folder.
* `icc/`: paper and printer profiles.
* `override.toml`: startup overrides (below).

## Troubleshooting

If Emulsion Film Lab crashes on startup or renders wrong, edit `override.toml` (written on first run). Most `[performance]` values are also in Preferences (`Ctrl + ,`), but the file wins.

```toml
[rendering]
# Options: "auto", "vulkan" (Linux/Win), "dx12" (Win), "metal" (macOS), "cpu"
backend = "vulkan"

[display]
# Qt scene-graph backend. Options: "auto", "vulkan", "d3d12", "metal", "opengl", "software"
qt_rhi_backend = "auto"

# Window system plugin (Linux only). Options: "auto", "xcb", "wayland"
qt_platform = "auto"

[performance]
# Cap GPU texture size in pixels — useful on low-VRAM cards. "auto" = no limit.
max_texture_size = "auto"

# Force HQ preview on/off. Uncomment to override saved preference.
# force_hq_preview = false

# Long edge of the interactive preview in pixels (512-8192). Higher is a sharper
# canvas and more VRAM per frame.
# preview_render_size = 1600

# Preview cache size — keeps recently-viewed photos in memory for instant navigation.
# Lower these on low-RAM machines. Uncomment to override defaults (~1.2 GB / 8 photos).
# preview_cache_max_bytes = 1200000000
# preview_cache_max_entries = 8

[logging]
# "debug", "info", "warning", "error"
level = "info"
```

`backend = "cpu"` turns GPU rendering off if the GPU backend crashes.

## More

* [Roadmap](docs/ROADMAP.md)
* [Changelog](docs/CHANGELOG.md)
* [Contributing](CONTRIBUTING.md)

## License

[GPL-3](LICENSE).

## Support

If you like Emulsion Film Lab, buy me a roll of film so I have more test data :)

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/marcinzawalski)
