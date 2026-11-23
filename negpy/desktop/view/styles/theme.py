from dataclasses import dataclass, field
from typing import Dict


@dataclass(frozen=True)
class ThemeConfig:
    """
    Centralized UI styling constants.
    """

    # Fonts (families are resolved at runtime in styles/fonts.py). Four roles, in px:
    # small = caption/hint, base = body (also the QSS global), header = section, title = dialog.
    font_size_small: int = 12
    font_size_base: int = 13
    font_size_header: int = 14
    font_size_title: int = 16
    # Chart axis and swatch captions only: the one size below the reading scale.
    font_size_micro: int = 9

    # Colors. Every surface is black: hover, selection and edges take tints of the warm accent, never a gray.
    # bg_dark is also the macOS window background (view/mac_window.py): an alternate theme updates that fix.
    bg_dark: str = "#000000"
    bg_panel: str = "#000000"
    bg_input: str = "#000000"
    bg_card: str = "#000000"
    bg_header: str = "#000000"
    bg_selected: str = "#2A1717"
    bg_hover: str = "#1F1111"
    bg_menu_selected: str = "#3A1F1F"
    # A checked toggle and a segmented control's current choice; also the Scan button's tint
    # while it cannot start or while it reads Stop.
    bg_checked: str = "#4B3535"
    bg_checked_hover: str = "#573A39"
    border_checked: str = "#734848"
    border_checked_hover: str = "#8A5252"
    # The primary action: the strongest button on a panel.
    bg_primary: str = "#7A4140"
    bg_primary_hover: str = "#8A4847"
    # An edited card's frame-scope stripe and lit Frame icon; a roll-scope card takes border_checked_hover.
    border_scope_frame: str = "#5D4B24"
    # The dot on an edited control. A warning takes a sign in warn_amber, never a dot.
    mark_edited: str = "#C79A3A"
    # The canvas strip's job bar: the one warm red bright enough to read as progress.
    progress_fill: str = "#9C3B3B"
    bg_accent_muted: str = "#221414"
    border_input: str = "#2E1C1C"
    border_primary: str = "#3A2424"
    border_color: str = "#4A2C2C"
    border_hover: str = "#6A3C3C"
    # Keyboard focus: a lighter accent edge than hover and the arrow-key row.
    border_focus: str = "#9A5A5A"
    border_indicator: str = "#6A3C3C"
    slider_disabled: str = "#4A3030"
    text_on_accent: str = "#FFFFFF"
    text_primary: str = "#E6E6E6"
    text_secondary: str = "#BDBDBD"
    # hint = readable secondary copy, above 4.5:1 on bg_panel and bg_card; muted = disabled
    # widgets only, under that ratio and too dim for text a user must read.
    text_hint: str = "#A4A4A4"
    text_muted: str = "#707070"
    text_unit: str = "#8A8A8A"
    warn_amber: str = "#C79A3A"
    # Marks drawn over the photo: white on a dark edge or plate, which reads on any picture.
    mark_photo: str = "#FFFFFF"
    # The dark edge or plate under a photo mark; each site sets its own alpha (templates.with_alpha).
    mark_shadow: str = "#000000"
    # Errors and invalid input. Error copy takes the lighter tier, as the channel colors do: error
    # falls under 4.5:1 on a card, and a lighter error would dim the white mark on a failed-frame badge.
    error: str = "#D32F2F"
    error_text: str = "#FF6868"

    # Spacing scale (px)
    space_xs: int = 2
    space_sm: int = 4
    space_md: int = 6
    space_lg: int = 8
    space_xl: int = 12
    space_2xl: int = 16

    # Radius scale (px)
    radius_sm: int = 3
    radius_md: int = 6
    radius_lg: int = 8

    # Surface overlay tokens (rgba). Integer alpha where a widget sheet reads it.
    surface_scrim: str = "rgba(5, 5, 5, 115)"
    surface_pill: str = "rgba(0, 0, 0, 140)"
    surface_reveal_flash: str = "rgba(138, 82, 82, 0.35)"  # border_checked_hover, faint
    surface_hover_faint: str = "#14C25050"  # #AARRGGBB, a faint accent: QColor reads it, not rgba()
    surface_overlay: str = "rgba(0,0,0,0.88)"
    # A card header over its chart: light enough for the chart to read through.
    header_veil: str = "rgba(0,0,0,0.55)"
    header_veil_hover: str = "rgba(40,20,20,0.62)"
    surface_overlay_hover: str = "rgba(40,20,20,0.88)"

    # Font weight scale
    weight_regular: int = 400
    weight_medium: int = 500
    weight_semibold: int = 600
    weight_bold: int = 700

    # Channel colors: fills (histogram, chart bands) and a lighter tier for text, dots and
    # slider handles, where the fill tier falls under 4.5:1 on the panel.
    channel_red: str = "#D32F2F"
    channel_green: str = "#388E3C"
    channel_blue: str = "#1976D2"
    channel_red_text: str = "#FF6868"
    channel_green_text: str = "#5ADC78"
    channel_blue_text: str = "#6398FF"
    # Subtractive filtration sliders.
    filter_cyan: str = "#00B1B1"
    filter_magenta: str = "#B100B1"
    filter_yellow: str = "#B1B100"
    # Dodge & Burn: the same amber and blue on the overlay, the mask list and the printing notes.
    dodge: str = "#E8C84A"
    burn: str = "#4A8FE8"
    # Contrast Mask band on the Analysis chart.
    chart_mask: str = "#AF8CFF"
    # Film-mode chips: orange mask, silver grey, slide blue.
    mode_c41: str = "#E08A3C"
    mode_bw: str = "#8C8C8C"
    mode_e6: str = "#4FB0D8"

    # Canvas background swatches, equal CIE L* steps from black to white.
    canvas_bg_black: str = "#000000"
    canvas_bg_dark_grey: str = "#3A3A3A"
    canvas_bg_mid_grey: str = "#6F6F6F"
    canvas_bg_light_grey: str = "#AAAAAA"
    canvas_bg_white: str = "#E8E8E8"

    # Status semantic
    status_success: str = "#33AD83"

    sidebar_expanded_defaults: Dict[str, bool] = field(
        default_factory=lambda: {
            "analysis": True,
            "baseline": True,
            "process": False,
            "color": True,
            "tone": True,
            "paper": True,
            "geometry": True,
            "autocrop": True,
            "optics": False,
            "assembly": False,
            "lab": True,
            "retouch": True,
        }
    )


THEME = ThemeConfig()
# Scene marks cycle through existing tokens; red is left out because it reads as an error or the selection mat.
SCENE_COLORS = (THEME.channel_blue, THEME.status_success, THEME.warn_amber, THEME.filter_magenta, THEME.filter_cyan, THEME.mode_c41)


def scene_color(ordinal: int) -> str:
    return SCENE_COLORS[(ordinal - 1) % len(SCENE_COLORS)]
