"""One Bay instance and the services bound to it."""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.audit import AuditLog
from ..domain.browser import BrowserService
from ..domain.cargos import CargoService
from ..domain.executions import ExecutionService
from ..domain.files import FileService
from ..domain.history import HistoryService
from ..domain.jobs import JobManager
from ..domain.ops import OpsService
from ..domain.profiles import ProfileService
from ..domain.registry import RegistryStore
from ..domain.sandboxes import SandboxService
from .config import InstanceSettings, Settings
from .gateway import BayGateway

RUNTIME_FIELDS = (
    "gateway",
    "sandboxes",
    "files",
    "executions",
    "browser",
    "history",
    "cargos",
    "profiles",
    "ops",
)


@dataclass(slots=True)
class InstanceRuntime:
    """Everything that talks to a single Bay endpoint."""

    instance: InstanceSettings
    gateway: BayGateway
    sandboxes: SandboxService
    files: FileService
    executions: ExecutionService
    browser: BrowserService
    history: HistoryService
    cargos: CargoService
    profiles: ProfileService
    ops: OpsService


def build_runtime(
    settings: Settings,
    instance: InstanceSettings,
    *,
    registry: RegistryStore,
    jobs: JobManager,
    audit: AuditLog,
) -> InstanceRuntime:
    """Wire the service graph for one Bay instance."""
    gateway = BayGateway(
        instance,
        request_timeout=settings.request_timeout,
        connect_timeout=settings.connect_timeout,
    )
    sandboxes = SandboxService(
        gateway,
        registry,
        page_size=settings.page_size,
        audit=audit,
    )
    files = FileService(
        gateway,
        max_text_kb=settings.max_text_kb,
        max_upload_mb=settings.max_upload_mb,
        audit=audit,
    )
    executions = ExecutionService(gateway, jobs, instance_id=instance.id)
    browser = BrowserService(gateway, jobs, instance_id=instance.id)
    history = HistoryService(gateway)
    cargos = CargoService(gateway, page_size=settings.page_size, audit=audit)
    profiles = ProfileService(gateway)
    ops = OpsService(gateway, sandboxes, jobs, settings, instance=instance, audit=audit)
    return InstanceRuntime(
        instance=instance,
        gateway=gateway,
        sandboxes=sandboxes,
        files=files,
        executions=executions,
        browser=browser,
        history=history,
        cargos=cargos,
        profiles=profiles,
        ops=ops,
    )
