"""Full-width Material sliders using the project client's local Overlay boundary."""

import flet as ft


def slider_row(slider: ft.Slider, key: str):
    slider.expand = True
    slider.key = key
    return ft.Row(controls=[slider], spacing=0)
