"""The Phase 2 demonstration uses simulated agents, not AI or analytics."""

import asyncio

from app.scheduler import TaskSpec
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
