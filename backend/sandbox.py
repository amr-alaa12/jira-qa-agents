"""Run the selected pair in fresh offline Linux containers (FR17/18/24)."""

import base64
import json
import re
from pathlib import Path
from uuid import uuid4

import docker
from docker.errors import DockerException
from docker.types import LogConfig
from requests.exceptions import RequestException

from backend.designer import AgentError
from backend.schemas import Failure, RunResult
from backend.settings import ROOT_DIR


class SandboxRunner:
    def __init__(
        self,
        *,
        client=None,
        image="grad-member2:local",
        timeout=120,
        logs: Path = ROOT_DIR / "storage" / "sandbox",
    ):
        if not isinstance(timeout, int) or timeout < 1:
            raise ValueError("Use a positive timeout in seconds")
        self.client, self.image, self.timeout, self.logs = (
            client,
            image,
            timeout,
            Path(logs),
        )

    def run(
        self, story_key: str, code: str, tests: str, pass_runs: int, max_reruns: int
    ) -> list[RunResult]:
        if pass_runs < 1 or max_reruns < 0:
            raise ValueError("Invalid execution limits")
        payload = base64.b64encode(
            json.dumps([code, tests], ensure_ascii=False).encode()
        ).decode()
        if len(payload) > 1024 * 1024:
            raise AgentError("Sandbox input exceeds the 1 MiB encoded limit.")
        # Split below Linux's per-argument limit. No shell, bind mounts or secrets.
        command = [
            str(self.timeout),
            *(payload[i : i + 32768] for i in range(0, len(payload), 32768)),
        ]
        results = []
        completed = retries = 0
        while completed < pass_runs:
            status, log = self._attempt(command)
            number = len(results) + 1
            path = self.logs / f"{uuid4().hex}.log"
            try:
                self.logs.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    f"Story {story_key}, attempt {number}, exit {status}\n{log}",
                    encoding="utf-8",
                )
            except OSError as exc:
                raise AgentError("Sandbox log could not be written") from exc
            # Pytest 2 includes collection errors, 5 means no tests collected.
            environment = status not in (0, 1, 2, 5)
            failures = []
            if status:
                names = re.findall(r"^(?:FAILED|ERROR) (\S+)", log, re.MULTILINE)
                failures = [
                    Failure(
                        test_name=name, message=f"Exit {status}", traceback=log[-4096:]
                    )
                    for name in dict.fromkeys(names[:16] or ["(whole run)"])
                ]
            results.append(
                RunResult(
                    story_key=story_key,
                    run_number=number,
                    passed=status == 0,
                    failures=failures,
                    environment_error=environment,
                    log_path=str(path),
                )
            )
            if not environment:
                completed += 1
            elif retries == max_reruns:
                break
            else:
                retries += 1
        return results

    def _attempt(self, command: list[str]) -> tuple[int, str]:
        container = None
        try:
            if self.client is None:
                self.client = docker.from_env(timeout=10)
            container = self.client.containers.create(
                self.image,
                command=command,
                network_mode="none",
                read_only=True,
                tmpfs={"/tmp": "rw,nosuid,nodev,size=256m,mode=1777"},
                user="10001:10001",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                mem_limit="1g",
                memswap_limit="1g",
                nano_cpus=1_000_000_000,
                pids_limit=128,
                shm_size="128m",
                init=True,
                log_config=LogConfig(
                    type="json-file", config={"max-size": "1m", "max-file": "1"}
                ),
            )
            container.start()
            status = container.wait(timeout=self.timeout)["StatusCode"]
            log = container.logs(tail=2000).decode("utf-8", errors="replace")[-262144:]
            if status == 124:
                log += "\nSandbox timeout"
            return status, log
        except (DockerException, RequestException, OSError) as exc:
            return (
                125,
                f"Sandbox infrastructure failure or timeout ({type(exc).__name__})",
            )
        finally:
            if container is not None:
                try:
                    container.remove(force=True, v=True)
                except (DockerException, RequestException, OSError) as exc:
                    raise AgentError(
                        "Cannot confirm sandbox cleanup. Stop execution."
                    ) from exc
