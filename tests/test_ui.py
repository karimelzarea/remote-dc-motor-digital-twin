"""UI window checks. Skipped where Tkinter or a display is missing."""
import pytest

tk = pytest.importorskip("tkinter")
from ui import twin_ui


@pytest.fixture
def ui():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    app = twin_ui.DigitalTwinUI(root, dict(twin_ui.DEFAULTS, ui_port=5302))
    root.update()
    yield app
    app._close()


def sample(mode):
    return twin_ui.normalize_telemetry({"omega": 0.1, "theta": 0.9, "r": 1.0, "u": 2.0, "mode": mode})


@pytest.mark.parametrize("mode, with_ref, without_ref", [("speed", "plot_speed", "plot_position"),
                                                        ("position", "plot_position", "plot_speed")])
def test_reference_is_drawn_on_the_controlled_variable(ui, mode, with_ref, without_ref):
    ui.samples.extend([sample(mode)] * 3)
    ui._refresh_plots()

    def finite_reference(plot):
        return [v for name, seq, _ in plot.series if name == "Reference" for v in seq if v == v]
    assert finite_reference(getattr(ui, with_ref)) == [1.0] * 3
    assert finite_reference(getattr(ui, without_ref)) == []


def test_packet_statistics_are_visible_at_the_default_size(ui):
    label = ui.packets_label
    assert label.winfo_ismapped()
    assert label.winfo_rooty() + label.winfo_height() <= ui.root.winfo_rooty() + ui.root.winfo_height()


def test_dropdown_text_is_readable(ui):
    style = twin_ui.ttk.Style()
    assert style.lookup("TCombobox", "fieldbackground", ["readonly"]) == "#17253a"


def test_shaft_view_is_not_clipped(ui):
    ui._draw_shaft()
    box = ui.shaft.bbox("all")
    assert box[1] >= 0 and box[3] <= ui.shaft.winfo_height()
    assert box[3] - box[1] >= 100
