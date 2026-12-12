"""Registers every plugin Web API route with AstrBot.

Routes are registered as ``/<plugin_name>/<route>``; the dashboard proxies
``/api/v1/plugins/extensions/<plugin_name>/<route>`` onto them, and the view
bridge calls the suffix only (``apiGet("sandboxes")``).
"""

from __future__ import annotations

from typing import Any

from ...core.container import AppContainer
from .routes.audit import AuditRoutes
from .routes.browser import BrowserRoutes
from .routes.cargo import CargoRoutes, ProfileRoutes
from .routes.exec import ExecRoutes
from .routes.files import FileRoutes
from .routes.events import EventRoutes
from .routes.instances import InstanceRoutes
from .routes.janitor import JanitorRoutes
from .routes.overview import OverviewRoutes
from .routes.ops import OpsRoutes
from .routes.registry import RegistryRoutes
from .routes.sandboxes import SandboxRoutes
from .routes.settings import SettingsRoutes


class WebApi(
    OverviewRoutes,
    InstanceRoutes,
    EventRoutes,
    BrowserRoutes,
    AuditRoutes,
    JanitorRoutes,
    SandboxRoutes,
    FileRoutes,
    ExecRoutes,
    CargoRoutes,
    ProfileRoutes,
    OpsRoutes,
    RegistryRoutes,
    SettingsRoutes,
):
    """Single object owning every handler; mixed in from the route modules."""

    def __init__(self, app: AppContainer) -> None:
        self.app = app


Route = tuple[str, str, list[str], str]

ROUTES: tuple[Route, ...] = (
    # overview
    ("/overview", "overview", ["GET"], "Manager overview"),
    ("/diagnostics", "diagnostics", ["GET"], "Connection diagnostics"),
    ("/instances", "list_instances", ["GET"], "Configured Bay instances"),
    ("/instances/select", "select_instance", ["POST"], "Select an instance"),
    ("/probe", "probe", ["GET"], "AstrBot sandbox bindings"),
    ("/events", "events", ["GET"], "Server-sent events"),
    # sandboxes
    ("/sandboxes", "list_sandboxes", ["GET"], "List sandboxes"),
    ("/sandboxes", "create_sandbox", ["POST"], "Create a sandbox"),
    ("/sandboxes/batch", "batch_sandboxes", ["POST"], "Batch sandbox action"),
    ("/sandboxes/<sid>", "get_sandbox", ["GET"], "Sandbox detail"),
    ("/sandboxes/<sid>", "delete_sandbox", ["DELETE"], "Delete a sandbox"),
    ("/sandboxes/<sid>/ttl", "extend_ttl", ["POST"], "Extend sandbox TTL"),
    ("/sandboxes/<sid>/keepalive", "keepalive", ["POST"], "Reset idle timer"),
    ("/sandboxes/<sid>/stop", "stop_sandbox", ["POST"], "Stop sandbox containers"),
    ("/sandboxes/<sid>/delete", "delete_sandbox", ["POST"], "Delete a sandbox"),
    # files
    ("/files", "list_files", ["GET"], "List workspace directory"),
    ("/files/content", "read_file", ["GET"], "Read a workspace file"),
    ("/files/content", "write_file", ["POST"], "Write a workspace file"),
    ("/files/content", "write_file", ["PUT"], "Write a workspace file"),
    ("/files", "delete_file", ["DELETE"], "Delete a workspace file"),
    ("/files/delete", "delete_file_body", ["POST"], "Delete a workspace file"),
    ("/files/create", "create_path", ["POST"], "Create a file or directory"),
    ("/files/rename", "rename_path", ["POST"], "Rename or move an entry"),
    ("/files/upload-intent", "upload_intent", ["POST"], "Reserve an upload target"),
    ("/files/upload/<token>", "upload_file", ["POST"], "Upload a file"),
    (
        "/files/upload-chunk/<token>/<index>/<total>",
        "upload_chunk",
        ["POST"],
        "Append one chunk of a large upload",
    ),
    ("/files/download", "download_file", ["GET"], "Download a workspace file"),
    ("/files/download-data", "download_file_data", ["GET"], "Download a small file as base64"),
    # executions and history
    ("/exec/python", "run_python", ["POST"], "Run Python in a sandbox"),
    ("/exec/shell", "run_shell", ["POST"], "Run a shell command in a sandbox"),
    ("/exec/browser", "run_browser", ["POST"], "Run a browser command"),
    ("/exec/browser-batch", "run_browser_batch", ["POST"], "Run browser commands in sequence"),
    ("/exec/screenshot", "take_screenshot", ["POST"], "Capture a browser screenshot"),
    ("/jobs", "list_jobs", ["GET"], "List recent jobs"),
    ("/jobs/<job_id>", "get_job", ["GET"], "Poll a job"),
    ("/history", "list_history", ["GET"], "List execution history"),
    ("/sandboxes/<sid>/history/<eid>", "get_history_entry", ["GET"], "Execution detail"),
    (
        "/sandboxes/<sid>/history/<eid>/annotate",
        "annotate_history",
        ["POST"],
        "Annotate an execution",
    ),
    # cargo and profiles
    ("/cargos", "list_cargos", ["GET"], "List cargo volumes"),
    ("/cargos", "create_cargo", ["POST"], "Create a cargo volume"),
    ("/cargos/<cid>", "delete_cargo", ["DELETE"], "Delete a cargo volume"),
    ("/cargos/<cid>/delete", "delete_cargo", ["POST"], "Delete a cargo volume"),
    ("/profiles", "list_profiles", ["GET"], "List profiles"),
    # operations
    ("/gc/status", "gc_status", ["GET"], "GC status"),
    ("/gc/run", "gc_run", ["POST"], "Run garbage collection"),
    # ledger
    ("/ledger/<sid>", "get_ledger", ["GET"], "Read sandbox ledger entry"),
    ("/ledger/<sid>", "update_ledger", ["POST"], "Update sandbox ledger entry"),
    # audit and inspection
    ("/audit", "list_audit", ["GET"], "Audit trail"),
    ("/audit/export", "export_audit", ["GET"], "Export audit trail"),
    ("/janitor/status", "janitor_status", ["GET"], "Inspection status"),
    ("/janitor/run", "janitor_run", ["POST"], "Run inspection once"),
    # settings and instance management
    ("/settings", "get_settings", ["GET"], "Effective settings"),
    ("/settings", "update_settings", ["POST"], "Update runtime settings"),
    ("/settings/reset", "reset_settings", ["POST"], "Reset panel overrides"),
    ("/settings/refresh", "refresh_settings", ["POST"], "Refresh AstrBot profile discovery"),
    ("/settings/instances", "upsert_instance", ["POST"], "Add or update an instance"),
    ("/settings/instances/delete", "delete_instance", ["POST"], "Delete a managed instance"),
    ("/settings/instances/default", "set_default_instance", ["POST"], "Set the default instance"),
    ("/settings/instances/test", "test_instance", ["POST"], "Test an instance connection"),
)


def register_routes(context: Any, api: WebApi, plugin_name: str) -> None:
    """Register every route with AstrBot's dashboard bridge."""
    for path, handler_name, methods, desc in ROUTES:
        handler = getattr(api, handler_name)
        context.register_web_api(f"/{plugin_name}{path}", handler, list(methods), desc)
