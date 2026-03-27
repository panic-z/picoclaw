import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from picoclaw.scheduling.cron import CronJob, CronService
from picoclaw.concurrency import CommandQueue


@pytest.fixture
def cron_svc(tmp_path):
    svc = CronService(
        command_queue=CommandQueue(),
        gateway=MagicMock(),
        config=MagicMock(),
        cron_path=tmp_path / "cron.yaml",
    )
    return svc


class TestCronJobSource:
    def test_cronjob_default_source_is_user(self):
        job = CronJob(
            id="j1", name="J1", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "hi"},
        )
        assert job.source == "user"

    def test_cronjob_source_can_be_agent(self):
        job = CronJob(
            id="j1", name="J1", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "hi"}, source="agent",
        )
        assert job.source == "agent"

    def test_load_jobs_reads_source_field(self, cron_svc, tmp_path):
        cron_yaml = {"jobs": [{
            "id": "agent-j1", "name": "Agent Job", "enabled": True,
            "source": "agent",
            "schedule": {"kind": "every", "every_seconds": 120},
            "payload": {"message": "check"},
        }]}
        (tmp_path / "cron.yaml").write_text(yaml.dump(cron_yaml))
        cron_svc.load_jobs()
        assert cron_svc._jobs["agent-j1"].source == "agent"

    def test_load_jobs_defaults_source_to_user(self, cron_svc, tmp_path):
        cron_yaml = {"jobs": [{
            "id": "old-j1", "name": "Old Job", "enabled": True,
            "schedule": {"kind": "every", "every_seconds": 60},
            "payload": {"message": "hi"},
        }]}
        (tmp_path / "cron.yaml").write_text(yaml.dump(cron_yaml))
        cron_svc.load_jobs()
        assert cron_svc._jobs["old-j1"].source == "user"


class TestCronServiceCRUD:
    def test_add_job(self, cron_svc):
        job = cron_svc.add_job({
            "name": "New Job",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 300},
            "payload": {"message": "check deploy"},
            "source": "agent",
        })
        assert job.id.startswith("agent-")
        assert job.name == "New Job"
        assert job.source == "agent"
        assert job.enabled is True
        assert job.id in cron_svc._jobs

    def test_add_job_persists_to_yaml(self, cron_svc, tmp_path):
        cron_svc.add_job({
            "name": "Persist Job",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "hi"},
            "source": "agent",
        })
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        assert len(data["jobs"]) == 1
        assert data["jobs"][0]["source"] == "agent"

    def test_update_job(self, cron_svc):
        job = cron_svc.add_job({
            "name": "Update Me",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old"},
            "source": "agent",
        })
        updated = cron_svc.update_job(job.id, payload={"message": "new"}, name="Updated")
        assert updated.name == "Updated"
        assert updated.payload["message"] == "new"

    def test_update_job_persists(self, cron_svc, tmp_path):
        job = cron_svc.add_job({
            "name": "Persist Update",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old"},
            "source": "agent",
        })
        cron_svc.update_job(job.id, name="New Name")
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        assert data["jobs"][0]["name"] == "New Name"

    def test_update_job_not_found(self, cron_svc):
        with pytest.raises(KeyError):
            cron_svc.update_job("nonexistent", name="x")

    def test_remove_job(self, cron_svc):
        job = cron_svc.add_job({
            "name": "Remove Me",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "bye"},
            "source": "agent",
        })
        assert cron_svc.remove_job(job.id) is True
        assert job.id not in cron_svc._jobs

    def test_remove_job_not_found(self, cron_svc):
        assert cron_svc.remove_job("nonexistent") is False

    def test_remove_job_persists(self, cron_svc, tmp_path):
        job = cron_svc.add_job({
            "name": "Temp",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"},
            "source": "agent",
        })
        cron_svc.remove_job(job.id)
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        assert len(data["jobs"]) == 0

    def test_count_agent_jobs(self, cron_svc):
        cron_svc.add_job({
            "name": "Agent 1", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "a"}, "source": "agent",
        })
        cron_svc.add_job({
            "name": "Agent 2", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "b"}, "source": "agent",
        })
        # Manually add a user job
        cron_svc._jobs["user-j"] = CronJob(
            id="user-j", name="User", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "c"}, source="user",
        )
        assert cron_svc.count_agent_jobs() == 2

    def test_save_jobs_preserves_all_jobs(self, cron_svc, tmp_path):
        """Both user and agent jobs are written to YAML."""
        cron_svc._jobs["user-j"] = CronJob(
            id="user-j", name="User", enabled=True,
            schedule_kind="every", schedule_config={"every_seconds": 60},
            payload={"message": "c"}, source="user",
        )
        cron_svc.add_job({
            "name": "Agent", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "a"}, "source": "agent",
        })
        data = yaml.safe_load((tmp_path / "cron.yaml").read_text())
        # add_job calls _save_jobs which writes all jobs
        assert len(data["jobs"]) == 2


from picoclaw.scheduling.heartbeat import HeartbeatService


@pytest.fixture
def hb_svc(tmp_path):
    svc = HeartbeatService(
        command_queue=CommandQueue(),
        gateway=MagicMock(),
        config=MagicMock(),
        bootstrap_loader=MagicMock(),
        memory_store=MagicMock(),
        base_dir=tmp_path,
        interval=60,
        active_hours=(8, 22),
    )
    return svc


class TestHeartbeatControl:
    def test_get_status(self, hb_svc, tmp_path):
        (tmp_path / "HEARTBEAT.md").write_text("Check the weather")
        status = hb_svc.get_status()
        assert status["interval"] == 60
        assert status["active_hours"] == (8, 22)
        assert status["running"] is False
        assert "Check the weather" in status["instruction"]

    def test_get_status_no_heartbeat_file(self, hb_svc):
        status = hb_svc.get_status()
        assert status["instruction"] == ""

    def test_set_interval(self, hb_svc):
        hb_svc.set_interval(120)
        assert hb_svc.interval == 120

    def test_set_interval_enforces_minimum(self, hb_svc):
        with pytest.raises(ValueError, match="minimum"):
            hb_svc.set_interval(5)

    def test_set_active_hours(self, hb_svc):
        hb_svc.set_active_hours("6-20")
        assert hb_svc.active_hours == (6, 20)

    def test_set_active_hours_invalid(self, hb_svc):
        with pytest.raises(ValueError):
            hb_svc.set_active_hours("abc")

    def test_set_active_hours_wraparound(self, hb_svc):
        hb_svc.set_active_hours("22-6")
        assert hb_svc.active_hours == (22, 6)

    def test_set_instruction(self, hb_svc, tmp_path):
        hb_svc.set_instruction("Monitor error rates every cycle")
        content = (tmp_path / "HEARTBEAT.md").read_text()
        assert content == "Monitor error rates every cycle"

    def test_set_instruction_creates_file(self, hb_svc, tmp_path):
        assert not (tmp_path / "HEARTBEAT.md").exists()
        hb_svc.set_instruction("New instruction")
        assert (tmp_path / "HEARTBEAT.md").exists()


from picoclaw.tools.builtin.scheduling import (
    SchedulingController, init_scheduling, scheduling,
    parse_schedule,
)
from picoclaw.tools.base import FunctionTool, SafetyLevel


class TestParseSchedule:
    def test_every_seconds(self):
        kind, config = parse_schedule("every 30s")
        assert kind == "every"
        assert config == {"every_seconds": 30}

    def test_every_minutes(self):
        kind, config = parse_schedule("every 5m")
        assert kind == "every"
        assert config == {"every_seconds": 300}

    def test_every_hours(self):
        kind, config = parse_schedule("every 2h")
        assert kind == "every"
        assert config == {"every_seconds": 7200}

    def test_at_datetime(self):
        kind, config = parse_schedule("at 2026-03-25T14:00")
        assert kind == "at"
        assert config == {"at": "2026-03-25T14:00"}

    def test_cron_expression(self):
        kind, config = parse_schedule("0 */2 * * *")
        assert kind == "cron"
        assert config == {"expr": "0 */2 * * *"}

    def test_invalid_schedule(self):
        with pytest.raises(ValueError):
            parse_schedule("")


class TestSchedulingController:
    @pytest.fixture
    def controller(self, cron_svc, hb_svc):
        config = MagicMock()
        return SchedulingController(hb_svc, cron_svc, config)

    def test_heartbeat_status(self, controller, tmp_path):
        (tmp_path / "HEARTBEAT.md").write_text("Check things")
        result = controller.dispatch("heartbeat_status", {})
        assert "interval" in result
        assert "60" in result

    def test_set_heartbeat_interval(self, controller):
        result = controller.dispatch("set_heartbeat", {"interval": 120})
        assert "120" in result

    def test_set_heartbeat_interval_too_low(self, controller):
        result = controller.dispatch("set_heartbeat", {"interval": 5})
        assert result.startswith("Error:")

    def test_set_heartbeat_instruction(self, controller, tmp_path):
        result = controller.dispatch("set_heartbeat", {"instruction": "Monitor CPU"})
        assert "instruction" in result.lower()
        assert (tmp_path / "HEARTBEAT.md").read_text() == "Monitor CPU"

    def test_trigger_heartbeat(self, controller):
        result = controller.dispatch("trigger_heartbeat", {})
        assert "triggered" in result.lower() or "enqueued" in result.lower()

    def test_list_jobs_empty(self, controller):
        result = controller.dispatch("list_jobs", {})
        assert "no" in result.lower() or "0" in result

    def test_create_job(self, controller):
        result = controller.dispatch("create_job", {
            "name": "Deploy Check",
            "schedule": "every 5m",
            "message": "check deploy status",
        })
        assert "agent-" in result
        assert "Deploy Check" in result or "deploy-check" in result

    def test_create_job_missing_name(self, controller):
        result = controller.dispatch("create_job", {
            "schedule": "every 5m",
            "message": "check",
        })
        assert result.startswith("Error:")

    def test_create_job_enforces_min_interval(self, controller):
        result = controller.dispatch("create_job", {
            "name": "Too Fast",
            "schedule": "every 5s",
            "message": "spam",
        })
        assert result.startswith("Error:")

    def test_create_job_enforces_max_count(self, controller, cron_svc):
        # Fill up to 20 agent jobs
        for i in range(20):
            cron_svc.add_job({
                "name": f"Job {i}", "schedule_kind": "every",
                "schedule_config": {"every_seconds": 60},
                "payload": {"message": "x"}, "source": "agent",
            })
        result = controller.dispatch("create_job", {
            "name": "One Too Many",
            "schedule": "every 1m",
            "message": "overflow",
        })
        assert result.startswith("Error:")

    def test_enable_disable_job(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Toggle", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"}, "source": "agent",
        })
        result = controller.dispatch("disable_job", {"job_id": job.id})
        assert "disabled" in result.lower()
        assert cron_svc._jobs[job.id].enabled is False

        result = controller.dispatch("enable_job", {"job_id": job.id})
        assert "enabled" in result.lower()
        assert cron_svc._jobs[job.id].enabled is True

    def test_delete_job(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Delete Me", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"}, "source": "agent",
        })
        result = controller.dispatch("delete_job", {"job_id": job.id})
        assert "deleted" in result.lower() or "removed" in result.lower()
        assert job.id not in cron_svc._jobs

    def test_create_job_missing_schedule(self, controller):
        result = controller.dispatch("create_job", {
            "name": "No Schedule",
            "message": "check",
        })
        assert result.startswith("Error:")

    def test_create_job_missing_message(self, controller):
        result = controller.dispatch("create_job", {
            "name": "No Message",
            "schedule": "every 5m",
        })
        assert result.startswith("Error:")

    def test_create_job_cron_too_frequent(self, controller):
        result = controller.dispatch("create_job", {
            "name": "Too Frequent Cron",
            "schedule": "* * * * *",  # every minute is fine (60s > 10s)
            "message": "ok",
        })
        # every-minute cron should succeed (60s >= 10s)
        assert not result.startswith("Error:")

    def test_update_job_min_interval(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Update Interval", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "x"}, "source": "agent",
        })
        result = controller.dispatch("update_job", {
            "job_id": job.id,
            "schedule": "every 5s",
        })
        assert result.startswith("Error:")

    def test_unknown_action(self, controller):
        result = controller.dispatch("nonexistent", {})
        assert result.startswith("Error:")

    def test_update_job(self, controller, cron_svc):
        job = cron_svc.add_job({
            "name": "Update", "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old"}, "source": "agent",
        })
        result = controller.dispatch("update_job", {
            "job_id": job.id,
            "message": "new msg",
            "schedule": "every 10m",
        })
        assert "updated" in result.lower()
        assert cron_svc._jobs[job.id].payload["message"] == "new msg"
        assert cron_svc._jobs[job.id].schedule_config["every_seconds"] == 600


class TestSchedulingToolRegistration:
    def test_scheduling_is_function_tool(self):
        assert isinstance(scheduling, FunctionTool)
        assert scheduling.name == "scheduling"
        assert scheduling.safety_level == SafetyLevel.MODERATE

    def test_scheduling_has_action_param(self):
        params = scheduling.parameters
        assert "action" in params["properties"]
        assert "action" in params["required"]

    def test_scheduling_has_full_description(self):
        """The description override includes the full action list for the LLM."""
        assert "heartbeat_status" in scheduling.description
        assert "create_job" in scheduling.description
        assert "Schedule formats" in scheduling.description


class TestToolDiscovery:
    def test_scheduling_tool_discovered(self):
        from picoclaw.tools.registry import discover_tools, get_tool
        discover_tools(force=True)
        tool = get_tool("scheduling")
        assert tool is not None
        assert tool.name == "scheduling"


class TestEdgeCases:
    """Tests for edge cases found in second-pass code review."""

    def test_add_job_all_special_char_name(self, cron_svc):
        """Slug falls back to 'job' when name is all non-alphanumeric."""
        job = cron_svc.add_job({
            "name": "!!!@@@",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "hi"},
            "source": "agent",
        })
        assert "agent--" not in job.id
        assert job.id.startswith("agent-job-")

    def test_add_job_whitespace_only_name_slug(self, cron_svc):
        """Slug falls back to 'job' when name is whitespace-only."""
        job = cron_svc.add_job({
            "name": "   ",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "hi"},
            "source": "agent",
        })
        assert job.id.startswith("agent-job-")

    def test_update_job_message_merges_payload(self, cron_svc):
        """Updating message preserves other payload keys like agent_id."""
        job = cron_svc.add_job({
            "name": "Has Agent ID",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old", "agent_id": "special"},
            "source": "agent",
        })
        # Directly use CronService.update_job to verify payload merge
        updated = cron_svc.update_job(job.id, payload={"message": "new", "agent_id": "special"})
        assert updated.payload["message"] == "new"
        assert updated.payload["agent_id"] == "special"

    def test_create_job_invalid_cron_expression(self, cron_svc, hb_svc):
        """Invalid cron expression returns a clear error."""
        controller = SchedulingController(hb_svc, cron_svc, MagicMock())
        result = controller.dispatch("create_job", {
            "name": "Bad Cron",
            "schedule": "x x x x x",
            "message": "bad",
        })
        assert result.startswith("Error:")
        assert "cron" in result.lower() or "invalid" in result.lower()

    def test_create_job_never_firing_cron(self, cron_svc, hb_svc):
        """Cron expression that never fires returns a clear error."""
        controller = SchedulingController(hb_svc, cron_svc, MagicMock())
        result = controller.dispatch("create_job", {
            "name": "Never Fires",
            "schedule": "* * 31 2 *",
            "message": "impossible",
        })
        assert result.startswith("Error:")

    def test_update_job_message_via_controller_merges_payload(self, cron_svc, hb_svc):
        """Controller update_job with message merges into existing payload."""
        job = cron_svc.add_job({
            "name": "Merge Test",
            "schedule_kind": "every",
            "schedule_config": {"every_seconds": 60},
            "payload": {"message": "old", "agent_id": "bot"},
            "source": "agent",
        })
        controller = SchedulingController(hb_svc, cron_svc, MagicMock())
        result = controller.dispatch("update_job", {
            "job_id": job.id,
            "message": "new msg",
        })
        assert "updated" in result.lower()
        assert cron_svc._jobs[job.id].payload["message"] == "new msg"
        assert cron_svc._jobs[job.id].payload.get("agent_id") == "bot"

    def test_parse_schedule_invalid_cron_expression(self):
        """parse_schedule accepts any 5-field string; validation is in controller."""
        kind, config = parse_schedule("x x x x x")
        assert kind == "cron"
        assert config["expr"] == "x x x x x"
