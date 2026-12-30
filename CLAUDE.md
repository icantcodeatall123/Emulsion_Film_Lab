# CLAUDE.md

Guidance for Claude Code in this repository. It holds rules and traps the code does not show; read the code for how a module works.

> **Keep this file current.** A change that alters stage order, the feature pattern or the commands updates it in the same change.

> **Keep the user docs current, in the same change.** `docs/USER_GUIDE.md` covers every panel and control and is **rendered in-app**: each panel's ⓘ opens the section marked `<!-- panel:<key> -->`, so a stale doc is a stale in-app guide. Update it when a control is added, renamed, retired or given a new range or default. Retiring a control deletes its prose. **Writing** below sets its voice and budgets. `docs/PIPELINE.md` covers what each stage does to the pixels: update it when stage order, the math, a mirrored constant or a default changes.

> **English only.** The app shows English: `main.py` loads English whatever was saved, and Preferences has no language row. Wrap every user-visible string in `tr` (`mark` for a lookup key) as before: upstream merges and the lookup keys depend on it. Do not fill the catalogs or the localized guides under `negpy/translations/`, and do not run `make translations` as part of a change; they stay as upstream ships them.

> **Leave `docs/CHANGELOG.md` alone unless asked.** It is written per release, not per change.

## Commands

```bash
make run          # Launch the desktop app
make run-sim      # Launch with a simulated camera, Scanlight and film scanners
make all          # format + Rust checks + lint + type check + tests (run before committing)
make rust         # cargo fmt --check + clippy -D warnings + cargo test for negpy_core
make test         # pytest only
make lint         # ruff check
make type         # ty check (not mypy)
make format       # cargo fmt + ruff format + autofix
make translations # Extract translation sources and preserve existing translations

# Single test
uv run pytest tests/test_exposure_logic.py::test_name -v
```

All commands run through `uv run`; never invoke pytest/ruff/ty directly. `uv run` compiles `negpy_core` again after a Rust file changes (`tool.uv.cache-keys`). Run `make format` before committing; if it reformats unrelated files, commit those as lint fixes.

## Naming

The app is **Emulsion Film Lab**, a fork of NegPy. Every user-visible string, the data folder (`Documents/Emulsion Film Lab`) and the docs use that name; the executable and the packages are `EmulsionFilmLab` (`build.py` `APP_NAME`), because that name is also a path in shell scripts. The Python package `negpy`, the crate `negpy_core`, the `NEGPY_*` environment variables, the `.negpy` sidecar extension, `negpy.log` and the `negpy:` XMP namespace keep their names: they are identifiers that saved files and an upstream merge depend on. `NOTICE.md`, the About box and the README credit NegPy; `docs/CHANGELOG.md` links stay on the upstream repository.

`kernel/system/legacy_data.py` copies the edits, settings, gear and presets of a NegPy data folder (the one its Windows record names, else the `NegPy` folder beside the data folder) on the first start, and leaves that folder as it is. The edits database is copied first and moved last, so an import cut short runs again. A reader of a name written into a file accepts the former one too (`frame_merge._LINEAR_OUTPUT_PREFIXES`).

## Architecture

Emulsion Film Lab is a film-negative processing desktop app (PyQt6 + WebGPU). Images flow through a multi-stage pipeline implemented twice, CPU (numpy and `negpy_core`) and GPU (WGSL via `wgpu`), which must stay in numerical parity.

### Data model

`WorkspaceConfig` (`negpy/domain/models.py`) is a frozen dataclass of per-feature configs and the single source of truth for an edit. Change it via `dataclasses.replace`, never mutate. `to_dict`/`from_flat_dict` serialize to one **flat** key namespace, so a duplicate field name across sub-configs silently clobbers.

Edits persist in SQLite (`edits.db`, keyed by content hash), optionally mirrored to `.negpy` sidecars. The DB wins; a loaded sidecar is promoted into the DB.

**Migrations** (`negpy/domain/migrations.py`) hold every legacy fixup for persisted configs, never inline code in `from_flat_dict`. Renaming or removing a config field, or retiring an enum value, means one entry there (`KEY_RENAMES`, `DROPPED_KEYS`, `RETIRED_EXPORT_FORMATS` or `migrate_flat_config()`). Only a fixup that must run on every construction stays in a `__post_init__`. The module imports nothing from `models.py`, which imports it, so use string literals. Migrations that rewrite rows need a repository and live in `services/assets/migrations/`, one module each.

**Bump `BOUNDS_VERSION`** (`features/exposure/normalization.py`) in any change that alters measured bounds for unchanged settings, together with `THUMBNAIL_RENDER_VERSION`; `test_a_changed_bounds_analysis_bumps_bounds_version` fails on an unbumped one.

**Composite membership** (`services/assets/composites.py`): the files of a stitch or HDR merge are a user decision that no file records. It is stored per primary path and lives until the composite is dissolved. `_persist_session` upserts, never rewrites: the open files are one folder, the store is all of them.

**Rolls** (`services/assets/rolls.py`): a Roll is the Library's only unit; folders are an import mechanism, not a live view. A roll holds defaults for some cards (`ROLL_DEFAULT_FIELDS`, one `(config section, fields)` pair per card; `controls_panel._SECTION_CARDS` for a section that drives two cards). A frame that diverges is locked on that card until Roll pushes it back out. A card holds the roll's or the rig's values, never one frame's crop or placement: the crop and its settings, rotation, easel movements and capture frame number stay per-frame.

**Film registry** (`services/film/`):
- A roll's film, camera and lens are its `film`, `metadata_gear` and `metadata_process` roll defaults; its archive sheet number and roll note are the `metadata_archive` card. `frame_note` stays per frame, like the capture frame number.
- `registration` on the roll entry records that the Roll Film sheet was answered. Every roll asks once, a roll printed before the sheet existed included.
- The sheet opens with `open()`, never `exec()`, after the roll's first frame loads. A test or a session restore never waits on it.
- A stated silver film turns IR removal off when the session builds a frame's config (`without_blocked_ir`), so every render path agrees.

**Scan Setup** (`services/assets/scan_setup.py`): how a scan was made (capture, light, White Balance) is the scan's own, stored per `base_hash` in `scan_setups`, so every roll, fork and half of it shares one. It is never a roll card or a carried setting: a roll can mix rigs. Discovery reads the source kind off the main thread; `store_scan_setups` writes a record for each new frame before its first thumbnail, and `config_for_asset` only reads.

**Roll-scoped edit fork**: a photo in more than one Roll has one edit, unless a per-frame fork gives it its own edit for one Roll. A fork is the content hash suffixed `#roll:<id>` (`roll_edit_hash`), like a half-frame's `#N`. Triage marks and legacy-hash migration strip the suffix (`unforked_hash`), because they belong to the physical scan.

**Inventory** (`services/inventory/`): the Film Fridge (unexposed film in stock, one line per film and format) and the Chemistry shelf (mixed batches with their use log). `models.py` holds the records, `logic.py` the pure rules, `store.py` two JSON files in the gear folder. The Inventory tab (`sidebar/inventory.py`) shows them beside the Gear Bag, which is the gear library's own panel: one `GearLibrary` and one `Inventory` object serve every panel, so an item added in one is the item the others offer. A stored choice (storage, kind, process, compensation mode) is an English value; the view translates it. A roll stays on its line until the Develop tab logs its run: `logic.log_development` takes it off the line and writes a Developed `FilmRecord` with the line's cost and the development, which the Roll Film sheet offers; `FilmRecord` keeps its JSON keys. Records hold developed rolls only: `InventoryStore.load` puts a Loaded or Exposed roll back on its line once (`logic.restock_undeveloped`), and removing a run from a log restocks its roll unless the Library holds a scan of it. `logic.compensated_time` is the one place a development time grows with use: the base time, plus the batch's amount once per completed step of rolls developed before the run. A Chemistry batch starts from a product or color kit of `development.json` (`batch_from_product` / `batch_from_kit` at the mixed volume); a custom batch is the secondary path.

**Gear pickers** (`SearchableGearCombo.set_gear_catalog`): every gear list holds the whole built-in catalog and the user's own items, the category's five recent picks first (`gear_recent_<category>`, written by a pick in any picker), and Add Custom… last (`gear_item_form.add_custom_gear`). A built-in pick keeps its built-in id; nothing is cloned. Built-in processes are derived from the development times table by `GearProfiles.load_library` (id `devtime:<row id>`) and never saved. Code outside the Gear Bag adds gear with `GearProfiles.add_item`, which saves over the disk state, never over a panel's older library.

**Development** (`services/development/`): the rules of the Develop tab, with no Qt. `gear/development.json` holds tanks, chemistry products, step lists, Ilford's temperature chart and the makers' development times; every bundled record names its `source`, and a `development.json` in the user's gear folder adds entries. `plan.plan_time` builds the time line by line. With AGO agitation the plan holds only the base time and the reuse extension (`plan._ago`): the AGO applies its own rotation and temperature compensation, so no card shows a temperature. A value no maker document verifies is not bundled: the field stays empty for the user. Black and white has no push factor.

**Film detection** (`features/process/logic.detect_process_and_source`): it tells color film from B&W on any scan, but reads a scanner file as a negative or a slide alike. Only a white-light capture of unknown film takes its mode from it; a roll's film type comes from the Roll Film sheet.

**App icon**: `media/icons/icon.svg` is the source; `scripts/build_icons.py` renders the PNG and ICO files from it.

**Film edge print** (`services/film_edge/`): a stock's own marks, DX number and respool source (`prints_as`) are the `edge` object in `gear/film_stocks.json`, and each entry names its `source`. The `edge-print-from-photo` skill adds a stock from a photo of the film.

### negpy_core (Rust)

`negpy_core/` is a PyO3 extension (abi3-py313, maturin, a `uv` workspace member) that holds every CPU kernel. It is the source of truth for CPU pixels; the GPU shaders follow it through the parity tests.

- A kernel's Python entry point keeps its NumPy-style signature and calls into `negpy_core`. No Python implementation, runtime switch or fallback sits beside it.
- Core code in `src/<area>.rs` takes slices or `ndarray` views and plain numbers, never config. `src/py/<area>.rs` holds only the wrappers: dtype, shape and contiguity checks, `py::detach` around the work, errors as Python exceptions. No panic crosses into Python.
- `cargo test` builds without Python: PyO3 is behind the `python` feature, which maturin turns on.
- Pure Rust: no dependency compiles C or C++ (`deny.toml` bans `cc`, `cmake`, `pkg-config`, `bindgen`). Codecs that need C stay on their Python wheels. A new crate's license goes in `NOTICE.md`.
- No `unsafe` except SIMD, each with a reason. Names mirror the Python names.
- `mul_add` is one instruction only on a CPU with FMA; the release baseline has none, so a loop that uses it takes `#[multiversion(targets("x86_64+avx2+fma", "aarch64+neon"))]`. `mul_add` is exactly fused on every path, so the bits never depend on the CPU.
- Hot loops: an element-wise pass goes through `par_zip` (rayon blocks; `par_iter_mut().zip` makes a task per element), and its closure is `move`. A capture read through a reference can alias the output, so LLVM reloads it per element and does not vectorize.
- A float-to-int `as` cast saturates, and LLVM leaves such a loop scalar. Clamp first, then take the integer part as `convert.rs::trunc_bits` does (add 2^52, read the low bits).
- **AHD** (`src/ahd.rs`) equals rawpy's output on the same machine, not a pin: LibRaw itself differs by platform. So it fuses multiply-adds only on AArch64 (the AVX2 code must not use FMA) and takes `powf` from the platform, not `libm`. `tests/test_ahd_parity.py` compares the two; run it after a rawpy bump. Decodes use it where `AHD_HAS_SIMD` or where rawpy's LibRaw has no OpenMP (macOS). Its scalar code is the reference for the NEON and AVX2 code. NegPy's own demosaic (`src/ahd/log_code.rs`, and `src/markesteijn.rs` on X-Trans) shares that code but follows the pinned-output rule; bump `NEGPY_DEMOSAIC_VERSION` when its pixels change.
- **Pinned output**: a kernel's output is deterministic and the same on every release OS. `tests/test_core_same_bits.py` (run on each OS by `ci.yml` job `native`) and the pins in `tests/test_core_*.py` hold output hashes (`tests/core_pin.py`). A change that moves the bits updates its pins in the same change and follows the `BOUNDS_VERSION` and `THUMBNAIL_RENDER_VERSION` rules. Direct oracles against one `cv2` or NumPy call stay where a kernel copies a library primitive; the `cv2` ones run on Linux x86-64 only (`tests/core_oracle.py`). Kernels that replaced NumPy code keep its arithmetic, so keep it when editing them: the linear percentile (virtual index in f64, interpolation in f32, the `t >= 0.5` branch from the upper value), float32 sums in NumPy's order, NEP 50 promotion (a Python float joins float32 math as float32), Python `round` ties to even. No fast-math. Threads only over independent outputs, or integer reductions, so the core count never changes a result. A reduction with a large accumulator takes one chunk per thread (rayon's `fold` makes one per split job) and enough work per chunk to repay clearing and merging it.
- `negpy_core` holds every CPU kernel; Emulsion Film Lab has no Numba and imports no `cv2` (`tests/test_no_cv2.py`). opencv-python is only a dev dependency: the tests use it as their oracle. Every binding runs its work through `py::detach(py, n, f)`, never `py.detach`: it releases the GIL, keeps work under 64K elements on the calling thread and enters the all-core pool once per call (`tests/test_core_ir.py` checks). A thread marked by `negpy_core.set_background_thread(True)` (the thumbnail refresh) enters a pool of a quarter of the cores (at least two) instead, so the live preview keeps the rest. The app has no single-core mode.
- Transcendental functions (`log10`, `exp`, `pow`, ...) in array loops come from `src/mathf.rs` (branch-free, so they vectorize; `libm` is too slow there), scalar ones from the `libm` crate. Both give the same bits on every CPU.
- A speed change keeps the output pins and is never slower with every core in use, as users run the app.

### Pipeline

- **CPU**: `DarkroomEngine.process()` (`negpy/services/rendering/engine.py`): base (geometry + normalization) → exposure (incl. dodge/burn) → clahe → lab → alt process → toning → crop → finish. The first four stages are cached per config-hash via `_run_stage()`. Base and exposure route on `process.path.render_path`: `PRINT` runs `features/exposure/`; `TRANSFER` and `POSITIVE` run `features/transparency/`. `features/exposure/` holds no slide branch and never imports `features/transparency/` (`tests/test_slide_separation.py`).
- **GPU**: `GPUEngine` (`gpu_engine.py`) runs the same stages as WGSL compute shaders from `negpy/features/<name>/shaders/`, with its own config-diff change detection. `ImageProcessor` tries GPU first and falls back to CPU. Export runs full-res with CPU stage caching off.
- **Source bakes** (flat-field, sensor unmix, every defect repair) run on the linear source before either engine, so a bake needs no shader and has parity for free. Each bake folds a token into `source_hash` to invalidate the engine cache.
- **Working space**: scene-linear internally; the Adobe RGB 1998 TRC (a pure 563/256 power) is the final engine step. Lab/toning compute CIELAB directly from linear, D65. Saturation scales chroma in Oklab and holds L*, which the GPU sharpen state depends on. Every luma weighs channels by `LUMA_*` (`domain/types.py`), the Adobe RGB luminance row rounded so that it sums to exactly 1: a set that does not makes a gray's luma differ from its value. Adobe RGB, not a wide gamut, because ProPhoto's imaginary primaries inflate chroma in saturation and toning.

`docs/PIPELINE.md` describes each stage's behavior and controls in depth.

### Feature pattern

Every feature lives in `negpy/features/<name>/`:

- `models.py`: frozen dataclass config with defaults
- `logic.py`: pure functions on numpy arrays
- `processor.py`: thin wrapper with `process(img, context) -> ImageBuffer`
- `shaders/<name>.wgsl`: optional GPU compute shader

`features/transparency/` has no `models.py`: its controls are Exposure and Process fields, and `tests/test_slide_separation.py` classifies every new `ExposureConfig` field. `features/altprocess/` holds the `AltProcessConfig` of the lith, cyanotype and Sabattier stages, which the app keeps unreachable: no card, shortcut or catalog row sets them, and `DROPPED_KEYS` loads every edit with them off. The stages and their engine wiring stay so upstream merges apply; a merge that brings back `sidebar/altprocess.py` deletes it again.

### Desktop (MVC)

- `AppController` (`desktop/controller.py`) is the single controller; all UI interactions call it, and it emits `config_updated` / `image_updated`. `AppState` (`desktop/session.py`) holds session state. Heavy work runs in QThread workers (`desktop/workers/`).
- **Fonts on Windows**: `main.py` starts Qt with the GDI font database (`windows:fontengine=gdi`) unless `QT_QPA_PLATFORM` is set. The DirectWrite one reads every installed font before the first text, and a machine with thousands of fonts waits seconds for it at each start; the GDI one draws the bundled Inter the same.
- **Library panel**: by default the Library is a dock of its own on the left (`widgets/library_dock.py`). Its header's « hides the dock and the canvas bar's first button (`btn_toggle_library`) shows it; Preferences puts it back as the first Controls tab (`right_panel.LIBRARY_POSITION_KEY`, read at start). Code that shows or reveals it goes through `MainWindow.show_library` / `set_library_expanded`, never `show_tab_by_key("library")` alone.
- **Popups** (`widgets/popups.py`, run from `main.AppEventFilter`): a menu, tooltip, combo list or completer list is a see-through frameless window, so its QSS radius is its real shape. The rounding runs at polish or reparent, before Qt creates the native window; after that it has no effect. A button's tooltip opens under it, a menu's beside the menu, and a menu from a button opens below or above the button, never over it; all stay inside the app window. Qt's popup animations stay off, because they draw a square snapshot at Qt's first spot.
- **Tab strips** (`widgets/overflow_bar.OverflowBar`, every right-panel tab bar): one row of cells, `TAB_STRIP_HEIGHT` tall, with a hairline round each cell; the tab in front is a lighter cell. Every tab always fits. Each tab shows its name while every name fits; narrower, every tab shows only its icon and all share the bar evenly. Nothing spills into a menu.
- **Favorites tab** (`right_panel.FAVOURITES_TAB_KEY`): Preferences can hide it, and the Presets card then leads the History tab. `_switch_tab` and `show_tab_by_key` never open a hidden tab.
- **Splitters**: every resizable edge carries a grip. Build a splitter with `widgets/grip_splitter.GripSplitter`, never a bare `QSplitter` (`tests/test_grip_splitter.py`); dock edges get the same grip from `main._AppStyle`.
- **Edit Panels** (`widgets/panel_editor.py`): the user takes a card, or a row of a card, out of the right panel; the ids are kept under `removed_panel_items`. A removed widget is hidden, never unbuilt: a sidebar still shows and hides it by mode, and the editor's guard hides it again in the same call. A card needs `make_section`'s key to be removable, and a row takes its id from the attribute name of its control on the sidebar that built it, so renaming that attribute brings a removed row back.
- **Keep Cards Open** (`widgets/expand_policy.py`, read at start): `CollapsibleSection` and `Fold` stay open and draw no chevron. Code that folds a card goes through `set_expanded`/`set_open`, which the preference overrides.
- **Prepare Roll** (`workers/prepare_roll.py`, `services/rendering/prepared_store.py`): it builds each frame's decode the way `load_file` builds it, so the stored decode is the one the click asks for. A stored entry must be the exact array the skipped work returns: anything that changes what a decode, the film detection or a source repair returns goes into its key, or bumps a version the store folds in.
- **Internationalization** (`kernel/system/i18n.py`): the app runs in English (`configure("en")` before desktop modules import). The catalog machinery stays for upstream merges and its tests. Keep enum values, settings keys, paths and user text untranslated; a choice keeps the stored value in its item data.
- Automatic thumbnails never use a full camera RAW demosaic: loaders bound the decode in `load_bounded_preview(...)`.
- **Bump `THUMBNAIL_RENDER_VERSION`** (`services/assets/thumbnail_fingerprint.py`) in any change that alters rendered pixels for unchanged settings, a changed default included (`test_a_changed_default_bumps_the_render_version`). Compare against main, not against earlier commits on the branch: a branch bumps it at most once over main. A config section that never reaches the pixels belongs in `NON_PIXEL_SECTIONS`; an export-only or label field in a hashed section belongs in `_UNHASHED_FIELDS`.
- The Film Strip grid (`ThumbnailGridView` in `files.py`) owns click selection: it reads Shift/Ctrl once, at press. Never call `setSelection` or rely on the base class's mouse handling there, because `QAbstractItemView` reads fresh modifiers at each stage.
- **Mirrors**: the Basic and Favorites tabs hold copies that drive the control on its own card (`mirror_slider`, `sidebar/favourites.py`). A mirror binds no config, and Find indexes only the card's control.
- **Shortcuts**: `REGISTRY` in `shortcut_registry.py` is the single source of truth for every binding, dispatched through the action map in `keyboard_shortcuts.py`. **Any new user-facing toggle, tool or action gets a registry entry.** Leave `default_key` empty instead of inventing a conflicting one: the same key on two actions makes Qt fire `activatedAmbiguously` and both go dead. Run `uv run python -m negpy.desktop.view.keyboard_doc` after a registry change (`docs/KEYBOARD.md` is generated). Copy that names a key reads it through `key_for`/`label_with_shortcut`, never as a literal. A shortcut-bearing tooltip comes from `tooltip_with_shortcut`: the action ids it hides in the tooltip drive Shortcut Hints (`view/shortcut_hints.py`).

## Adding a new feature

1. Create `negpy/features/<name>/` with `models.py`, `logic.py`, `processor.py`
2. Add a field to `WorkspaceConfig`; update `to_dict`/`from_flat_dict` (watch flat-namespace collisions)
3. Insert a `_run_stage(...)` call in `DarkroomEngine.process()`
4. For GPU: add a WGSL shader, wire it into `GPUEngine` (shader path + stage index + change detection), and add the feature's `shaders/` dir to `build.py` (`--add-data`)
5. Add a sidebar and register it in `ControlsPanel`, building every control from the factories in **UI conventions** below. Sections come from `widgets/collapsible.make_section`; mark the panel's `docs/USER_GUIDE.md` section with `<!-- panel:<key> -->` above the heading to get the ⓘ guide
6. If it adds a toggle/tool/action, add a `REGISTRY` entry in `shortcut_registry.py` plus its action-map entry in `keyboard_shortcuts.py`
7. Add unit tests; if the feature has both CPU and GPU paths, add a parity test (pattern: `test_gpu_curve_parity.py`)
8. Document it: the panel and its controls in `docs/USER_GUIDE.md`, the stage's behavior and math in `docs/PIPELINE.md`

## UI conventions

**A new control reuses an existing one. It never introduces a new look.** Call the factory of the closest existing control with the same tokens; copy nothing. A new size, color, width, spacing value, button shape or toggle idiom needs the user's agreement first: the panels share one tab stack, so a private look shows beside the shared one.

- **Controls come from a factory** in `styles/templates.py`, never a bare `QPushButton` + `setStyleSheet`.
  - `tool_toggle`: icon-only or icon+label toggle. `clearable_tool_toggle`: one whose tool leaves a saved result, with an inline × that clears it.
  - `labeled_toggle` (checkable) and `labeled_action`, its one-shot twin; `primary=True` for the panel's one call to action. A toggle that takes a whole row sets `align_left`, so it reads as a row of options; toggles that share a row stay centered. A factory puts the gap between icon and label (`icon_text`), so a label never starts with a space.
  - `icon_button`: icon-only action. `header_button`: a section header's small flat icon.
  - Icons are Material Design glyphs (`mdi6.*` in qtawesome), the outline form where one exists, and no other icon set. `templates.ICON_SCALE` is their one scale, set as qtawesome's default. A card header draws the filled form of its icon (`templates.solid_icon_name`), because an outline glyph reads faint at that size.
  - `gradient_icon(name, sweep)`: for the one icon in a row that must stand out. Every sweep is a named constant beside `RGB_SWEEP` with one meaning; `clipping_sweep` takes the Color vision pair, as the Clipping Overlay does.
  - `field_label` / `field_row`: a label beside a combo or entry. `field_row` gives a text field the combo height and puts trailing buttons in the slider value column; a tab aligns one label column across its cards. `hint_label`: a line of help under a control. `section_subheader` for grouping; `header_actions` puts labeled actions on its row, `header_row` icon-only ones. A slider's label and a field's label are set against the track or the field: gray, right-aligned in the card's one label column. A value is right-aligned in the value column. A sub-header starts on the card's left edge. A sub-header's buttons drop so their tops meet its capitals (`templates.lowered`). A card's first sub-header drops its top gap (`collapsible._LeadTrim`), so every card's content starts the same distance under its header. Space a label with `setContentsMargins`, never a QSS margin or padding: those also indent its text.
  - `CollapsibleSection`: a panel section, and the only reset affordance. A card is a flat section of its panel: a header band between two hairlines, with no box round it.
  - `CompactSlider`: one slider per row, never two side by side. The track paints itself (`sliders._NoScrollSlider`): a hairline with ticks, a run from the reset value to the handle, and a pointed handle. A handle that shows its value's color takes it from `set_handle_color`.
  - `SliderGroup`: a rail under the control its members depend on (Separation Damping under Dye Separation, or the settings a toggle above turns on). The main control stays outside the rail; peers of equal rank get no rail.
  - Folds (`widgets/fold.py`) keep fine-tune controls out of the first view: `rail_fold` puts a rail behind a chevron on its parent's row, `group_fold` a group behind its sub-header. A fold starts closed (`default_open` for the few that start open) and remembers the user's state per key. Gate the fold's `content`, never the fold. A folded rail whose members do nothing while the parent is at neutral stays and grays out (Separation Damping at Dye Separation 1.0). An unfolded one shows only while the parent acts (`show_while`, Vignette Size at Burn 0).
  - `SegmentedChoice` (two to four short, fixed choices in view) and `StepCombo` (a longer list, a device-decided list, or a setting that need not stay in view) for every mutually exclusive choice, never a row of exclusive toggles and never radio buttons (`tests/test_no_radio_buttons.py`).
  - `StepCombo` for every dropdown (`StepCombo.of(labels, tooltip, data)`), never a bare `QComboBox`; an editable combo stays a `QComboBox`. It draws a filled face with a caret, and the ‹ › step arrows beside it. A `MenuButton` opens a menu of actions, not a choice.
  - Every on/off choice is a toggle (`labeled_toggle`, or `tool_toggle` with `align_left` for a list of options), in a panel, a dialog or a list alike. The app has no checkbox: `templates.box_toggle` is the one `QCheckBox`, drawn as a toggle, because `QMessageBox.setCheckBox` takes nothing else (`tests/test_toggle_look.py`).
  - A number field is typed into: every `QSpinBox` and `QDoubleSpinBox` sets `ButtonSymbols.NoButtons` (`tests/test_no_spin_buttons.py`).
- **Type**: Inter is the one font. Its files ship in `media/fonts`, `styles/fonts.py` registers them, and the app sets it as the application font and the stylesheet's family; no widget names another family. Sizes are the `font_size_*` tokens in `styles/theme.py`, read in QSS as `@font_size_basepx`. Never a literal size in a stylesheet string or a `setPixelSize`. A card's name, a button, a segment, a tab and a sub-header are set in small tracked capitals (`font_size_caps`, `caps_tracking`, `button_tracking`). The stylesheet does it with `text-transform` and `letter-spacing`, a label with `templates.caps_qss`, and a widget that paints its own text with `templates.caps_font()` and `templates.caps()`. The strings stay as **Labels** and **Copy** set them.
- **Color**: the panels share one warm charcoal ground (`bg_dark`, `bg_panel`, `bg_card`), and the canvas well under the photo is black. A field or dropdown face is `bg_input`, a button face `bg_button`, a menu or tooltip `bg_popup`. Hover, selection and edges are neutral grays; no control takes a hue. A hue is kept for meaning only: a channel, a filter, a scope stripe, a warning, an error. Text keeps its light-to-dim steps. `text_primary` body, `text_secondary` secondary copy, `text_hint` captions, `warn_amber` advisories, `error_text` error copy, `error` invalid input and error marks, `status_success` a good state. `text_muted` is the **disabled** gray, never on text a user has to read. Every color is a token (`tests/test_theme_tokens.py`). A view that tells marks apart by hue alone reads them from `styles/color_vision.py` (`palette_for(state.color_vision)`) and repaints on `session.color_vision_changed`.
- **Selection**: a chosen item takes a lighter fill and `text_primary`: `bg_checked` on a checked toggle (with a `border_checked` edge), a segment, the current row and a checked menu item (`_hover` pair on hover); `bg_button` on the tab in front. An item that is not chosen reads in `text_hint`. An icon that is on is `text_primary`, off `text_hint`, disabled `text_muted`. A selected frame on the Film Strip or the Light Table takes a thin `border_checked` mat over its border (`border_checked_hover` on the open frame). Hover, the arrow-key row and keyboard focus (`border_focus`) take dim accent tints, quieter than the chip. Nothing is bright red but an error and the red channel (`tests/test_toggle_look.py`): a mark on the photo is `mark_photo` white on a `mark_shadow` edge or plate (`templates.with_alpha` for a translucent token), a primary action is the one light button, `bg_primary` with `text_on_primary` text and icons (its hover a lighter fill), and an edited control's dot is `mark_edited`. A button at rest has its face (`bg_button`, `border_primary` edge), a sub-header's buttons (`header_actions`, `header_row`, `group_fold`) included; only a card header's own icons (`header_button`) and the canvas bar's buttons are flat (`setFlat`), and a flat button's name reads as plain text. A `QToolButton` outside the bar takes the `boxed` property, because the plain one is flat.
- **Radius**: corners are nearly square. `THEME.radius_sm` for a button, a segmented control and a row inside a list or menu, `radius_md` for a field or dropdown face and a popup. In `modern_dark.qss` they read `@radius_mdpx`. A part smaller than twice its radius draws square, so a slider handle, a scroll bar handle and a slider groove keep at most half their size as a literal radius (a 4 px scroll bar handle takes 2 px). **Scroll bars** are 12 px with a 4 px handle and a 4 px gap on every side (the QSS `padding`). The padding takes the bar's background, so the Film Strip's table color fills it. A panel page scrolls in `sub_tabs.page_scroll`: its bar keeps its gutter on a page that fits, so card edges hold from tab to tab, the panel never gets narrower than the page's widest card, and a pinned card above it leaves `SCROLL_BAR_WIDTH` free.
- **Geometry**: `ICON_BUTTON_WIDTH`, `FIELD_LABEL_WIDTH`, `default_button_height()` and the `THEME.space_*` scale; everything on the canvas bar (a button, a field, a segmented control) is `BAR_BUTTON_HEIGHT`; icons take `BAR_ICON_SIZE`. The canvas strip and the Find row share `TOP_ROW_HEIGHT`. A row that needs a width already has one. A panel body has no side inset of its own; the section card insets.
- **Slider metadata**: unit in `unit=` (a space before a word, none before a symbol), never in the label; `step` sets the decimals (a step of 1 or more shows whole numbers). `precision` is the value-to-track scale, at least 1, never a decimal count.
- **Dialogs**: a footer calls `templates.pin_dialog_default(default, *others)` (`pin_button_box` for a `QDialogButtonBox`). Verbs: **Cancel** before one action verb (OK for a plain form, else Apply, Save, Scan); **Close** alone on a view-only dialog. Delete confirmations go through `view/confirm.py`. A resizable dialog takes a keyword-only `repo` and ends `__init__` with `remember_dialog_geometry(self, repo, "<name>")`; a fixed-size one calls `setFixedWidth`/`setFixedSize`. `tests/test_dialog_footers.py` and `tests/test_dialog_geometry.py` walk every dialog.
- **Labels**: control names in Title Case ("Dye Separation"); a label beside a combo/entry in sentence case ("Film stock"). The same concept takes the same words in every panel, so grep for the words before you write a new label.
- **Copy**: every user-visible string goes through `tr`. American spelling in strings and `docs/`. Buttons, menu items and dialog titles are Title Case; a message-box title is the feature name. An item that opens a dialog, picker or confirmation ends in `…` (the character; `tests/test_ui_copy.py`). The feature is "Flat Field". No emoji.
- **Tooltips**: every control gets one, within the budget under **Writing**. A shortcut-bearing widget is tooltipped in `controls_panel.apply_shortcut_tooltips()` only; a local `setToolTip` there is overwritten.
- **Hide or gray out**: hide a single control the frame's film or mode can never use. Gray out a group or a whole panel the mode cannot use, under one `hint_label` that says why. Gray out a control that waits on a toggle or resource on the same frame, or a folded rail that waits on its parent; an unfolded rail that waits on its parent hides instead (`show_while`).

If no existing control fits, say so and propose the addition. Do not ship a one-off.

## Writing

All prose (UI copy, docs, comments, commit messages) is **ASD-STE100 Simplified Technical English**:

- One topic per sentence: at most 20 words in an instruction, 25 in a description.
- Active voice, present tense. An instruction is a command ("Click Apply"), not a suggestion ("you may want to click Apply").
- Simple words with one meaning: "use", not "utilize"; "start", not "initiate". One thing keeps one word everywhere; grep before you name it.
- Keep the articles. No idioms, slang or contractions in UI copy and docs.

### Text the user reads

UI copy, tooltips, `docs/USER_GUIDE.md` and the tour (`widgets/tutorial_steps.py`) are for a photographer who does not know darkroom terms.

- Say what a control does in plain words first, the darkroom name second ("Print Density: how light or dark the print is, like the exposure time under an enlarger"). Internals (normalization, matrices, log densities, cache keys) belong in `docs/PIPELINE.md`.
- Budgets, each enforced by a test; over budget means cut, not reformat:
  - a tooltip is one sentence of at most 25 words, with no ranges (`tests/test_tooltip_budget.py`); the detail goes in the guide;
  - a guide panel stays under 350 words (`tests/test_section_help_dialog.py`): one sentence on what the card is for, then one bullet per control, and fine-tune controls in one fold may share a bullet;
  - a tour step stays under 40 words (`tests/test_tutorial_overlay.py`).
- Bold only the control name a bullet defines. Edge cases and rare states stay out of the guide unless a user acts on them.
- A label is a noun or a short verb phrase, never a sentence. A message says what happened, then what to do.
- No machine-sounding prose. Use a period, colon or comma, never an em-dash aside (`tests/test_ui_copy.py`). No "not X, but Y", no lists of three for rhythm, no filler adjectives ("seamless", "powerful", "robust"), no closing summary.

### Code comments and developer docs

- **Comments minimal.** Comment only non-obvious constraints the code cannot express (a cache contract, an ordering requirement, a rejected-alternative trap). Never narrate the next line, restate the diff or justify a change to a reviewer. One dense line beats a paragraph; docstrings short and factual.
- **Write the state, not the change.** Code, comments and docs describe how the thing works now. Never "used to", "no longer" or a war story about the bug: the symptom belongs in the commit message, and only there. Write a constraint that exists *because* of a past bug as the rule ("detection runs once, upstream of both engines"), not as its history.
- **No measurements in comments or docs.** No timings, frame rates, file sizes, speedups, error deltas or sample counts from a test run ("113→31 ms", "2.7% further right", "one 35mm night scan"): they are true of one machine and one file, and rot silently. State the constraint instead ("this scan is cached because it is the slowest step in a preview"). Numbers belong in the commit message, a test assertion or a report. Exceptions: a value the code depends on (a threshold, a limit, a unit) and a documented control range.
- **Budget the prose.** An inline comment is 1 or 2 lines, a docstring 1 to 4. A stage change gets at most a short paragraph in `docs/PIPELINE.md`, which keeps the math, mirrored constants and ordering rules and leaves UI behavior to the guide. Over budget means the point is buried: cut, do not reformat. Skip emphasis and rhetoric (bold, "on purpose", "this is not an optimization", em-dash asides, punchlines).
- **Say it once.** A paragraph that states one constraint three ways buries it. A constraint shared by a function and its caller goes in the function that enforces it; the caller says nothing.
- **No notes to a reviewer.** A comment asking someone to confirm, verify or check something is stale the day it merges, and outlives the answer. Open questions and things still to test go in the PR description. `TODO` is for work the code needs, not a message to a person.
- **End on the constraint.** The last sentence of a comment, a docstring or a doc paragraph is a fact, not a conclusion about it ("the one question the pipeline cannot answer about itself", "this is what Esc is for").

## Two-computer rules
- Run `git pull` before you start work.
- Work on a branch, not on `main`.
- Commit and push the branch at the end of each session. Do not change the version number.
- Merge to `main` and change the version number only when I ask for a release.
