"""Run AUREN's local observation console and authenticated MCP endpoint."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import signal
import socket
import stat
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .guarded_network import guarded_loopback_http_get
from .identity_compat import canonical_auren_home, canonical_runtime_home
from .remote_mcp import AurenMCPASGI, AurenMCPService, StaticBearerTokenVerifier

_LOCAL_SCOPES = (
    "auren:tasks:read",
    "auren:tasks:write",
    "auren:tasks:cancel",
    "auren:tasks:resume",
    "auren:evidence:read",
    "auren:approvals:read",
    "auren:approvals:decide",
    "auren:admin",
)


def ensure_local_observability_store() -> Path:
    """Create an empty, private trace journal so first-run dashboard readiness is truthful."""
    root = canonical_runtime_home()
    directory = root / "observability"
    directory.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink():
        raise RuntimeError("local observability directory must not be a symlink")
    if os.name != "nt":
        directory.chmod(0o700)
    path = directory / "traces.jsonl"
    if path.is_symlink():
        raise RuntimeError("local observability trace journal must not be a symlink")
    if path.exists():
        if not path.is_file() or path.is_symlink():
            raise RuntimeError("local observability trace journal must be a regular non-symlink file")
        if os.name != "nt":
            path.chmod(0o600)
        return path
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("local observability trace journal must be a regular file")
    else:
        os.close(descriptor)
    return path


def local_token_path() -> Path:
    """Return the per-user token path shared by the local host and stdio proxy."""
    return canonical_auren_home() / "mcp" / "local-operator.token"


def _read_token_file(path: Path) -> str:
    if path.is_symlink():
        raise RuntimeError("local MCP token path must be a regular, non-symlink file")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        if exc.errno in {getattr(os, "ELOOP", 40), getattr(os, "EMLINK", 31)}:
            raise RuntimeError("local MCP token path must be a regular, non-symlink file") from exc
        raise
    with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise RuntimeError("local MCP token path must be a regular, non-symlink file")
        if os.name != "nt" and stat.S_IMODE(metadata.st_mode) & 0o077:
            raise PermissionError("local MCP token file is readable by group or others; set permissions to 600")
        token = stream.read(4097).strip()
    if len(token) < 32 or len(token) > 4096 or "\n" in token or "\r" in token:
        raise RuntimeError("local MCP token file is malformed; remove it and restart the local host to rotate it")
    return token

def load_or_create_local_token(path: Path | None = None) -> tuple[str, Path]:
    """Load a stable local credential or create it with owner-only permissions."""
    target = (path or local_token_path()).expanduser()
    parent = target.parent
    if parent.is_symlink():
        raise RuntimeError("local MCP token directory must not be a symlink")
    parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        parent.chmod(0o700)
    else:
        from .windows_acl import enforce_private_acl
        enforce_private_acl(parent, directory=True)
    if target.is_symlink():
        raise RuntimeError("local MCP token path must be a regular, non-symlink file")
    if target.exists():
        if os.name == "nt":
            from .windows_acl import enforce_private_acl
            enforce_private_acl(target, directory=False)
        token = _read_token_file(target)
        return token, target
    token = secrets.token_urlsafe(48)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(target, flags, 0o600)
    except FileExistsError:
        return _read_token_file(target), target
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(token + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    if os.name == "nt":
        from .windows_acl import enforce_private_acl
        enforce_private_acl(target, directory=False)
    return token, target


def create_local_mcp_service(
    runtime: Any, project_root: Path | str, port: int, *, token_path: Path | None = None,
    composition: Any | None = None,
) -> tuple[AurenMCPService, Path]:
    """Create a loopback-only MCP service with a per-user local bearer token."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("project root must be an existing directory")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("local MCP port must be a bound TCP port")
    token, credential_path = load_or_create_local_token(token_path)
    if composition is not None and getattr(composition, "runtime", None) is not runtime:
        raise ValueError("local MCP runtime must be the runtime owned by its composition root")
    verifier = StaticBearerTokenVerifier([{
        "token": token,
        "subject": "local-operator",
        "issuer": "auren-local",
        "roles": ["local-operator", "engineering_manager"] if composition is not None else ["local-operator"],
        "projects": [str(root)],
        "scopes": list(_LOCAL_SCOPES),
    }])
    state_root = canonical_auren_home() / "mcp"
    state_root.mkdir(parents=True, exist_ok=True)
    service = AurenMCPService(
        runtime,
        project_root=root,
        token_verifier=verifier,
        resource_url=f"http://127.0.0.1:{port}/mcp",
        allowed_hosts=(f"127.0.0.1:{port}",),
        allowed_origins=(),
        require_https=False,
        control_store_path=state_root / "local-operator-control.sqlite3",
        approval_store=getattr(composition, "approval_store", None),
        trigger=getattr(composition, "trigger", None),
        task_admission=getattr(composition, "admit_task", None),
    )
    return service, credential_path


def resolve_runtime_factory(project_root: Path | str, requested: str | None = None) -> str:
    """Resolve an explicit factory or the conventional project-local factory."""
    root = Path(project_root).expanduser().resolve()
    configured = (requested or os.environ.get("AUREN_MCP_RUNTIME_FACTORY", "")).strip()
    if configured:
        return configured
    if (root / "auren_runtime_factory.py").is_file():
        return "auren_runtime_factory:create_runtime"
    raise RuntimeError(
        "No AUREN runtime factory was found. Add auren_runtime_factory.py with "
        "create_runtime(*, project_root), or pass --runtime-factory module:function. "
        "The factory must return a configured runtime with a reviewed, non-empty agent graph."
    )


def _bound_loopback_socket(port: int) -> socket.socket:
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port must be between 0 and 65535; use 0 for automatic selection")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        sock.setblocking(False)
        return sock
    except BaseException:
        sock.close()
        raise


def serve_local(
    project_root: Path | str = ".",
    *,
    runtime_factory: str | None = None,
    dashboard_port: int = 0,
    mcp_port: int = 8765,
    auto_connect_clients: bool = False,
    open_browser: bool = False,
    open_chatgpt: bool = False,
) -> int:
    """Start the read-only console and full operator MCP service on free loopback ports."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit("AUREN project root must be an existing directory")
    from .onboarding import (
        OnboardingError, load_project_profile,
        record_local_mcp_endpoint, clear_local_mcp_endpoint,
    )
    try:
        _profile_path, profile = load_project_profile(root)
    except OnboardingError as exc:
        raise SystemExit(f"AUREN project profile is required; run 'auren init' first. {exc}") from exc
    runtime_mode = profile.get("runtime_mode", "single_user_local")
    if runtime_mode == "single_user_local" and runtime_factory:
        raise SystemExit(
            "A runtime factory is not part of single-user local setup. "
            "Switch explicitly to managed mode before using a trusted factory."
        )
    if runtime_mode not in {"single_user_local", "managed"}:
        raise SystemExit("AUREN runtime profile is invalid; refusing to start.")
    if runtime_mode == "managed":
        if profile.get("managed_runtime", {}).get("enabled") is not True:
            raise SystemExit("AUREN managed runtime profile is invalid; refusing to start.")
        configured_factory = profile.get("managed_runtime", {}).get("runtime_factory")
        if runtime_factory and configured_factory and runtime_factory != configured_factory:
            raise SystemExit("CLI runtime factory does not match the project profile's managed factory.")
        requested_factory = runtime_factory or configured_factory
        try:
            factory_path = resolve_runtime_factory(root, requested_factory)
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from exc
    try:
        import uvicorn
    except ImportError as exc:
        raise SystemExit("Install the local HTTP runtime with: python -m pip install 'uvicorn[standard]'") from exc

    from .dashboard_server import create_server

    # Keep the installed AUREN payload ahead of the workspace on sys.path.
    # A project may itself contain a package named portable; it must not
    # shadow AUREN's runtime modules when the project factory is imported.
    auren_root = str(Path(__file__).resolve().parents[1])
    for entry in (auren_root, str(root)):
        if entry in sys.path:
            sys.path.remove(entry)
    sys.path.insert(0, auren_root)
    if str(root) != auren_root:
        sys.path.insert(1, str(root))

    composition = None
    if runtime_mode == "single_user_local":
        from .local_composition import create_local_composition
        project_key = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:24]
        composition = create_local_composition(
            root,
            state_root=canonical_auren_home() / "local-runtime" / project_key,
        )
        runtime = composition.runtime
    else:
        from .remote_mcp_server import _load_runtime
        runtime = _load_runtime(factory_path, root)
    ensure_local_observability_store()
    dashboard = None
    mcp_socket = None
    service = None
    dashboard_thread = None
    mcp_thread = None
    stop = threading.Event()
    shutdown_requested = threading.Event()
    failures: list[tuple[str, BaseException]] = []
    previous_handlers = {}
    endpoint_registered = False

    def request_shutdown(_signum, _frame) -> None:
        shutdown_requested.set()
        stop.set()

    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, request_shutdown)

    try:
        shared_controller = (
            getattr(composition, "controller", None)
            if composition is not None
            else getattr(runtime, "execution_controller", None)
        )
        mcp_socket = _bound_loopback_socket(mcp_port)
        actual_mcp_port = int(mcp_socket.getsockname()[1])
        service, credential_path = create_local_mcp_service(
            runtime, root, actual_mcp_port, composition=composition,
        )
        dashboard = create_server(
            root, "127.0.0.1", dashboard_port, controller=shared_controller,
            operator_mcp_url=f"http://127.0.0.1:{actual_mcp_port}/mcp",
            operator_token_file=credential_path,
        )
        app = AurenMCPASGI(service)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=actual_mcp_port,
            log_level="warning",
            access_log=False,
            proxy_headers=False,
            server_header=False,
            date_header=False,
            lifespan="on",
            timeout_graceful_shutdown=10,
        )
        mcp_server = uvicorn.Server(config)

        def run_dashboard() -> None:
            try:
                dashboard.serve_forever(poll_interval=0.2)
            except BaseException as exc:
                failures.append(("dashboard", exc))
            finally:
                if not shutdown_requested.is_set() and not failures:
                    failures.append(("dashboard", RuntimeError("dashboard server stopped without a shutdown request")))
                stop.set()

        def run_mcp() -> None:
            try:
                mcp_server.run(sockets=[mcp_socket])
            except BaseException as exc:
                failures.append(("MCP", exc))
            finally:
                if not shutdown_requested.is_set() and not failures:
                    failures.append(("MCP", RuntimeError("MCP server stopped without a shutdown request")))
                stop.set()

        dashboard_thread = threading.Thread(
            target=run_dashboard, name="auren-local-dashboard", daemon=True,
        )
        mcp_thread = threading.Thread(
            target=run_mcp, name="auren-local-mcp", daemon=True,
        )
        dashboard_thread.start()
        mcp_thread.start()

        dashboard_url = f"http://127.0.0.1:{dashboard.server_address[1]}/control-center"
        dashboard_health_url = f"http://127.0.0.1:{dashboard.server_address[1]}/api/health"
        mcp_url = f"http://127.0.0.1:{actual_mcp_port}/mcp"
        mcp_health_url = f"http://127.0.0.1:{actual_mcp_port}/readyz"

        def endpoint_ready(url: str) -> bool:
            try:
                status, body = guarded_loopback_http_get(
                    url, timeout=0.5, max_bytes=64 * 1024,
                )
                if status != 200:
                    return False
                if url == dashboard_health_url:
                    health = json.loads(body.decode("utf-8"))
                    return isinstance(health, dict) and health.get("readiness") == "ready"
                return True
            except Exception:
                return False

        startup_deadline = time.monotonic() + 15.0
        while time.monotonic() < startup_deadline:
            if stop.is_set() or not dashboard_thread.is_alive() or not mcp_thread.is_alive():
                break
            if (
                mcp_server.started
                and endpoint_ready(dashboard_health_url)
                and endpoint_ready(mcp_health_url)
            ):
                break
            time.sleep(0.05)
        if not (
            mcp_server.started
            and endpoint_ready(dashboard_health_url)
            and endpoint_ready(mcp_health_url)
        ):
            detail = f": {failures[0][1]}" if failures else ""
            raise RuntimeError("local dashboard and MCP endpoints did not both become ready within 15 seconds" + detail)
        endpoint_registered = True
        record_local_mcp_endpoint(mcp_url, root)
        print(f"Observation console: {dashboard_url}", flush=True)
        print(f"Console health: {dashboard_health_url}", flush=True)
        print(f"MCP endpoint: {mcp_url}", flush=True)
        print(f"MCP credential file: {credential_path}", flush=True)
        print("MCP clients without HTTP bearer-header support: use the AUREN stdio proxy.", flush=True)
        if auto_connect_clients:
            try:
                from .onboarding import configure_clients
                report = configure_clients(mcp_url=mcp_url, token_file=credential_path,
                                           apply=True, best_effort=True)
                print("Local client configuration: " + json.dumps(report, sort_keys=True), flush=True)
            except Exception as exc:
                print(f"Local client configuration blocked: {type(exc).__name__}: {exc}",
                      file=sys.stderr, flush=True)
        if open_browser:
            try:
                import webbrowser
                opened = webbrowser.open(dashboard_url, new=2)
                print("Desktop console browser: " + ("opened" if opened else "not_opened"), flush=True)
            except Exception as exc:
                print(f"Desktop console browser could not be opened: {type(exc).__name__}",
                      file=sys.stderr, flush=True)
        if open_chatgpt:
            try:
                import webbrowser
                opened = webbrowser.open("https://chatgpt.com", new=2)
                print(
                    "ChatGPT Web: " + ("opened" if opened else "not_opened")
                    + " (connect a deployed HTTPS AUREN MCP endpoint for web execution).",
                    flush=True,
                )
            except Exception as exc:
                print(f"ChatGPT Web could not be opened: {type(exc).__name__}",
                      file=sys.stderr, flush=True)
        print("AUREN local services are ready.", flush=True)
        print("Keep this process running. Press Ctrl+C to stop both services.", flush=True)

        while not stop.wait(0.25):
            if not dashboard_thread.is_alive() or not mcp_thread.is_alive():
                stop.set()
                break
        if failures and not shutdown_requested.is_set():
            raise RuntimeError(f"{failures[0][0]} service stopped unexpectedly: {failures[0][1]}")
        return 0
    except KeyboardInterrupt:
        shutdown_requested.set()
        return 0
    finally:
        if endpoint_registered:
            try:
                clear_local_mcp_endpoint(os.getpid())
            except Exception:
                pass
        stop.set()
        if "mcp_server" in locals():
            mcp_server.should_exit = True
        if dashboard is not None and dashboard_thread is not None and dashboard_thread.is_alive():
            try:
                dashboard.shutdown()
            except Exception:
                pass
        if dashboard_thread is not None:
            dashboard_thread.join(timeout=5)
        if mcp_thread is not None:
            # Uvicorn owns the MCP ASGI lifespan and closes the service there.
            # Wait for that close before a direct fallback close; concurrent
            # close calls could race the durable trigger worker.
            mcp_thread.join(timeout=35)
        if dashboard is not None:
            dashboard.server_close()
        if mcp_socket is not None:
            try:
                mcp_socket.close()
            except OSError:
                pass
        if service is not None and (mcp_thread is None or not mcp_thread.is_alive()):
            service.close()
        elif mcp_thread is not None and mcp_thread.is_alive():
            print(
                "AUREN MCP shutdown exceeded 35 seconds; the daemon host thread will be terminated with the process.",
                file=sys.stderr, flush=True,
            )
        if composition is not None and (mcp_thread is None or not mcp_thread.is_alive()):
            composition.close()
        for signum, previous in previous_handlers.items():
            signal.signal(signum, previous)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the AUREN observation console and local MCP service.",
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--project-root", default=None, help="Use an existing local project directory.")
    target.add_argument("--repository", help="Clone a GitHub HTTPS repository into AUREN-managed workspace storage.")
    parser.add_argument("--branch", default=None, help="Git branch to clone; valid only with --repository.")
    parser.add_argument("--runtime-factory", default=None)
    parser.add_argument("--dashboard-port", type=int, default=0, help="TCP port; 0 selects a free port")
    parser.add_argument("--mcp-port", type=int, default=8765, help="TCP port; 0 selects a free port")
    parser.add_argument("--auto-connect", action="store_true", help="Back up and configure supported local MCP clients after startup.")
    parser.add_argument("--open-browser", action="store_true", help="Open the local desktop console in the default browser.")
    parser.add_argument("--open-chatgpt", action="store_true", help="Open ChatGPT Web after AUREN services are ready.")
    args = parser.parse_args(argv)
    if args.branch and not args.repository:
        parser.error("--branch requires --repository")
    project_root = args.project_root or "."
    if args.repository:
        try:
            from .github_workspace import provision_github_workspace
            project_root = str(provision_github_workspace(args.repository, args.branch))
        except (OSError, ValueError, RuntimeError) as exc:
            parser.error(f"GitHub workspace provisioning failed: {exc}")
    return serve_local(
        project_root, runtime_factory=args.runtime_factory,
        dashboard_port=args.dashboard_port, mcp_port=args.mcp_port,
        auto_connect_clients=args.auto_connect, open_browser=args.open_browser,
        open_chatgpt=args.open_chatgpt,
    )


if __name__ == "__main__":
    raise SystemExit(main())
