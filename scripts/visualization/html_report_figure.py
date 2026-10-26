"""
Manuscript figure of an nf-co2footprint HTML report, from screenshots:

  (a) the report itself, shortened: everything down to the optimization
      section (the per-task table, options and references are cut, as are
      the per-process swimlanes and the explanatory paragraphs; plots are
      lower), with frames marking where (b) and (c) come from
  (b) the total-emissions cards (CO2e, energy and the equivalents) in one
      row, enlarged
  (c) the per-process energy plot, the top N (default 12) processes by total energy

Built directly at GigaScience's 170 mm page width; the enlarged panels keep
the report's text at >= 7 pt. Screenshots are taken with a headless Chrome
(fetched by kaleido) driven by Playwright, which is not a project dependency:

    uv run --with playwright python -m scripts.visualization.html_report_figure \\
        <co2footprint_report.html> [out/figures/html_report_overview] [top_n]
"""

import json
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
ZOOM_COLOR = "#D55E00"
MM = 1 / 25.4


def _open_report(p, chrome, report, width=1400, zoom=1.0):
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


def _box(page, selector):
    return page.evaluate(
        f"""() => {{ const r = document.querySelector('{selector}').getBoundingClientRect();
        return {{x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height}}; }}"""
    )


def capture(report: Path, out_dir: Path, top_n: int = 12) -> list:
    """Write overview.png, emissions.png, processes.png and zoom_boxes.json
    to out_dir; return the kept processes with their total energy [Wh]."""
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    chrome = kaleido.get_chrome_sync()
    report = report.resolve()
    with sync_playwright() as p:
        # (a) Overview: drop the swimlanes (one lane per process) and the
        # explanatory paragraphs, shorten the plots and cut everything from
        # the task table on.
        browser, page = _open_report(p, chrome, report)
        page.add_style_tag(
            content="#process-swimlane-plot, #process-swimlane-plot-title, p.mt-3, "
            "#memory-optimization-text { display: none !important; }"
        )
        page.evaluate(
            """() => {
            Plotly.relayout('process-emissions-plot', {height: 380});
            Plotly.relayout('ci-plot', {height: 320});
            Plotly.relayout('memory-optimization-plot', {height: 240});
        }"""
        )
        page.wait_for_timeout(1500)
        cut = _box(page, "#tasks")["y"] - 24
        zoom_boxes = {}
        for key, top, bottom in [
            ("b", "#metrics-total", "#co2e-total-card_tabpanel"),
            ("c", "#metrics-plot", "#process-emissions-plot"),
        ]:
            t, bt = _box(page, top), _box(page, bottom)
            zoom_boxes[key] = [
                SCALE * (bt["x"] - 12), SCALE * (t["y"] - 8),
                SCALE * (bt["w"] + 24), SCALE * (bt["y"] + bt["h"] - t["y"] + 16),
            ]
        (out_dir / "zoom_boxes.json").write_text(json.dumps(zoom_boxes))
        page.screenshot(
            path=out_dir / "overview.png", full_page=True,
            clip={"x": 0, "y": 0, "width": 1400, "height": cut},
        )
        browser.close()

        # (b) Total-emissions cards in one row, as in the report; larger
        # labels and values so they stay >= 7 pt at the panel width.
        browser, page = _open_report(p, chrome, report, width=2000, zoom=1.6)
        page.add_style_tag(
            content=".metric-title { font-size: 24px !important; line-height: 1.15; }"
            ".metric { font-size: 38px !important; }"
        )
        page.wait_for_timeout(300)
        h = _box(page, "#metrics-total")
        # Union of the cards: their row is wider than the panel itself.
        # getBoundingClientRect already returns zoomed coordinates.
        c = page.evaluate(
            """() => {
            const rs = [...document.querySelectorAll('#co2e-total-card_tabpanel *')]
                .map(e => e.getBoundingClientRect()).filter(r => r.width && r.height);
            const x0 = Math.min(...rs.map(r => r.left)), x1 = Math.max(...rs.map(r => r.right));
            return {x: x0 + scrollX, w: x1 - x0,
                    bottom: Math.max(...rs.map(r => r.bottom)) + scrollY};
        }"""
        )
        page.screenshot(
            path=out_dir / "emissions.png", full_page=True,
            clip={"x": c["x"] - 10, "y": h["y"] - 8,
                  "width": c["w"] + 20, "height": c["bottom"] - h["y"] + 18},
        )
        browser.close()

        # (c) Per-process energy, sorted by total energy per process (the
        # report's own "Sort by value" does not sort by the total), largest
        # on top, top N only, larger fonts.
        browser, page = _open_report(p, chrome, report)
        page.click("#pe-btn-energy")
        page.wait_for_timeout(1000)
        kept = page.evaluate(
            f"""() => {{
            const gd = document.getElementById('process-emissions-plot');
            const totals = {{}};
            for (const t of gd.data) {{
                if (t.visible === false) continue;
                const cats = Array.isArray(t.y) ? t.y : [];
                t.x.forEach((v, i) => {{ const c = cats[i] ?? t.name;
                    totals[c] = (totals[c] || 0) + (+v || 0); }});
            }}
            const order = Object.keys(totals).sort((a, b) => totals[a] - totals[b]);
            const n = order.length, keep = {top_n};
            Plotly.relayout(gd, {{
                'yaxis.categoryorder': 'array', 'yaxis.categoryarray': order,
                'yaxis.range': [n - keep - 0.5, n - 0.5],
                'height': 170 + 38 * keep, 'width': 1000,
                'font.size': 24, 'xaxis.title.font.size': 26,
                'margin.l': 400, 'margin.t': 20, 'margin.b': 90,
            }});
            return order.slice(-keep).reverse().map(c => [c, +totals[c].toFixed(2)]);
        }}"""
        )
        page.add_style_tag(content=".modebar-container { display: none !important; }")
        page.wait_for_timeout(2000)
        r = _box(page, "#process-emissions-plot")
        page.screenshot(
            path=out_dir / "processes.png", full_page=True,
            clip={"x": r["x"], "y": r["y"], "width": 1000, "height": r["h"]},
        )
        browser.close()
    return kept


def compose(shots: Path, out_stem: Path) -> tuple[float, float]:
    """(a) on the left, (b) above (c) on the right, both columns the same
    height; returns the figure size in mm."""
    over = Image.open(shots / "overview.png")
    emis = Image.open(shots / "emissions.png")
    proc = Image.open(shots / "processes.png")
    zoom_boxes = json.loads((shots / "zoom_boxes.json").read_text())

    width, gap, label = 170.0, 6.0, 5.0  # page width, column gap, label room [mm]
    ra, rb, rc = (im.height / im.width for im in (over, emis, proc))
    # Equal column heights: ra*wl = (rb + rc)*wr + label, wl + wr = width - gap
    wl = ((rb + rc) * (width - gap) + label) / (ra + rb + rc)
    wr = width - gap - wl
    ha, hb, hc = ra * wl, rb * wr, rc * wr
    height = label + ha

    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    fig = plt.figure(figsize=(width * MM, height * MM))

    def add_image(img, x, y_top, w, h, text):
        ax = fig.add_axes([x / width, 1 - (y_top + h) / height, w / width, h / height])
        ax.imshow(img, interpolation="lanczos")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_edgecolor("0.6")
            spine.set_linewidth(0.5)
        fig.text(x / width, 1 - (y_top - 1.2) / height, text, fontsize=9,
                 fontweight="bold", va="bottom", ha="left")
        return ax

    ax_a = add_image(over, 0, label, wl, ha, "(a)")
    for key, (x, y, w, h) in zoom_boxes.items():
        ax_a.add_patch(
            Rectangle((x, y), w, h, fill=False, edgecolor=ZOOM_COLOR, linewidth=0.9)
        )
        ax_a.text(x + w - 30, y + 40, key, color=ZOOM_COLOR, fontsize=7,
                  fontweight="bold", ha="right", va="top")
    add_image(emis, wl + gap, label, wr, hb, "(b)")
    add_image(proc, wl + gap, 2 * label + hb, wr, hc, "(c)")

    out_stem.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(f"{out_stem}.pdf", dpi=600)
    plt.close(fig)
    return width, height


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__, file=sys.stderr)
        sys.exit(1)
    report = Path(sys.argv[1])
    out_stem = Path(sys.argv[2] if len(sys.argv) > 2 else "out/figures/html_report_overview")
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 12
    with tempfile.TemporaryDirectory() as tmp:
        kept = capture(report, Path(tmp), top_n)
        w, h = compose(Path(tmp), out_stem)
    print(f"Saved {out_stem}.pdf ({w:.0f} x {h:.1f} mm)")
    print("Processes in (c), total energy [Wh]:", kept)


if __name__ == "__main__":
    main()
