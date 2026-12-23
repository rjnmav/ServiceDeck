"""GUI tests for multi-unit type support (timers, sockets, targets, all)."""

from __future__ import annotations

from servicedeck.api_client.models.service import Service, ServiceResources
from servicedeck.gui.models.service_model import ServiceTableModel
from servicedeck.gui.views.service_detail_panel import ServiceDetailPanel
from servicedeck.gui.views.service_toolbar import ServiceToolbar


def test_gui_unit_type_panel_and_table_role(qapp) -> None:
    model = ServiceTableModel()
    model.set_services(
        [Service("backup.timer", "Backup", "loaded", "active", "waiting", "enabled", "user")]
    )
    idx = model.index(0, ServiceTableModel.COL_SERVICE)
    assert model.data(idx, ServiceTableModel.ROLE_UNIT_TYPE) == "timer"

    toolbar = ServiceToolbar()
    emitted: list[str] = []
    toolbar.unit_type_changed.connect(emitted.append)
    toolbar._unit_type_buttons["timer"].click()
    assert emitted == ["timer"]
    toolbar.set_context("Local System", "system", "timer")
    assert toolbar._context_subtitle.text() == "System Timers"

    panel = ServiceDetailPanel()
    timer = Service("backup.timer", "Backup", "loaded", "active", "waiting", "enabled", "user")
    panel._apply_service_properties(timer)
    assert not panel._res_container.isVisibleTo(panel)
    assert panel._timer_card.isVisibleTo(panel)
    assert not panel._socket_card.isVisibleTo(panel)
    panel._apply_unit_specific_details(
        ServiceResources(
            service="backup.timer",
            active_state="active",
            triggers=("backup.service",),
            persistent=True,
        )
    )
    assert "backup.service" in panel._timer_triggers_val.text()

    socket = Service("docker.socket", "Docker", "loaded", "active", "listening", "enabled", "user")
    panel._apply_service_properties(socket)
    assert not panel._res_container.isVisibleTo(panel)
    assert not panel._timer_card.isVisibleTo(panel)
    assert panel._socket_card.isVisibleTo(panel)
    panel._apply_unit_specific_details(
        ServiceResources(
            service="docker.socket",
            active_state="active",
            listen=("Stream: /run/docker.sock",),
            n_accepted=10,
            n_connections=2,
            triggers=("docker.service",),
        )
    )
    assert "/run/docker.sock" in panel._socket_listen_val.text()
    assert "docker.service" in panel._socket_triggers_val.text()

    svc = Service(
        "docker.service", "Docker Engine", "loaded", "active", "running", "enabled", "user"
    )
    panel._apply_service_properties(svc)
    assert panel._res_container.isVisibleTo(panel)
    panel._apply_unit_specific_details(
        ServiceResources(
            service="docker.service",
            active_state="active",
            triggered_by=("docker.socket",),
        )
    )
    assert panel._triggered_by_val.isVisibleTo(panel)
    assert "docker.socket" in panel._triggered_by_val.text()

    panel.stop_timers()
