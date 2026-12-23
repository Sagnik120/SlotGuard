"""Turn bench/results/*.json into README-ready markdown tables + SVG charts (no plotting deps).

python -m bench.summarize bench/results/matrix_*.json bench/results/spike_*.json
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT_DIR = Path(__file__).parent.parent / "docs" / "images"
# Colour-blind-safe palette (Okabe-Ito)
COLORS = {
    "pessimistic": "#E69F00",
    "optimistic": "#56B4E9",
    "constraint": "#009E73",
    "serializable": "#CC79A7",
    "temporal_pk": "#0072B2",
    "pessimistic_advisory": "#D55E00",
    "naive": "#999999",
}


def spike_table(d: dict) -> str:
    rows = [
        f"**Spike:** {d['clients']} clients released at t=0 on {d['slots']} identical slots · pool {d['env']['pool_size']} · "
        f"PostgreSQL {d['env'].get('server_version', '?')} · median of {len(next(iter(d['cells'].values()))['runs'])} runs\n",
        "| Strategy | Created | 409 conflicts | Errors | **Double-bookings** | p50 | p95 | p99 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, c in d["cells"].items():
        flag = "✅ 0" if c["double_bookings"] == 0 else f"❌ {c['double_bookings']:g}"
        rows.append(
            f"| `{name}` | {c['created']:g} | {c['conflicts']:g} | {c['errors']:g} | {flag} | {c['p50_ms']:g} ms | {c['p95_ms']:g} ms | {c['p99_ms']:g} ms |"
        )
    return "\n".join(rows)


def bug_surface_table(d: dict) -> str:
    rows = [
        f"**Naive bug surface:** {d['clients']} clients, pool {d['env']['pool_size']}, median of 3 runs. "
        "`rtt` = simulated app<->DB round-trip between the SELECT and the INSERT.\n",
        "| rtt | hot slots | bookings created | overlapping pairs (audit) |",
        "|---|---|---|---|",
    ]
    for r in d["rows"]:
        rows.append(
            f"| {r['rtt_ms']} ms | {r['slots']} | {r['created']:g} | {'❌ ' if r['double_bookings'] else ''}{r['double_bookings']:g} |"
        )
    return "\n".join(rows)


def matrix_table(d: dict) -> str:
    cells = d["cells"]
    hots = sorted({c["hot"] for c in cells.values()})
    names = list(dict.fromkeys(c["strategy"] for c in cells.values()))
    head = "| Hot resources | " + " | ".join(f"`{n}` p95 · goodput/s · retries" for n in names) + " |"
    rows = [
        f"**Matrix:** {d['requests']} requests from {d['clients']} concurrent clients · random 30-min slots from "
        f"{d['slots_per_resource']} per resource · pool {d['env']['pool_size']} · median of 3 runs\n",
        head,
        "|" + "---|" * (len(names) + 1),
    ]
    for h in hots:
        parts = []
        for n in names:
            c = cells.get(f"{h}:{n}")
            parts.append("n/a" if c is None else f"{c['p95_ms']:g} ms · {c['goodput_rps']:g} · {c['retries']:g}")
        rows.append(f"| {h:,} | " + " | ".join(parts) + " |")
    return "\n".join(rows)


def line_chart(d: dict, metric: str, title: str, ylabel: str, path: Path, log_y: bool = True) -> None:
    cells = d["cells"]
    hots = sorted({c["hot"] for c in cells.values()})
    names = list(dict.fromkeys(c["strategy"] for c in cells.values()))
    W, H, L, R, T, B = 760, 420, 70, 170, 50, 60
    pw, ph = W - L - R, H - T - B
    vals = [max(1e-3, cells[f"{h}:{n}"][metric]) for h in hots for n in names if f"{h}:{n}" in cells]
    lo, hi = min(vals), max(vals)
    if log_y:
        lo, hi = 10 ** math.floor(math.log10(lo)), 10 ** math.ceil(math.log10(hi))
        fy = lambda v: T + ph - (math.log10(max(v, lo)) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * ph  # noqa: E731
        ticks = [10**e for e in range(int(math.log10(lo)), int(math.log10(hi)) + 1)]
    else:
        lo, hi = 0, hi * 1.1
        fy = lambda v: T + ph - (v - lo) / (hi - lo) * ph  # noqa: E731
        ticks = [hi * i / 5 for i in range(6)]
    fx = lambda i: L + (i / max(1, len(hots) - 1)) * pw  # noqa: E731
    s = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="system-ui,sans-serif" font-size="12">',
        f'<rect width="{W}" height="{H}" fill="white"/>',
        f'<text x="{L}" y="28" font-size="16" font-weight="600">{title}</text>',
    ]
    for t in ticks:
        y = fy(t)
        s.append(f'<line x1="{L}" x2="{L + pw}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e5e5e5"/>')
        s.append(f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#555">{t:g}</text>')
    for i, h in enumerate(hots):
        s.append(f'<text x="{fx(i):.1f}" y="{T + ph + 20}" text-anchor="middle" fill="#555">{h:,}</text>')
    s.append(f'<text x="{L + pw / 2}" y="{H - 15}" text-anchor="middle" fill="#333">hot resources (fewer = more contention)</text>')
    s.append(f'<text transform="translate(18,{T + ph / 2}) rotate(-90)" text-anchor="middle" fill="#333">{ylabel}</text>')
    for k, n in enumerate(names):
        pts = [(fx(i), fy(max(1e-3, cells[f"{h}:{n}"][metric]))) for i, h in enumerate(hots) if f"{h}:{n}" in cells]
        color = COLORS.get(n, "#333")
        s.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}"/>')
        for x, y in pts:
            s.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{color}"/>')
        ly = T + 10 + k * 22
        s.append(f'<rect x="{L + pw + 20}" y="{ly - 9}" width="14" height="4" fill="{color}"/>')
        s.append(f'<text x="{L + pw + 40}" y="{ly}" fill="#333">{n}</text>')
    s.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(s))


def main(paths: list[str]) -> None:
    for p in paths:
        d = json.loads(Path(p).read_text())
        if d["workload"] == "spike":
            print(spike_table(d), "\n")
        elif d["workload"] == "bug_surface":
            print(bug_surface_table(d), "\n")
        else:
            print(matrix_table(d), "\n")
            line_chart(d, "p95_ms", "p95 booking latency vs contention", "p95 latency (ms, log)", OUT_DIR / "matrix_p95.svg")
            line_chart(
                d,
                "goodput_rps",
                "Successful bookings per second vs contention",
                "goodput (bookings/s)",
                OUT_DIR / "matrix_goodput.svg",
                log_y=False,
            )
            print(f"charts -> {OUT_DIR}/matrix_p95.svg, matrix_goodput.svg\n")


if __name__ == "__main__":
    main(sys.argv[1:])
