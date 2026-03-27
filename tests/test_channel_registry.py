from __future__ import annotations


import yaml

from picoclaw.channels.registry import Availability, ChannelRegistry


# ---------------------------------------------------------------------------
# 1. Defaults loaded without any yaml file
# ---------------------------------------------------------------------------


def test_defaults_loaded():
    reg = ChannelRegistry()
    names = {m.name for m in reg.all()}
    assert "cli" in names
    assert "feishu" in names
    assert "telegram" in names


# ---------------------------------------------------------------------------
# 2. get() returns correct ChannelMeta fields
# ---------------------------------------------------------------------------


def test_get_meta():
    reg = ChannelRegistry()
    meta = reg.get("cli")
    assert meta is not None
    assert meta.name == "cli"
    assert meta.channel_type == "cli"
    assert "text" in meta.capabilities
    assert meta.availability == Availability.SESSION_ONLY
    assert meta.push_capable is False
    assert meta.urgency_ceiling == "normal"


# ---------------------------------------------------------------------------
# 3. push_capable_channels — only push-capable ones
# ---------------------------------------------------------------------------


def test_push_capable():
    reg = ChannelRegistry()
    names = {m.name for m in reg.push_capable_channels()}
    assert "feishu" in names
    assert "telegram" in names
    assert "discord" in names
    assert "cli" not in names
    assert "websocket" not in names


# ---------------------------------------------------------------------------
# 4. channels_for_urgency("critical") — only critical channels
# ---------------------------------------------------------------------------


def test_channels_for_urgency_critical():
    reg = ChannelRegistry()
    names = {m.name for m in reg.channels_for_urgency("critical")}
    assert "feishu" in names
    assert "telegram" in names
    assert "cli" not in names
    assert "discord" not in names


# ---------------------------------------------------------------------------
# 5. channels_for_urgency("normal") — normal, high, critical
# ---------------------------------------------------------------------------


def test_channels_for_urgency_normal():
    reg = ChannelRegistry()
    names = {m.name for m in reg.channels_for_urgency("normal")}
    assert "cli" in names
    assert "feishu" in names
    assert "telegram" in names


# ---------------------------------------------------------------------------
# 6. channels_for_urgency("low") — all channels
# ---------------------------------------------------------------------------


def test_channels_for_urgency_low():
    reg = ChannelRegistry()
    all_names = {m.name for m in reg.all()}
    low_names = {m.name for m in reg.channels_for_urgency("low")}
    assert all_names == low_names


# ---------------------------------------------------------------------------
# 7. YAML override — feishu enabled=False
# ---------------------------------------------------------------------------


def test_yaml_override(tmp_path):
    cfg = {"channels": {"feishu": {"enabled": False}}}
    (tmp_path / "channels.yaml").write_text(yaml.dump(cfg))
    reg = ChannelRegistry(base_dir=tmp_path)
    meta = reg.get("feishu")
    assert meta is not None
    assert meta.enabled is False


# ---------------------------------------------------------------------------
# 8. YAML new channel — registered correctly
# ---------------------------------------------------------------------------


def test_yaml_new_channel(tmp_path):
    cfg = {
        "channels": {
            "slack": {
                "type": "slack",
                "capabilities": ["text", "markdown"],
                "availability": "always",
                "urgency_ceiling": "high",
                "push_capable": True,
                "enabled": True,
            }
        }
    }
    (tmp_path / "channels.yaml").write_text(yaml.dump(cfg))
    reg = ChannelRegistry(base_dir=tmp_path)
    meta = reg.get("slack")
    assert meta is not None
    assert meta.channel_type == "slack"
    assert meta.push_capable is True
    assert meta.availability == Availability.ALWAYS


# ---------------------------------------------------------------------------
# 9. mark_available → is_available True
# ---------------------------------------------------------------------------


def test_mark_available():
    reg = ChannelRegistry()
    reg.mark_available("cli", True)
    assert reg.is_available("cli") is True


# ---------------------------------------------------------------------------
# 10. Fresh registry — is_available False (not yet marked)
# ---------------------------------------------------------------------------


def test_unavailable_when_not_marked():
    reg = ChannelRegistry()
    assert reg.is_available("cli") is False


# ---------------------------------------------------------------------------
# 11. Missing channels.yaml → loads defaults, no crash
# ---------------------------------------------------------------------------


def test_missing_yaml_ok(tmp_path):
    reg = ChannelRegistry(base_dir=tmp_path)
    assert reg.get("cli") is not None
    assert reg.get("feishu") is not None
