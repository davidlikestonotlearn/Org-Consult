"""Restricted fixed Docker tools with cleanup before returning to the scheduler."""

import asyncio
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import docker
from docker.errors import DockerException, ImageNotFound, NotFound

from app.scheduler import TaskFailure

IMAGE = "org-consult-tools:phase3"
MEMORY_BYTES = 256 * 1024 * 1024
SCRATCH_BYTES = 16 * 1024 * 1024
TOOLS = frozenset({"analysis", "charts", "probe", "timeout", "crash", "oom"})
CHART_FILES = ("monthly_revenue.png", "product_revenue.png", "region_revenue.png")


class DockerToolError(TaskFailure):
    """Only a fixed safe code is exposed; daemon errors never reach users/logs."""


class DockerExecutionEngine:
    def __init__(self, client_factory: Callable | None = None, image: str = IMAGE) -> None:
        self.client_factory = client_factory or (lambda: docker.from_env(timeout=3))
        self.image = image

    async def run_tool(
        self, tool: str, input_dir: Path, output_dir: Path, *, timeout_seconds: float = 30
    ) -> dict:
        if tool not in TOOLS:
            raise DockerToolError("unsupported_tool")
        cancel = threading.Event()
        worker = asyncio.create_task(asyncio.to_thread(
            self._run_sync, tool, Path(input_dir), Path(output_dir), timeout_seconds, cancel
        ))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            # Cancelling to_thread alone leaves its container alive. Signal the
            # worker and wait until its stop/remove attempt has actually finished.
            cancel.set()
            while True:
                try:
                    await asyncio.shield(worker)
                    break
                except asyncio.CancelledError:
                    # Repeated shutdown signals must not abandon the same worker.
                    continue
                except DockerToolError as error:
                    if error.code == "cleanup_failed":
                        raise
                    break
                except TimeoutError:
                    break
            raise

    def _run_sync(
        self, tool: str, input_dir: Path, output_dir: Path, timeout_seconds: float, cancel: threading.Event
    ) -> dict:
        client = None
        container = None
        create_attempted = False
        name = f"org-consult-{uuid4().hex}"
        audit = {"tool": tool, "container_name": name, "container_id": None, "cleanup": {"removed": False}}
        error: BaseException | None = None
        output: dict = {}
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            output_dir.chmod(0o777)
            try:
                client = self.client_factory()
                client.ping()
            except Exception as failure:
                raise DockerToolError("docker_unavailable") from failure
            try:
                client.images.get(self.image)
            except ImageNotFound as failure:
                raise DockerToolError("image_missing") from failure

            create_attempted = True
            container = client.containers.create(
                self.image,
                command=[tool],
                name=name,
                user="10001:10001",
                network_mode="none",
                read_only=True,
                nano_cpus=500_000_000,
                mem_limit=MEMORY_BYTES,
                memswap_limit=MEMORY_BYTES,
                pids_limit=64,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                tmpfs={"/tmp": "rw,noexec,nosuid,size=16m,mode=1777"},
                volumes={
                    str(input_dir.resolve()): {"bind": "/input", "mode": "ro"},
                    str(output_dir.resolve()): {"bind": "/output", "mode": "rw"},
                },
                labels={"org-consult.managed": "true", "org-consult.execution": name},
                log_config=docker.types.LogConfig(type="json-file", config={"max-size": "64k", "max-file": "1"}),
            )
            audit["container_id"] = container.id
            container.start()
            deadline = time.monotonic() + timeout_seconds
            while True:
                container.reload()
                state = container.attrs["State"]
                if not state.get("Running", False):
                    break
                if cancel.is_set():
                    raise DockerToolError("tool_cancelled")
                if time.monotonic() >= deadline:
                    raise TimeoutError("tool_timeout")
                cancel.wait(0.05)
            audit.update(self._inspect(container))
            # Logs are bounded and collected, but raw content is never put into
            # API responses, events, or audits: fixed safe codes describe errors.
            audit["stdout_tail_bytes"] = len(container.logs(stdout=True, stderr=False, tail=20)[-4096:])
            audit["stderr_tail_bytes"] = len(container.logs(stdout=False, stderr=True, tail=20)[-4096:])
            if state.get("OOMKilled"):
                raise DockerToolError("memory_exceeded")
            if state.get("ExitCode") != 0:
                raise DockerToolError("tool_failed")
            filename = "probe.json" if tool == "probe" else "metrics.json"
            if tool in {"analysis", "charts", "probe"}:
                path = output_dir / filename
                if path.stat().st_size > 8 * 1024 * 1024:
                    raise DockerToolError("artifact_invalid")
                output = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(output, dict):
                    raise DockerToolError("artifact_invalid")
                if tool == "charts":
                    for filename in CHART_FILES:
                        with (output_dir / "charts" / filename).open("rb") as handle:
                            if handle.read(8) != b"\x89PNG\r\n\x1a\n":
                                raise DockerToolError("artifact_invalid")
        except (DockerToolError, TimeoutError) as failure:
            error = failure
        except (OSError, ValueError, KeyError, DockerException) as failure:
            error = DockerToolError("tool_failed" if container is not None else "docker_unavailable")
        except Exception:
            error = DockerToolError("tool_failed")
        finally:
            cleanup_failed = False
            if container is None and create_attempted and client is not None:
                try:
                    container = client.containers.get(name)
                    audit["container_id"] = container.id
                except NotFound:
                    audit["cleanup"]["removed"] = True
                except Exception:
                    cleanup_failed = True
            if container is not None:
                try:
                    container.reload()
                    audit.update(self._inspect(container))
                    if container.attrs["State"].get("Running", False):
                        audit["cleanup"]["kill_attempted"] = True
                        container.kill()
                        container.reload()
                        audit.update(self._inspect(container))
                    container.remove(force=True)
                    audit["cleanup"]["removed"] = True
                except NotFound:
                    audit["cleanup"]["removed"] = True
                except Exception:
                    # A failed inspection/kill must not prevent a removal attempt.
                    try:
                        container.remove(force=True)
                        audit["cleanup"]["removed"] = True
                    except NotFound:
                        audit["cleanup"]["removed"] = True
                    except Exception:
                        cleanup_failed = True
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
            if cleanup_failed:
                error = DockerToolError("cleanup_failed")
            audit["error_code"] = (
                error.code if isinstance(error, DockerToolError) else "tool_timeout" if isinstance(error, TimeoutError) else None
            )
            try:
                output_dir.mkdir(parents=True, exist_ok=True)
                (output_dir / "audit.json").write_text(json.dumps(audit, allow_nan=False), encoding="utf-8")
            except OSError:
                if not cleanup_failed:
                    error = DockerToolError("artifact_invalid")
        if error is not None:
            raise error
        return {"data": output, "audit": audit}

    @staticmethod
    def _inspect(container) -> dict:
        attrs = container.attrs
        config, host, state = attrs["Config"], attrs["HostConfig"], attrs["State"]
        return {
            "image_id": attrs.get("Image"),
            "restrictions": {
                "user": config.get("User"),
                "network": host.get("NetworkMode"),
                "read_only": host.get("ReadonlyRootfs"),
                "nano_cpus": host.get("NanoCpus"),
                "memory_bytes": host.get("Memory"),
                "memory_swap_bytes": host.get("MemorySwap"),
                "pids_limit": host.get("PidsLimit"),
                "cap_drop": host.get("CapDrop"),
                "security_opt": host.get("SecurityOpt"),
                "tmpfs": host.get("Tmpfs"),
                "mounts": [{"destination": mount["Destination"], "read_write": mount["RW"]} for mount in attrs.get("Mounts", [])],
                "environment_keys": sorted(value.split("=", 1)[0] for value in config.get("Env", [])),
            },
            "exit_code": state.get("ExitCode"),
            "oom_killed": state.get("OOMKilled", False),
            "started_at": state.get("StartedAt"),
            "finished_at": state.get("FinishedAt"),
        }
