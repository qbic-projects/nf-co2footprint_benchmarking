"""
Manuscript figure of an nf-co2footprint HTML report, from screenshots, as a
landscape figure at GigaScience's 170 mm page width:

  (a) left: the report itself down to the task timeline, cut to fit (the
      optimization section and everything after it and the explanatory
      paragraphs removed; the per-process plot, sorted with the report's own
      button, shows the top N processes; the swimlanes show the first lanes
      that fit), with frames marking where (b) and (c) come from
  (b) right, top: the total-emissions cards (CO2e, energy and the
      equivalents) in one row
  (c) right, below: the per-process CO2e plot (the report's default view),
      sorted with the report's own "Sort by value" (median per task), top N
      (default 7)

(b) and (c) keep the report's look (fonts, weights, colors, layout); only
their text is scaled up, just enough to reach >= 7 pt at the panel width.
Screenshots are taken with a headless Chrome (fetched by kaleido) driven by
Playwright, which is not a project dependency:

    uv run --with playwright python -m scripts.visualization.report_screenshot_figure \\
        <co2footprint_report.html> [out/figures/html_report_overview] [top_n]

The report's fonts are not embedded in it (system stack for the page, Open
Sans for the plots). Install Open Sans and Roboto so the screenshots look as
in a standard browser; otherwise Chrome falls back to another sans-serif.
"""

import json
import math
import sys
import tempfile
from pathlib import Path

import kaleido
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from PIL import Image

SCALE = 3  # device pixels per CSS pixel
PAGE_WIDTH = 1400  # CSS px, viewport of the overview
# (a) swimlanes: plot height around the lanes (axes, margins) and minimum
# plot height, CSS px.
SWIMLANE_FRAME_PX, SWIMLANE_MIN_PX = 120, 260
CARDS_VIEWPORT, CARDS_ZOOM = 2000, 1.6  # (b): cards in one row, magnified
PROCESS_PLOT_WIDTH = 900  # CSS px, (c)
# The report's text sizes that get scaled up (CSS px): card labels and
# values, the per-process plot's tick labels and axis title.
CARD_LABEL_PX, CARD_VALUE_PX = 16, 32
PLOT_TICK_PX, PLOT_TITLE_PX = 12, 14
TARGET_PT = 7.2  # a little above GigaScience's 7 pt minimum

FIG_WIDTH, GAP, LABEL = 170.0, 6.0, 5.0  # page width, column gap, label room [mm]
MARGIN = 1.5  # free space around the figure's edge [mm]
LEFT_WIDTH = 65.0  # (a) [mm]
RIGHT_WIDTH = FIG_WIDTH - 2 * MARGIN - GAP - LEFT_WIDTH
ZOOM_COLOR = "#D55E00"
MM = 1 / 25.4
PT_PER_MM = 72 / 25.4

# JS: after the report's own "Sort by value" (median per task, largest on
# top), show only the top `keep` processes; returns them with their median.
_TOP_PROCESSES_JS = """(keep) => {
    const gd = document.getElementById('process-emissions-plot');
    // The categories the plot shows: the report's sort list can repeat
    // labels that are identical after truncation.
    const order = gd._fullLayout.yaxis._categories;
    const n = order.length;
    Plotly.relayout(gd, {'yaxis.range': [n - keep - 0.5, n - 0.5]});
    const median = (v) => { const s = [...v].sort((a, b) => a - b), m = s.length >> 1;
        return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
    return order.slice(-keep).reverse().map(c => {
        const t = gd.data.find(d => d.name === c);
        return [c, +median(t.x).toFixed(2)];
    });
}"""


# JS: bounding box of the five total-emission cards (page coordinates).
_CARDS_BOX_JS = """() => {
    const rs = [...document.querySelectorAll('#co2e-total-card_tabpanel .card')]
        .map(e => e.getBoundingClientRect());
    const x0 = Math.min(...rs.map(r => r.left)), x1 = Math.max(...rs.map(r => r.right));
    const y0 = Math.min(...rs.map(r => r.top)), y1 = Math.max(...rs.map(r => r.bottom));
    return {x: x0 + scrollX, y: y0 + scrollY, w: x1 - x0, h: y1 - y0};
}"""


def _px_for_pt(pt, panel_mm, css_width):
    """CSS px a text needs to be `pt` tall at print size, when css_width
    CSS px are shown at panel_mm."""
    return math.ceil(pt / PT_PER_MM * css_width / panel_mm)


def _open_report(p, chrome, report, width=PAGE_WIDTH, zoom=1.0):
    browser = p.chromium.launch(executable_path=chrome)
    page = browser.new_page(
        viewport={"width": width, "height": 1000},
        device_scale_factor=SCALE,
        timezone_id="Europe/Berlin",  # plot axes in the run's local time
    )
    page.goto(f"file://{report}")
    page.wait_for_timeout(4000)
    if zoom != 1.0:
        page.evaluate(f"document.body.style.zoom = '{zoom}'")
        page.wait_for_timeout(500)
    return browser, page


def _scroll_top(page):
    """Clicking the report's buttons scrolls the page; back to the top so the
    sticky navbar is captured in place."""
    page.evaluate("() => window.scrollTo(0, 0)")
    page.wait_for_timeout(300)


def _box(page, selector):
    return page.evaluate(
        f"""() => {{ const r = document.querySelector('{selector}').getBoundingClientRect();
        return {{x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height}}; }}"""
    )


def _capture_cards(p, chrome, report, out_dir):
    """(b): the cards in one row, with the heading and tabs above them."""
    browser, page = _open_report(p, chrome, report, CARDS_VIEWPORT, CARDS_ZOOM)
    # getBoundingClientRect already returns zoomed coordinates.
    width = page.evaluate(_CARDS_BOX_JS)["w"] + 20
    label_px = _px_for_pt(TARGET_PT, RIGHT_WIDTH, width / CARDS_ZOOM)
    # Values (already large in the report) grow less, so they stay on one
    # line in the cards.
    value_px = max(CARD_VALUE_PX, round(1.45 * label_px))
    page.add_style_tag(
        content=f".metric-title {{ font-size: {label_px}px !important; line-height: 1.15; }}"
        f".metric {{ font-size: {value_px}px !important; white-space: nowrap; }}"
    )
    page.wait_for_timeout(500)
    h = _box(page, "#metrics-total")
    c = page.evaluate(_CARDS_BOX_JS)
    _scroll_top(page)
    page.screenshot(
        path=out_dir / "cards.png", full_page=True,
        clip={"x": c["x"] - 10, "y": h["y"] - 8,
              "width": c["w"] + 20, "height": c["y"] + c["h"] - h["y"] + 18},
    )
    browser.close()


def _capture_processes(p, chrome, report, out_dir, top_n):
    """(c): per-process CO2e (the report's default view), sorted with the
    report's own button (median per task), top N; returns the kept processes
    with their median CO2e per task [g]."""
    browser, page = _open_report(p, chrome, report)
    page.click("#pe-btn-sort")
    page.wait_for_timeout(1500)
    kept = page.evaluate(_TOP_PROCESSES_JS, top_n)
    page.wait_for_timeout(1000)
    # Text scaled up to TARGET_PT at the panel width; rows scaled along.
    tick_px = _px_for_pt(TARGET_PT, RIGHT_WIDTH, PROCESS_PLOT_WIDTH)
    title_px = round(PLOT_TITLE_PX * tick_px / PLOT_TICK_PX)
    row_px = round(42 * tick_px / PLOT_TICK_PX * 0.7)  # report: 42 px per process
    page.evaluate(
        f"""() => Plotly.relayout('process-emissions-plot', {{
            width: {PROCESS_PLOT_WIDTH}, height: {90 + 3 * title_px + row_px * top_n},
            'font.size': {tick_px}, 'xaxis.title.font.size': {title_px},
            'margin.t': 15, 'margin.b': {2 * title_px + tick_px + 20},
            'margin.l': {round(tick_px * 0.62 * max(len(c) for c, _ in kept)) + 20},
        }})"""
    )
    page.add_style_tag(content=".modebar-container { display: none !important; }")
    page.wait_for_timeout(2000)
    r = _box(page, "#process-emissions-plot")
    _scroll_top(page)
    page.screenshot(
        path=out_dir / "processes.png", full_page=True,
        clip={"x": r["x"], "y": r["y"], "width": PROCESS_PLOT_WIDTH, "height": r["h"]},
    )
    browser.close()
    return kept


def _capture_overview(p, chrome, report, out_dir, ratio, top_n):
    """Write overview.png (a), cut to a height/width close to `ratio`
    where possible, and zoom_boxes.json marking (b) and (c)."""
    browser, page = _open_report(p, chrome, report)
    page.add_style_tag(content="p.mt-3 { display: none !important; }")
    # The per-process plot sorted with the report's own button in its
    # default (CO2e) view, top N; the report sets its height (42 px per
    # process).
    page.click("#pe-btn-sort")
    page.wait_for_timeout(1500)
    page.evaluate(_TOP_PROCESSES_JS, top_n)
    page.wait_for_timeout(1500)

    def cut():
        # Everything from the optimization section on is cut.
        return _box(page, "#optimization-container")["y"] - 8

    def swimlanes(height):
        """Swimlanes at `height` px, showing only as many of the first
        (earliest) lanes as fit at the report's own lane spacing."""
        lanes = page.evaluate(
            "() => { const gd = document.getElementById('process-swimlane-plot');"
            " return [gd._fullLayout.height, gd._fullLayout.yaxis.range[0]]; }"
        )
        spacing = (lanes[0] - SWIMLANE_FRAME_PX) / (lanes[1] + 0.5)
        n = max(3, int((height - SWIMLANE_FRAME_PX) / spacing))
        page.evaluate(
            f"() => Plotly.relayout('process-swimlane-plot', {{height: {height},"
            f" 'yaxis.range': [{n - 0.5}, -0.5], 'yaxis.autorange': false}})"
        )
        page.wait_for_timeout(1500)

    # The swimlanes take up what is too much (or left) for the target ratio;
    # if they reach their minimum, the timeline plot gets lower.
    target = ratio * PAGE_WIDTH
    sw_height = page.evaluate(
        "() => document.getElementById('process-swimlane-plot')._fullLayout.height"
    )
    swimlanes(max(SWIMLANE_MIN_PX, sw_height - (cut() - target)))
    excess = cut() - target
    if excess > 0:
        height = page.evaluate("() => document.getElementById('ci-plot')._fullLayout.height")
        page.evaluate(
            f"() => Plotly.relayout('ci-plot', {{height: {max(260, height - excess)}}})"
        )
        page.wait_for_timeout(1500)

    h, c = _box(page, "#metrics-total"), page.evaluate(_CARDS_BOX_JS)
    t, bt = _box(page, "#metrics-plot"), _box(page, "#process-emissions-plot")
    zoom_boxes = {
        "b": [SCALE * (c["x"] - 12), SCALE * (h["y"] - 8),
              SCALE * (c["w"] + 24), SCALE * (c["y"] + c["h"] - h["y"] + 16)],
        "c": [SCALE * (bt["x"] - 12), SCALE * (t["y"] - 8),
              SCALE * (bt["w"] + 24), SCALE * (bt["y"] + bt["h"] - t["y"] + 16)],
    }
    (out_dir / "zoom_boxes.json").write_text(json.dumps(zoom_boxes))
    _scroll_top(page)
    page.screenshot(
        path=out_dir / "overview.png", full_page=True,
        clip={"x": 0, "y": 0, "width": PAGE_WIDTH, "height": cut()},
    )
    browser.close()


def _right_column(cards, proc):
    """Heights of (b) and (c) [mm] at RIGHT_WIDTH, and the figure height."""
    hb = RIGHT_WIDTH * cards.height / cards.width
    hc = RIGHT_WIDTH * proc.height / proc.width
    return hb, hc, MARGIN + LABEL + hb + LABEL + hc + MARGIN


def capture(report: Path, out_dir: Path, top_n: int = 7) -> list:
    """Write all screenshots to out_dir; return the processes in (c) with
    their total energy [Wh]."""
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    chrome = kaleido.get_chrome_sync()
    report = report.resolve()
    with sync_playwright() as p:
        _capture_cards(p, chrome, report, out_dir)
        kept = _capture_processes(p, chrome, report, out_dir, top_n)
        *_, height = _right_column(
            Image.open(out_dir / "cards.png"), Image.open(out_dir / "processes.png")
        )
        ratio = (height - 2 * MARGIN - LABEL) / LEFT_WIDTH
        _capture_overview(p, chrome, report, out_dir, ratio, top_n)
    return kept


def compose(shots: Path, out_stem: Path) -> tuple[float, float]:
    """(a) on the left, (b) above (c) on the right; returns the figure size
    in mm."""
    over = Image.open(shots / "overview.png")
    cards = Image.open(shots / "cards.png")
    proc = Image.open(shots / "processes.png")
    zoom_boxes = json.loads((shots / "zoom_boxes.json").read_text())

    hb, hc, height = _right_column(cards, proc)
    # (a) as tall as the right column; narrower than LEFT_WIDTH if it could
    # not be cut short enough.
    ha = height - 2 * MARGIN - LABEL
    wa = min(LEFT_WIDTH, ha * over.width / over.height)
    ha = wa * over.height / over.width

    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    fig = plt.figure(figsize=(FIG_WIDTH * MM, height * MM))

    def add_image(img, x, y_top, w, h, text):
        ax = fig.add_axes(
            [x / FIG_WIDTH, 1 - (y_top + h) / height, w / FIG_WIDTH, h / height]
        )
        ax.imshow(img, interpolation="lanczos")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_edgecolor("0.6")
            spine.set_linewidth(0.5)
        fig.text(x / FIG_WIDTH, 1 - (y_top - 1.2) / height, text, fontsize=9,
                 fontweight="bold", va="bottom", ha="left")
        return ax

    ax_a = add_image(over, MARGIN, MARGIN + LABEL, wa, ha, "(a)")
    for key, (x, y, w, h) in zoom_boxes.items():
        ax_a.add_patch(
            Rectangle((x, y), w, h, fill=False, edgecolor=ZOOM_COLOR, linewidth=0.9)
        )
        # Label in the frame's top right corner, next to the section heading.
        ax_a.text(x + w - 25, y + 20, key, color=ZOOM_COLOR, fontsize=7,
                  fontweight="bold", ha="right", va="top")
    x_right = FIG_WIDTH - MARGIN - RIGHT_WIDTH
    add_image(cards, x_right, MARGIN + LABEL, RIGHT_WIDTH, hb, "(b)")
    add_image(proc, x_right, MARGIN + 2 * LABEL + hb, RIGHT_WIDTH, hc, "(c)")

    out_stem.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(f"{out_stem}.pdf", dpi=600)
    plt.close(fig)
    print(f"(a) {wa:.1f} x {ha:.1f} mm, right column {RIGHT_WIDTH:.1f} mm wide")
    return FIG_WIDTH, height


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__, file=sys.stderr)
        sys.exit(1)
    report = Path(sys.argv[1])
    out_stem = Path(sys.argv[2] if len(sys.argv) > 2 else "out/figures/html_report_overview")
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 7
    with tempfile.TemporaryDirectory() as tmp:
        kept = capture(report, Path(tmp), top_n)
        w, h = compose(Path(tmp), out_stem)
    print(f"Saved {out_stem}.pdf ({w:.0f} x {h:.1f} mm)")
    print("Processes in (c), median CO2e per task [g]:", kept)


if __name__ == "__main__":
    main()
