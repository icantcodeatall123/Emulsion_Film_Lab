"""The Roll Film sheet: the film, camera, lens and archive sheet of a roll, asked once when the roll first opens."""

from __future__ import annotations

from dataclasses import replace
from typing import Optional, Sequence

from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget, QAbstractSpinBox

from negpy.desktop.view.styles.templates import (
    add_choice_items,
    field_label,
    hint_label,
    labeled_action,
    labeled_toggle,
    pin_dialog_default,
    section_subheader,
    wrap_tooltip,
)
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.archive_sheet_field import ArchiveSheetField
from negpy.desktop.view.widgets.dialog_geometry import remember_dialog_geometry
from negpy.desktop.view.widgets.gear_item_form import add_custom_gear
from negpy.desktop.view.widgets.searchable_gear_combo import SearchableGearCombo
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.features.metadata.gear_models import FilmColorType, FilmStock, GearLibrary
from negpy.features.metadata.models import FORMAT_OPTIONS, PUSH_PULL_LABELS, PUSH_PULL_VALUES, format_label, format_value
from negpy.kernel.system.i18n import tr
from negpy.services.assets.gear import GearProfiles, GearRecents
from negpy.services.film.kind import exposure_index, process_mode_for
from negpy.services.film.registration import RollFilm, memory_source
from negpy.services.inventory.metadata import film_summary
from negpy.services.inventory.models import FilmRecord

_TYPES = (
    (FilmColorType.COLOR_NEGATIVE.value, tr("Color"), THEME.mode_c41),
    (FilmColorType.BW_NEGATIVE.value, tr("B&W"), THEME.mode_bw),
    (FilmColorType.COLOR_SLIDE.value, tr("Slide"), THEME.mode_e6),
    (FilmColorType.BW_SLIDE.value, tr("B&W Slide"), THEME.mode_bw),
)
_ISO_MAX = 25600


class RollFilmDialog(QDialog):
    """Every field may stay empty. Cancel keeps the roll as it is and does not ask again."""

    def __init__(
        self,
        parent,
        *,
        film: RollFilm,
        library: GearLibrary,
        films: Sequence[FilmRecord] = (),
        repo=None,
        title_name: str = "",
        roll_id: str = "",
        scanning_id: str = "",
        frame_count: int = 0,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Roll Film"))
        self.resize(440, 600)
        self._library = library
        self._repo = repo
        self._roll_id = roll_id
        self._scanning_id = scanning_id
        self._films = [f for f in films if not f.roll_id or f.roll_id == roll_id]
        self._film = film
        self._memory_id = ""
        # The typed film name shows once asked for (Add Custom…) or when the roll has one.
        self._custom_requested = False

        root = QVBoxLayout(self)
        root.setContentsMargins(THEME.space_2xl, THEME.space_2xl, THEME.space_2xl, THEME.space_2xl)
        root.setSpacing(THEME.space_lg)
        if roll_id:
            intro = tr("Which film is “{name}”? Nothing here is required.", name=title_name)
        else:
            intro = (
                tr("Which film are these {count} frames? Nothing here is required.", count=frame_count)
                if frame_count > 1
                else tr("Which film is this frame on? Nothing here is required.")
            )
        self.intro = hint_label(intro)
        self.intro.setWordWrap(True)
        root.addWidget(self.intro)

        if self._films:
            root.addWidget(field_label(tr("Developed roll")))
            self.fridge_combo = StepCombo.of(
                [tr("None"), *(f"{film_summary(f)} · {tr(f.status)}" for f in self._films)],
                tr("Fill the film, camera and push from a roll you developed on the Develop tab."),
                ["", *(f.id for f in self._films)],
            )
            self.fridge_combo.currentIndexChanged.connect(self._on_fridge_changed)
            root.addWidget(self.fridge_combo)
        else:
            self.fridge_combo = None

        root.addWidget(section_subheader(tr("Film")))
        makers = sorted({s.manufacturer for s in library.film_stocks if s.manufacturer}, key=str.casefold)
        root.addWidget(field_label(tr("Brand")))
        self.brand_combo = StepCombo.of([tr("All brands"), *makers], tr("Show only the film stocks of one maker."), ["", *makers])
        self.brand_combo.currentIndexChanged.connect(self._fill_stocks)
        root.addWidget(self.brand_combo)

        root.addWidget(field_label(tr("Film stock")))
        self.stock_combo = SearchableGearCombo(placeholder=tr("Search film stocks…"))
        self.stock_combo.setToolTip(wrap_tooltip(tr("Click and type to search every film stock. The stock sets the film type and ISO.")))
        self.stock_combo.selection_changed.connect(self._on_stock_changed)
        self.stock_combo.add_custom_requested.connect(self._show_custom)
        root.addWidget(self.stock_combo)

        self.custom_box = QWidget()
        custom = QVBoxLayout(self.custom_box)
        custom.setContentsMargins(0, 0, 0, 0)
        custom.setSpacing(THEME.space_sm)
        custom.addWidget(field_label(tr("Film name")))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("A film the list does not have"))
        self.name_edit.setToolTip(wrap_tooltip(tr("The name of a film that is not in the list, written as you type it.")))
        custom.addWidget(self.name_edit)
        iso_row = QHBoxLayout()
        iso_row.setSpacing(THEME.space_sm)
        iso_row.addWidget(field_label(tr("ISO")))
        self.iso_spin = QSpinBox()
        self.iso_spin.setRange(0, _ISO_MAX)
        self.iso_spin.setSpecialValueText("—")
        self.iso_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.iso_spin.setToolTip(wrap_tooltip(tr("The box speed of the film.")))
        self.iso_spin.valueChanged.connect(self._sync_ei)
        iso_row.addWidget(self.iso_spin, 1)
        self.add_stock_btn = labeled_action(
            "mdi6.bag-personal-outline", tr("Add to Gear Bag"), tr("Keep this film in the Gear Bag, so the list offers it next time.")
        )
        self.add_stock_btn.clicked.connect(self._add_stock)
        iso_row.addWidget(self.add_stock_btn)
        custom.addLayout(iso_row)
        root.addWidget(self.custom_box)

        root.addWidget(field_label(tr("Film type")))
        self.type_choice = SegmentedChoice(
            tuple(("mdi6.film", label, color) for _value, label, color in _TYPES),
            tr("Film type: how the film shows the picture. A film stock sets it."),
            data=tuple(value for value, _label, _color in _TYPES),
        )
        root.addWidget(self.type_choice)

        root.addWidget(field_label(tr("Film format")))
        self.format_combo = StepCombo()
        self.format_combo.setToolTip(wrap_tooltip(tr("The film's format, such as 35mm or 120.")))
        add_choice_items(self.format_combo, FORMAT_OPTIONS)
        root.addWidget(self.format_combo)

        root.addWidget(field_label(tr("Push/Pull")))
        self.push_combo = StepCombo.of(
            [tr(PUSH_PULL_LABELS[v]) for v in PUSH_PULL_VALUES],
            tr("How many stops the roll was pushed or pulled in development."),
            list(PUSH_PULL_VALUES),
        )
        self.push_combo.currentIndexChanged.connect(self._sync_ei)
        root.addWidget(self.push_combo)
        self.ei_hint = hint_label("")
        root.addWidget(self.ei_hint)

        root.addWidget(field_label(tr("Archive sheet")))
        self.archive_sheet_field = ArchiveSheetField()
        root.addWidget(self.archive_sheet_field)

        root.addWidget(section_subheader(tr("Camera")))
        root.addWidget(field_label(tr("Camera")))
        self.camera_combo = SearchableGearCombo(placeholder=tr("Search cameras…"))
        self.camera_combo.setToolTip(wrap_tooltip(tr("Click and type to search for the camera that shot the roll.")))
        self.camera_combo.set_gear_catalog("cameras", library.cameras, film.camera_id, repo=repo)
        self.camera_combo.add_custom_requested.connect(lambda: self._add_custom_gear(self.camera_combo, "cameras"))
        root.addWidget(self.camera_combo)
        root.addWidget(field_label(tr("Lens (optional)")))
        self.lens_combo = SearchableGearCombo(placeholder=tr("Search lenses…"))
        self.lens_combo.setToolTip(wrap_tooltip(tr("The lens, when one lens shot the whole roll. Leave it empty when you changed lenses.")))
        self.lens_combo.set_gear_catalog("lenses", library.lenses, film.lens_id, repo=repo)
        self.lens_combo.add_custom_requested.connect(lambda: self._add_custom_gear(self.lens_combo, "lenses"))
        root.addWidget(self.lens_combo)

        self.memory_btn = labeled_toggle(
            "mdi6.history",
            tr("Start from Last Roll"),
            True,
            tr("Copy the scanner settings of your last roll of this film: unmix, fade, decode, film base, lens and flat field."),
            align_left=True,
        )
        root.addWidget(self.memory_btn)
        self.memory_hint = hint_label("")
        root.addWidget(self.memory_hint)

        root.addStretch()
        footer = QHBoxLayout()
        footer.addStretch()
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton(tr("Save"))
        self.save_btn.clicked.connect(self.accept)
        footer.addWidget(cancel_btn)
        footer.addWidget(self.save_btn)
        root.addLayout(footer)

        self._load(film)
        if not film.fridge_film_id and self.fridge_combo is not None:
            # One roll of this stock out of the fridge is almost surely the roll being scanned.
            same = [f for f in self._films if f.film_stock_id and f.film_stock_id == film.film_stock_id]
            if len(same) == 1:
                self.fridge_combo.setCurrentIndex(self.fridge_combo.findData(same[0].id))
        pin_dialog_default(self.save_btn, scope=self)
        remember_dialog_geometry(self, repo, "roll_film")

    # ── state ────────────────────────────────────────────────────────────

    def _stock(self) -> Optional[FilmStock]:
        stock_id = self.stock_combo.selected_id()
        return self._library.get_film_stock(stock_id) if stock_id else None

    def _load(self, film: RollFilm) -> None:
        stock = self._library.get_film_stock(film.film_stock_id) if film.film_stock_id else None
        self.brand_combo.blockSignals(True)
        self.brand_combo.setCurrentIndex(max(0, self.brand_combo.findData(stock.manufacturer if stock else "")))
        self.brand_combo.blockSignals(False)
        self._fill_stocks(selected=film.film_stock_id)
        self.name_edit.setText(film.film_name)
        self.iso_spin.setValue(film.iso or 0)
        self._set_type(film.color_type)
        self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(format_label(film.format))))
        self._fit_format_to_stock()
        self.push_combo.setCurrentIndex(max(0, self.push_combo.findData(film.push_pull)))
        self.camera_combo.set_selected_id(film.camera_id)
        self.lens_combo.set_selected_id(film.lens_id)
        self.archive_sheet_field.set_value(film.archive_sheet)
        if self.fridge_combo is not None:
            self.fridge_combo.blockSignals(True)
            self.fridge_combo.setCurrentIndex(max(0, self.fridge_combo.findData(film.fridge_film_id)))
            self.fridge_combo.blockSignals(False)
        self._sync_stock_state()

    def _fill_stocks(self, *_args, selected: Optional[str] = None) -> None:
        brand = self.brand_combo.currentData() or ""
        keep = self.stock_combo.selected_id() if selected is None else selected
        stocks = [s for s in self._library.film_stocks if not brand or s.manufacturer == brand]
        self.stock_combo.set_gear_catalog("film_stocks", stocks, keep, repo=self._repo)
        if selected is None:
            self._sync_stock_state()

    def _set_type(self, color_type: str) -> None:
        index = self.type_choice.findData(color_type)
        self.type_choice.setCurrentIndex(index if index >= 0 else 0)

    def _on_stock_changed(self, _stock_id: str) -> None:
        self._fit_format_to_stock()
        self._sync_stock_state()

    def _fit_format_to_stock(self) -> None:
        """A format the stock is not sold in becomes the stock's most common one."""
        stock = self._stock()
        if stock is None:
            return
        sold_in = [f.value for f in stock.all_formats]
        if format_value(self.format_combo.currentData()) not in sold_in:
            self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(sold_in[0])))

    def _sync_stock_state(self) -> None:
        """A stock sets the film type and ISO; without one, the type and a typed name are the user's."""
        stock = self._stock()
        typed = stock is not None and process_mode_for(stock.color_type.value) is not None
        if typed:
            self._set_type(stock.color_type.value)
        self.type_choice.setEnabled(not typed)
        self.custom_box.setVisible(stock is None and (self._custom_requested or bool(self.name_edit.text().strip())))
        self._sync_ei()
        self._sync_memory()

    def _show_custom(self) -> None:
        """The stock list's Add Custom…: a film typed by name, which Add to Gear Bag can keep."""
        self._custom_requested = True
        self.stock_combo.set_selected_id("")
        self._on_stock_changed("")
        self.name_edit.setFocus()

    def _add_custom_gear(self, combo: SearchableGearCombo, category: str) -> None:
        """Add Custom… of the camera or lens list: a new item of the user's own, picked here."""
        item = add_custom_gear(self, category, self._library, repo=self._repo)
        if item is None:
            return
        combo.set_gear_catalog(category, getattr(self._library, category), combo.selected_id(), repo=self._repo)
        combo.pick(item.id)

    def _sync_ei(self, *_args) -> None:
        stock = self._stock()
        iso = stock.iso if stock is not None else (self.iso_spin.value() or None)
        push = int(self.push_combo.currentData() or 0)
        ei = exposure_index(iso, push)
        self.ei_hint.setText(tr("Exposure index: EI {value}", value=ei) if ei and push else "")
        self.ei_hint.setVisible(bool(ei and push))

    def _sync_memory(self) -> None:
        stock_id = self.stock_combo.selected_id()
        source = memory_source(self._repo, stock_id, self._scanning_id, exclude=self._roll_id) if (self._repo and self._roll_id) else None
        self._memory_id = source or ""
        name = ""
        if source:
            from negpy.services.assets import rolls

            name = str((rolls.roll_for_id(self._repo, source) or {}).get("name", ""))
        self.memory_hint.setText(tr("From “{name}”", name=name) if name else "")
        self.memory_btn.setVisible(bool(source))
        self.memory_hint.setVisible(bool(source))

    def _on_fridge_changed(self, _index: int) -> None:
        record = next((f for f in self._films if f.id == (self.fridge_combo.currentData() or "")), None)
        if record is None:
            return
        stock = self._library.get_film_stock(record.film_stock_id) if record.film_stock_id else None
        camera = self._library.get_camera(record.camera_id) if record.camera_id else None
        self._load(
            replace(
                self.film(),
                film_stock_id=stock.id if stock else "",
                film_name="" if stock else record.film,
                format=record.format or self.film().format,
                push_pull=record.push_pull,
                camera_id=camera.id if camera else self.camera_combo.selected_id(),
                fridge_film_id=record.id,
            )
        )

    def _add_stock(self) -> None:
        """Keep the typed film as a personal stock and pick it."""
        name = self.name_edit.text().strip()
        if not name:
            self.name_edit.setFocus()
            return
        stock = FilmStock(
            stock_name=name,
            display_name=name,
            iso=self.iso_spin.value() or 100,
            color_type=FilmColorType.from_storage(self.type_choice.currentData() or FilmColorType.COLOR_NEGATIVE.value),
        )
        GearProfiles.add_item("film_stocks", stock, self._library)
        self._custom_requested = False
        self.brand_combo.blockSignals(True)
        self.brand_combo.setCurrentIndex(0)
        self.brand_combo.blockSignals(False)
        self._fill_stocks(selected=stock.id)
        GearRecents.remember(self._repo, "film_stocks", stock.id)
        self._sync_stock_state()

    def film(self) -> RollFilm:
        stock_id = self.stock_combo.selected_id()
        return RollFilm(
            film_stock_id=stock_id,
            color_type=self.type_choice.currentData() or "",
            format=format_value(self.format_combo.currentData()),
            push_pull=int(self.push_combo.currentData() or 0),
            camera_id=self.camera_combo.selected_id(),
            lens_id=self.lens_combo.selected_id(),
            fridge_film_id=(self.fridge_combo.currentData() or "") if self.fridge_combo is not None else "",
            copy_from_roll_id=self._memory_id if self.memory_btn.isChecked() and not self.memory_btn.isHidden() else "",
            film_name="" if stock_id else self.name_edit.text().strip(),
            iso=None if stock_id else (self.iso_spin.value() or None),
            archive_sheet=self.archive_sheet_field.value(),
        )
