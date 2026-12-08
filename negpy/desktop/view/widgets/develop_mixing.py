"""The Mixing Calculator card of the Develop tab: a dilution for any volume, and a kit cut to a smaller mix."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from negpy.desktop.view.styles.templates import hint_label
from negpy.desktop.view.styles.theme import THEME
from negpy.desktop.view.widgets.develop_cards import HintList, SourceLabel, body_label, decimal_field, int_field
from negpy.desktop.view.widgets.inventory_common import form_row
from negpy.desktop.view.widgets.segmented_choice import SegmentedChoice
from negpy.desktop.view.widgets.step_combo import StepCombo
from negpy.kernel.system.i18n import tr
from negpy.services.development.chemistry import chemical_word, measure_text
from negpy.services.development.dilution import format_ml, parse_dilution, scale_kit, working_volume
from negpy.services.development.models import DevelopmentData, Product

MODE_DILUTION = "dilution"
MODE_KIT = "kit"

_PART_LABELS = (tr("Part A"), tr("Part B"), tr("Part C"), tr("Part D"))


class MixingCard(QWidget):
    """Works on its own: nothing here reads or changes the run the other cards plan."""

    def __init__(self, data: DevelopmentData, parent=None) -> None:
        super().__init__(parent)
        self._data = data
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(THEME.space_md)

        self.mode_choice = SegmentedChoice(
            (("mdi6.water-outline", tr("Dilution")), ("mdi6.package-variant", tr("Kit"))),
            tr("Mix one chemical with water, or cut a kit of several parts to a smaller volume"),
            data=(MODE_DILUTION, MODE_KIT),
        )
        self.mode_choice.currentChanged.connect(self._sync)
        layout.addWidget(self.mode_choice)

        self.dilution_box = QWidget()
        form = QVBoxLayout(self.dilution_box)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(THEME.space_md)
        self.product_combo = StepCombo()
        self.product_combo.addItem(tr("Any chemical"), "")
        for product in data.products:
            self.product_combo.addItem(product.name, product.id)
        self.product_combo.currentIndexChanged.connect(self._on_product)
        form_row(form, tr("Chemical"), self.product_combo, tr("A chemical from the list, which fills the dilutions its maker lists"))
        self.dilution_combo = StepCombo()
        self.dilution_combo.currentIndexChanged.connect(self._sync)
        self._dilution_label = form_row(
            form, tr("Dilution"), self.dilution_combo, tr("The working strength, from the dilutions the maker lists")
        )
        self.dilution_edit = QLineEdit()
        self.dilution_edit.setPlaceholderText(tr("e.g. 1+50, stock"))
        self.dilution_edit.textChanged.connect(self._sync)
        self._dilution_edit_label = form_row(
            form, tr("Dilution"), self.dilution_edit, tr("Working strength, for example 1+1, 1+50 or stock")
        )
        self.volume_spin = int_field(0, 20000, " mL", tr("How much working solution you want to mix"), empty_at_zero=True)
        self.volume_spin.setValue(300)
        self.volume_spin.valueChanged.connect(self._sync)
        form_row(form, tr("Volume"), self.volume_spin)
        self.amounts_label = body_label()
        form.addWidget(self.amounts_label)
        self.amounts_hint = hint_label(tr("Type a dilution such as 1+31, 1:31 or 1+1+100."))
        form.addWidget(self.amounts_hint)
        self.have_spin = decimal_field(0, 20000, " mL", tr("An amount of the undiluted chemical, to see how much solution it makes"))
        self.have_spin.valueChanged.connect(self._sync)
        form_row(form, tr("I have"), self.have_spin)
        self.makes_label = body_label()
        form.addWidget(self.makes_label)
        layout.addWidget(self.dilution_box)

        self.kit_box = QWidget()
        kit = QVBoxLayout(self.kit_box)
        kit.setContentsMargins(0, 0, 0, 0)
        kit.setSpacing(THEME.space_md)
        self.kit_makes_spin = int_field(0, 20000, " mL", tr("The volume the whole kit makes, from its sheet"), empty_at_zero=True)
        self.kit_makes_spin.setValue(1000)
        self.kit_makes_spin.valueChanged.connect(self._sync)
        form_row(kit, tr("Kit makes"), self.kit_makes_spin)
        self.kit_want_spin = int_field(0, 20000, " mL", tr("The smaller volume you want to mix now"), empty_at_zero=True)
        self.kit_want_spin.setValue(300)
        self.kit_want_spin.valueChanged.connect(self._sync)
        form_row(kit, tr("I want"), self.kit_want_spin)
        self.part_spins = []
        for label in _PART_LABELS:
            spin = decimal_field(0, 20000, " mL", tr("How much of this part the kit's sheet takes for its whole volume"))
            spin.valueChanged.connect(self._sync)
            form_row(kit, label, spin)
            self.part_spins.append(spin)
        self.kit_label = body_label()
        kit.addWidget(self.kit_label)
        self.kit_hint = hint_label()
        kit.addWidget(self.kit_hint)
        layout.addWidget(self.kit_box)

        self.messages = HintList()
        layout.addWidget(self.messages)
        self.source_label = SourceLabel()
        layout.addWidget(self.source_label)
        self._on_product()

    def _product(self) -> Optional[Product]:
        return self._data.product(self.product_combo.currentData() or "")

    def _on_product(self, *_args) -> None:
        product = self._product()
        blocked = self.dilution_combo.blockSignals(True)
        self.dilution_combo.clear()
        for entry in product.dilutions if product else ():
            self.dilution_combo.addItem(entry.label, entry.ratio)
        self.dilution_combo.blockSignals(blocked)
        self._sync()

    def dilution_text(self) -> str:
        return (self.dilution_combo.currentData() or "") if self._product() is not None else self.dilution_edit.text().strip()

    def _sync(self, *_args) -> None:
        by_kit = self.mode_choice.currentData() == MODE_KIT
        product = None if by_kit else self._product()
        self.dilution_box.setVisible(not by_kit)
        self.kit_box.setVisible(by_kit)
        for widget in (self.dilution_combo, self._dilution_label):
            widget.setVisible(product is not None)
        for widget in (self.dilution_edit, self._dilution_edit_label):
            widget.setVisible(product is None)
        if by_kit:
            self.messages.set_lines([("warning", self._show_kit())])
            self.source_label.show_source("", "")
            return
        dilution = product.dilution(self.dilution_text()) if product is not None else None
        self._show_dilution(product)
        notes = [dilution.note if dilution else "", product.note if product else ""]
        self.messages.set_lines([("muted", note) for note in notes])
        self.source_label.show_source(product.source_name if product else "", product.source if product else "")

    def _show_dilution(self, product: Optional[Product]) -> None:
        parts, volume = parse_dilution(self.dilution_text()), self.volume_spin.value()
        amounts = measure_text(product, parts, volume) if parts is not None and volume > 0 else ""
        makes = ""
        if parts is not None and self.have_spin.value() > 0:
            makes = tr(
                "{amount} of {word} makes {volume} at this dilution.",
                amount=format_ml(self.have_spin.value()),
                word=chemical_word(product),
                volume=format_ml(working_volume(parts, self.have_spin.value())),
            )
        self.amounts_label.setText(amounts)
        self.amounts_label.setVisible(bool(amounts))
        self.amounts_hint.setVisible(not amounts)
        self.makes_label.setText(makes)
        self.makes_label.setVisible(bool(makes))

    def _show_kit_result(self, result: str, prompt: str = "") -> None:
        self.kit_label.setText(result)
        self.kit_label.setVisible(bool(result))
        self.kit_hint.setText(prompt)
        self.kit_hint.setVisible(bool(prompt))

    def _show_kit(self) -> str:
        """Fill the kit result. Returns a warning when the kit's figures do not add up."""
        amounts = [spin.value() for spin in self.part_spins]
        makes, want = self.kit_makes_spin.value(), self.kit_want_spin.value()
        if makes <= 0 or want <= 0:
            self._show_kit_result("", tr("Type the volume the kit makes and the volume you want."))
            return ""
        scaled = scale_kit(amounts, makes, want)
        if scaled is None:
            self._show_kit_result("")
            return tr("The parts add up to more than the kit makes. Check the figures from the kit's sheet.")
        parts, water = scaled
        lines = [f"{label}: {format_ml(amount)}" for label, amount in zip(_PART_LABELS, parts) if amount > 0]
        if not lines:
            self._show_kit_result("", tr("Type the amount of each part from the kit's sheet."))
            return ""
        lines.append(tr("Water: {volume}", volume=format_ml(water)))
        self._show_kit_result("\n".join(lines))
        return ""
