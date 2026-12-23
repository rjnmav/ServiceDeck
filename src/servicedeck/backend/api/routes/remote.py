"""API endpoints for executing systemd operations on remote Linux hosts via SSH."""

from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from servicedeck.backend.api.dependencies import RemoteManagerDep
from servicedeck.backend.api.sse import log_lines_response, service_events_response
from servicedeck.backend.models.service import resolve_unit_types
from servicedeck.backend.schemas.service import (
    CreateServiceRequest,
    CreateServiceResponse,
    DaemonReloadResponse,
    OverrideResponse,
    ResourceUsageResponse,
    RevertOverridesResponse,
    ServiceLogsResponse,
    ServiceOperationResponse,
    ServiceResponse,
    UnitFileResponse,
    WriteOverrideRequest,
)

router = APIRouter(prefix="/remote/{device_id}", tags=["Remote Services"])


@router.get(
    "/services",
    response_model=list[ServiceResponse],
    summary="List Remote Services",
    description="Retrieve all discovered systemd services from the specified remote device.",
)
async def list_remote_services(
    device_id: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
    unit_type: Annotated[
        str | None,
        Query(
            description="Unit type filter: 'service', 'timer', 'socket', 'target', or 'all'.",
        ),
    ] = None,
) -> list[ServiceResponse]:
    unit_types = resolve_unit_types(unit_type)
    if unit_type is None:
        services = await remote_manager.list_services(device_id=device_id, scope=scope)
    else:
        services = await remote_manager.list_services(
            device_id=device_id, scope=scope, unit_types=unit_types
        )
    return [ServiceResponse.from_domain(svc) for svc in services]


@router.get(
    "/services/{service_name}",
    response_model=ServiceResponse,
    summary="Get Remote Service Details",
    description="Retrieve detailed status for a single systemd service on the remote device.",
)
async def get_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceResponse:
    service = await remote_manager.get_service(
        device_id=device_id,
        name=service_name,
        scope=scope,
    )
    return ServiceResponse.from_domain(service)


@router.post(
    "/services/{service_name}/start",
    response_model=ServiceOperationResponse,
    summary="Start Remote Service",
    description="Start a systemd service unit on the remote host.",
)
async def start_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.start_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="start",
        scope=scope or "default",
        message=f"Service '{service_name}' started successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/stop",
    response_model=ServiceOperationResponse,
    summary="Stop Remote Service",
    description="Stop a systemd service unit on the remote host.",
)
async def stop_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.stop_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="stop",
        scope=scope or "default",
        message=f"Service '{service_name}' stopped successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/restart",
    response_model=ServiceOperationResponse,
    summary="Restart Remote Service",
    description="Restart a systemd service unit on the remote host.",
)
async def restart_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.restart_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="restart",
        scope=scope or "default",
        message=f"Service '{service_name}' restarted successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/reload",
    response_model=ServiceOperationResponse,
    summary="Reload Remote Service",
    description="Reload configuration for a running service on the remote host.",
)
async def reload_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.reload_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="reload",
        scope=scope or "default",
        message=f"Service '{service_name}' reloaded successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/enable",
    response_model=ServiceOperationResponse,
    summary="Enable Remote Service",
    description="Enable a systemd service to start at boot on the remote host.",
)
async def enable_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.enable_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="enable",
        scope=scope or "default",
        message=f"Service '{service_name}' enabled successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/disable",
    response_model=ServiceOperationResponse,
    summary="Disable Remote Service",
    description="Disable a systemd service from starting at boot on the remote host.",
)
async def disable_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.disable_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="disable",
        scope=scope or "default",
        message=f"Service '{service_name}' disabled successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/mask",
    response_model=ServiceOperationResponse,
    summary="Mask Remote Service",
    description="Mask a service unit on the remote host.",
)
async def mask_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.mask_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="mask",
        scope=scope or "default",
        message=f"Service '{service_name}' masked successfully on '{device_id}'.",
    )


@router.post(
    "/services/{service_name}/unmask",
    response_model=ServiceOperationResponse,
    summary="Unmask Remote Service",
    description="Unmask a service unit on the remote host.",
)
async def unmask_remote_service(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceOperationResponse:
    await remote_manager.unmask_service(device_id=device_id, name=service_name, scope=scope)
    return ServiceOperationResponse(
        success=True,
        service=service_name,
        operation="unmask",
        scope=scope or "default",
        message=f"Service '{service_name}' unmasked successfully on '{device_id}'.",
    )


@router.post(
    "/daemon/reload",
    response_model=DaemonReloadResponse,
    summary="Reload Remote Daemon",
    description="Issue daemon-reload to systemd on the remote host.",
)
async def reload_remote_daemon(
    device_id: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> DaemonReloadResponse:
    await remote_manager.reload_daemon(device_id=device_id, scope=scope)
    return DaemonReloadResponse(
        success=True,
        scope=scope or "default",
        message=f"Systemd daemon configuration reloaded on '{device_id}'.",
    )


@router.get(
    "/services/{service_name}/unit-file",
    response_model=UnitFileResponse,
    summary="Get Remote Unit File",
    description="Retrieve the on-disk unit file content from the remote host.",
)
async def get_remote_unit_file(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> UnitFileResponse:
    info = await remote_manager.get_unit_info(
        device_id=device_id,
        name=service_name,
        scope=scope,
    )
    return UnitFileResponse.from_domain(info)


@router.put(
    "/services/{service_name}/override",
    response_model=OverrideResponse,
    summary="Write Remote Drop-in Override",
    description="Write <unit>.d/override.conf on the remote host (like 'systemctl edit'), "
    "reload systemd, and roll back if the unit no longer loads.",
)
async def write_remote_override(
    device_id: str,
    service_name: str,
    request: WriteOverrideRequest,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> OverrideResponse:
    result = await remote_manager.write_override(
        device_id=device_id,
        name=service_name,
        content=request.content,
        scope=scope,
        drop_in=request.drop_in,
    )
    return OverrideResponse.from_domain(result)


@router.delete(
    "/services/{service_name}/override",
    response_model=RevertOverridesResponse,
    summary="Revert Remote Unit to Vendor",
    description="Delete the unit's writable drop-ins on the remote host and reload systemd.",
)
async def revert_remote_overrides(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> RevertOverridesResponse:
    removed = await remote_manager.revert_overrides(
        device_id=device_id, name=service_name, scope=scope
    )
    return RevertOverridesResponse(
        service=service_name, scope=scope or "user", removed_paths=removed
    )


@router.get(
    "/services/{service_name}/resources",
    response_model=ResourceUsageResponse,
    summary="Get Remote Service Resources",
    description="Retrieve live CPU, memory, and task statistics from the remote host.",
)
async def get_remote_resources(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ResourceUsageResponse:
    usage = await remote_manager.get_service_resources(
        device_id=device_id,
        name=service_name,
        scope=scope,
    )
    return ResourceUsageResponse.from_domain(usage)


@router.get(
    "/services/{service_name}/logs",
    response_model=ServiceLogsResponse,
    summary="Get Remote Service Logs",
    description="Retrieve recent journal logs for a service unit from the remote host.",
)
async def get_remote_logs(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    lines: Annotated[int, Query(ge=1, le=5000, description="Log lines to retrieve")] = 200,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> ServiceLogsResponse:
    logs = await remote_manager.get_service_logs(
        device_id=device_id,
        name=service_name,
        lines=lines,
        scope=scope,
    )
    return ServiceLogsResponse(
        service=service_name,
        logs=logs,
        scope=scope or "default",
        lines=lines,
    )


@router.get(
    "/services/{service_name}/logs/follow",
    summary="Follow Remote Service Logs",
    description=(
        "Server-Sent Events stream like `journalctl -f` on the remote host (same events as "
        "the local `/services/{name}/logs/follow`). System-scope logs are read as root while "
        "the device has administrator access."
    ),
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def follow_remote_logs(
    device_id: str,
    service_name: str,
    remote_manager: RemoteManagerDep,
    lines: Annotated[int, Query(ge=0, le=2000, description="Recent lines to send first")] = 200,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> StreamingResponse:
    return await log_lines_response(
        remote_manager.follow_service_logs(
            device_id=device_id, name=service_name, lines=lines, scope=scope
        ),
        service=service_name,
        scope=scope,
    )


@router.get(
    "/events",
    summary="Stream Remote Service Changes",
    description=(
        "Server-Sent Events stream of live service changes on the remote host (same events "
        "as the local `/events`), forwarded by the agent over the existing SSH channel."
    ),
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream_remote_events(
    device_id: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
    unit_type: Annotated[
        str | None,
        Query(
            description="Unit type to watch: 'service', 'timer', 'socket', 'target', or 'all'.",
        ),
    ] = None,
) -> StreamingResponse:
    unit_types = resolve_unit_types(unit_type)
    if unit_type is None:
        return await service_events_response(
            remote_manager.watch_services(device_id=device_id, scope=scope)
        )
    return await service_events_response(
        remote_manager.watch_services(device_id=device_id, scope=scope, unit_types=unit_types)
    )


@router.post(
    "/services/create",
    response_model=CreateServiceResponse,
    summary="Create Remote Service Unit",
    description="Install a new systemd unit file on the remote host.",
)
async def create_remote_service(
    device_id: str,
    request: CreateServiceRequest,
    remote_manager: RemoteManagerDep,
) -> CreateServiceResponse:
    path = await remote_manager.create_service(
        device_id=device_id,
        name=request.name,
        content=request.content,
        scope=request.scope,
        overwrite=request.overwrite,
    )
    return CreateServiceResponse(
        success=True,
        service=request.name,
        path=path,
        scope=request.scope or "user",
    )


@router.get(
    "/health",
    summary="Remote Host Systemd Health",
    description="Check remote systemd D-Bus interface health.",
)
async def check_remote_health(
    device_id: str,
    remote_manager: RemoteManagerDep,
    scope: Annotated[str | None, Query(description="Scope ('user' or 'system')")] = None,
) -> dict[str, Any]:
    healthy = await remote_manager.is_healthy(device_id=device_id, scope=scope)
    return {
        "device_id": device_id,
        "healthy": healthy,
        "scope": scope or "default",
    }
