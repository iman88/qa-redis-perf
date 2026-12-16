import os
import subprocess
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
REDIS_CONTAINER = os.getenv("REDIS_CONTAINER", "redis-perf")
MEMTIER_IMAGE = "redislabs/memtier_benchmark:2.6.1@sha256:41849040f6ea0b335c31ae532b1488ce47ea6e8c48a086d661f3d6953d3b599d"


@dataclass
class BenchmarkConfig:
    test_id: str
    commands: list[str]
    requests: int = 100_000
    clients: int = 50
    pipeline: int = 1
    data_size: int = 3
    keyspace: int | None = None
    threads: int = 1
    description: str = ""
    extra_args: list[str] = field(default_factory=list)


# Accumulates (step, command, output) for every tool invocation within a TC.
# _save() in test_cases.py pops this and writes it to a sidecar _exec.json file.
_run_log: list[dict] = []


def _shown(cmd: list[str]) -> str:
    """The command as logged and shown in the report: the Redis password replaced by ***."""
    return " ".join("***" if REDIS_PASSWORD and part == REDIS_PASSWORD else part for part in cmd)


def pop_run_log() -> list[dict]:
    """Return accumulated execution log and clear it."""
    entries = list(_run_log)
    _run_log.clear()
    return entries


def run_in_container(cfg: BenchmarkConfig) -> str:
    """Run redis-benchmark inside the Redis Docker container."""
    args = [
        "redis-benchmark",
        "-h",
        REDIS_HOST,
        "-p",
        str(REDIS_PORT),
        "-t",
        ",".join(cfg.commands),
        "-n",
        str(cfg.requests),
        "-c",
        str(cfg.clients),
        "-P",
        str(cfg.pipeline),
        "-d",
        str(cfg.data_size),
        "--threads",
        str(cfg.threads),
    ]
    if REDIS_PASSWORD:
        args += ["-a", REDIS_PASSWORD, "--no-auth-warning"]
    if cfg.keyspace:
        args += ["-r", str(cfg.keyspace)]
    args += cfg.extra_args

    cmd = ["docker", "exec", REDIS_CONTAINER, *args]
    cmd_str = _shown(cmd)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        raise RuntimeError(f"[{cfg.test_id}] redis-benchmark failed:\n{result.stderr}")
    _run_log.append({"step": cfg.test_id, "command": cmd_str, "output": result.stdout})
    return result.stdout


def run_memtier(test_id: str, extra_args: list[str]) -> str:
    """Run memtier_benchmark as a temporary Docker container."""
    # Join the same Docker network as Redis so we can reach it by container name.
    # host-gateway does not work reliably on Windows Docker Desktop.
    docker_network = os.getenv("DOCKER_NETWORK", "docker_redis-net")
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network",
        docker_network,
        MEMTIER_IMAGE,
        "-s",
        REDIS_CONTAINER,
        "-p",
        str(REDIS_PORT),
    ]
    if REDIS_PASSWORD:
        cmd += ["-a", REDIS_PASSWORD]
    cmd += extra_args
    cmd_str = _shown(cmd)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    output = result.stdout + ("\n" + result.stderr if result.stderr.strip() else "")
    _run_log.append({"step": test_id, "command": cmd_str, "output": output})
    return output


def redis_cli(*args: str) -> str:
    """Run redis-cli inside the Redis container, against the same host and port as redis-benchmark."""
    cmd = ["docker", "exec", REDIS_CONTAINER, "redis-cli", "-h", REDIS_HOST, "-p", str(REDIS_PORT)]
    if REDIS_PASSWORD:
        cmd += ["-a", REDIS_PASSWORD, "--no-auth-warning"]
    cmd += list(args)
    cmd_str = _shown(cmd)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    _run_log.append({"step": "redis-cli " + " ".join(args[:2]), "command": cmd_str, "output": result.stdout})
    return result.stdout
