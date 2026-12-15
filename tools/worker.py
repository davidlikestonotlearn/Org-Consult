"""Only fixed approved tools can run; no arbitrary code or commands are accepted."""

import json
import os
import socket
import sys
import time
from pathlib import Path

INPUT = Path("/input/sales.csv")
OUTPUT = Path("/output")
CHART_FILES = ("monthly_revenue.png", "product_revenue.png", "region_revenue.png")


def write_json(name: str, value: dict) -> None:
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=True, allow_nan=False), encoding="utf-8")


def charts(metrics: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    # CSV labels are literal text, not Matplotlib's dollar-delimited math syntax.
    matplotlib.rcParams["text.parse_math"] = False
    import matplotlib.pyplot as plt

    destination = OUTPUT / "charts"
    # Create the directory with host-cleanable permissions in one operation.
    # Windows-backed Docker mounts can permit mkdir while refusing chmod.
    previous_umask = os.umask(0)
    try:
        destination.mkdir(mode=0o777)
    finally:
        os.umask(previous_umask)
    series = (
        ("monthly_revenue_cents", "Revenue over observed months", "Observed month", CHART_FILES[0]),
        ("revenue_by_product_cents", "Revenue by product", "Product", CHART_FILES[1]),
        ("revenue_by_region_cents", "Revenue by region", "Region", CHART_FILES[2]),
    )
    for index, (key, title, xlabel, filename) in enumerate(series):
        values = metrics[key]
        # Floats are used only to position chart pixels, never to calculate metrics.
        amounts = [value / 100 for value in values.values()]
        figure, axis = plt.subplots(figsize=(9, 5), dpi=100)
        if index == 0:
            axis.plot(list(values), amounts, marker="o")
        else:
            axis.bar(list(values), amounts)
        axis.set(title=title, xlabel=xlabel, ylabel="Revenue (currency unspecified)")
        axis.tick_params(axis="x", labelrotation=35)
        figure.tight_layout()
        figure.savefig(destination / filename)
        plt.close(figure)


def probe() -> None:
    def writable(path: Path) -> bool:
        try:
            path.write_text("probe", encoding="utf-8")
            path.unlink()
            return True
        except OSError:
            return False

    try:
        with socket.create_connection(("1.1.1.1", 53), timeout=0.25):
            network_access = True
    except OSError:
        network_access = False
    tmp = os.statvfs("/tmp")
    scratch = Path("/tmp/fill-check")
    scratch_full = False
    try:
        with scratch.open("wb") as handle:
            for _ in range(20):
                handle.write(b"x" * 1024 * 1024)
    except OSError:
        scratch_full = True
    finally:
        scratch.unlink(missing_ok=True)
    write_json("probe.json", {
        "uid": os.getuid(),
        "root_writable": writable(Path("/write-check")),
        "input_writable": writable(Path("/input/write-check")),
        "output_writable": writable(OUTPUT / "write-check"),
        "network_access": network_access,
        "scratch_bytes": tmp.f_blocks * tmp.f_frsize,
        "scratch_enforced": scratch_full,
        "docker_socket_present": Path("/var/run/docker.sock").exists(),
        "environment_keys": sorted(os.environ),
    })


def main() -> None:
    tool = sys.argv[1] if len(sys.argv) == 2 else ""
    if tool in {"analysis", "charts"}:
        from tools.aggregate import calculate_metrics

        metrics = calculate_metrics(INPUT)
        write_json("metrics.json", metrics)
        if tool == "charts":
            charts(metrics)
    elif tool == "probe":
        probe()
    elif tool == "timeout":
        time.sleep(120)
    elif tool == "crash":
        os._exit(7)
    elif tool == "oom":
        blocks = []
        while True:
            blocks.append(bytearray(8 * 1024 * 1024))
    else:
        sys.exit(2)


if __name__ == "__main__":
    main()
