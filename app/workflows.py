"""Predefined sales workflows: simulated test roles and real Docker tools."""

import asyncio
import csv
from pathlib import Path

from app.docker_engine import DockerExecutionEngine
from app.scheduler import TaskFailure, TaskSpec
from app.validation import SalesRow


def simulated_sales_workflow(rows: list[SalesRow]) -> tuple[TaskSpec, ...]:
    row_count = len(rows)

    async def analyst(dependencies: dict) -> dict:
        await asyncio.sleep(1)
        return {"simulated": True, "message": "Simulated analysis finished.", "row_count": row_count}

    async def visualizer(dependencies: dict) -> dict:
        await asyncio.sleep(1)
        return {"simulated": True, "message": "Simulated visualization finished; no charts created."}

    async def writer(dependencies: dict) -> dict:
        await asyncio.sleep(0.1)
        return {
            "simulated": True,
            "message": "Simulated writing finished; no report created.",
            "received_from": list(dependencies),
        }

    return (
        TaskSpec("analyst", (), analyst),
        TaskSpec("visualizer", (), visualizer),
        TaskSpec("writer", ("analyst", "visualizer"), writer),
    )


def materialize_input(rows: list[SalesRow], run_dir: Path) -> None:
    destination = run_dir / "input"
    destination.mkdir(parents=True, exist_ok=True)
    destination.chmod(0o755)
    path = destination / "sales.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("date", "product", "region", "revenue", "units_sold"))
        for row in rows:
            revenue = f"{row.revenue_cents // 100}.{row.revenue_cents % 100:02d}"
            writer.writerow((row.date.isoformat(), row.product, row.region, revenue, row.units_sold))
    path.chmod(0o444)


def docker_sales_workflow(run_dir: Path, engine: DockerExecutionEngine) -> tuple[TaskSpec, ...]:
    async def analyst(dependencies: dict) -> dict:
        result = await engine.run_tool("analysis", run_dir / "input", run_dir / "analyst")
        return {
            "simulated": False,
            "metrics": result["data"],
            "metrics_path": "analyst/metrics.json",
            "audit_path": "analyst/audit.json",
            "container": result["audit"],
        }

    async def visualizer(dependencies: dict) -> dict:
        result = await engine.run_tool("charts", run_dir / "input", run_dir / "visualizer")
        return {
            "simulated": False,
            "metrics": result["data"],
            "charts": [
                "visualizer/charts/monthly_revenue.png",
                "visualizer/charts/product_revenue.png",
                "visualizer/charts/region_revenue.png",
            ],
            "audit_path": "visualizer/audit.json",
            "container": result["audit"],
        }

    async def writer(dependencies: dict) -> dict:
        if dependencies["analyst"]["metrics"] != dependencies["visualizer"]["metrics"]:
            raise TaskFailure("metrics_mismatch")
        return {
            "simulated": True,
            "message": "Tool results agree. Writer remains simulated; no AI or report created.",
            "received_from": list(dependencies),
            "report_ready": False,
        }

    # The inner tool deadline includes execution. These outer deadlines leave
    # room for Docker API calls and explicit container cleanup after cancellation.
    return (
        TaskSpec("analyst", (), analyst, 120),
        TaskSpec("visualizer", (), visualizer, 120),
        TaskSpec("writer", ("analyst", "visualizer"), writer),
    )
