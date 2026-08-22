"""Phase 7 — smart-home devices and proactive reminders."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents import CompanionAgent
from src.devices.base import DeviceState
from src.devices.fake import FakeDeviceAdapter
from src.devices.service import DeviceService
from src.proactive.reminders import ReminderManager, ReminderStatus
from src.safety.gate import ActionGate
from src.safety.policy import RiskLevel, classify_tool_name


@pytest.mark.asyncio
async def test_device_service_requires_auth_when_disabled():
    service = DeviceService(adapter=None, enabled=False)
    assert "not enabled" in (await service.list_devices()).lower()
    assert "not enabled" in (await service.get_device("light.x")).lower()
    assert (
        "not enabled"
        in (await service.call_service("light", "turn_on", "light.x")).lower()
    )


@pytest.mark.asyncio
async def test_fake_adapter_list_get_and_domain_allowlist():
    adapter = FakeDeviceAdapter(
        states=[
            DeviceState(
                entity_id="light.kitchen",
                state="off",
                domain="light",
                friendly_name="Kitchen",
            ),
            DeviceState(
                entity_id="lock.front",
                state="locked",
                domain="lock",
                friendly_name="Front door",
            ),
        ],
        allowed_domains=frozenset({"light", "switch"}),
    )
    service = DeviceService(adapter=adapter, enabled=True)

    listing = await service.list_devices()
    assert "light.kitchen" in listing
    assert "lock.front" not in listing

    got = await service.get_device("light.kitchen")
    assert "Kitchen" in got
    assert "off" in got

    denied = await service.call_service("lock", "unlock", "lock.front")
    assert "allowlist" in denied.lower() or "not allowed" in denied.lower()

    ok = await service.call_service("light", "turn_on", "light.kitchen")
    assert "turned on" in ok.lower() or "ok" in ok.lower()
    assert adapter.states["light.kitchen"].state == "on"


def test_device_service_call_requires_confirm_policy():
    assert classify_tool_name("jinx_list_devices") == RiskLevel.SAFE
    assert classify_tool_name("jinx_get_device_state") == RiskLevel.SAFE
    assert classify_tool_name("jinx_call_device_service") == RiskLevel.CONFIRM


@pytest.mark.asyncio
async def test_reminder_schedule_fire_and_cancel():
    spoken: list[str] = []

    async def on_fire(reminder):
        spoken.append(reminder.message)

    manager = ReminderManager(
        on_fire=on_fire,
        max_pending=5,
        min_notify_gap_seconds=0,
    )

    reminder = manager.schedule(message="Stretch break", delay_seconds=0.05)
    assert reminder.status == ReminderStatus.SCHEDULED

    for _ in range(50):
        current = manager.get(reminder.id)
        assert current is not None
        if current.status == ReminderStatus.FIRED:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("reminder did not fire")

    assert spoken == ["Stretch break"]

    second = manager.schedule(message="Drink water", delay_seconds=10)
    cancel_msg = await manager.cancel(second.id)
    assert "cancelled" in cancel_msg.lower()
    assert manager.get(second.id).status == ReminderStatus.CANCELLED


@pytest.mark.asyncio
async def test_reminder_anti_spam_cap():
    manager = ReminderManager(max_pending=2, min_notify_gap_seconds=0)

    manager.schedule(message="one", delay_seconds=30)
    manager.schedule(message="two", delay_seconds=30)
    with pytest.raises(ValueError, match="limit"):
        manager.schedule(message="three", delay_seconds=30)


@pytest.mark.asyncio
async def test_companion_device_and_reminder_tools(monkeypatch):
    adapter = FakeDeviceAdapter(
        states=[
            DeviceState(
                entity_id="light.desk",
                state="off",
                domain="light",
                friendly_name="Desk lamp",
            )
        ],
        allowed_domains=frozenset({"light"}),
    )
    service = DeviceService(adapter=adapter, enabled=True)
    monkeypatch.setattr("src.tools.device_tools.get_device_service", lambda: service)

    gate = ActionGate(mode="normal")
    reminders = ReminderManager(max_pending=5, min_notify_gap_seconds=0)
    agent = CompanionAgent(
        action_gate=gate,
        reminder_manager=reminders,
        greet_on_enter=False,
    )
    context = MagicMock()
    context.update = AsyncMock()

    listed = await agent.jinx_list_devices(context)
    assert "light.desk" in listed

    blocked = await agent.jinx_call_device_service(
        context,
        domain="light",
        service="turn_on",
        entity_id="light.desk",
    )
    assert "CONFIRMATION_REQUIRED" in blocked

    set_msg = await agent.jinx_set_reminder(
        context,
        message="Check the oven",
        delay_seconds=0.05,
    )
    assert "reminder" in set_msg.lower()

    listed_reminders = await agent.jinx_list_reminders(context)
    assert "oven" in listed_reminders.lower() or "scheduled" in listed_reminders.lower()

    for _ in range(50):
        active = [
            item
            for item in reminders.list_reminders()
            if item.status == ReminderStatus.FIRED
        ]
        if active:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("companion reminder did not fire")
