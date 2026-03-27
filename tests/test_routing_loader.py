import pytest
from pathlib import Path
from picoclaw.routing.loader import load_bindings_from_yaml
from picoclaw.routing.binding import BindingTable


def test_load_bindings_from_yaml(tmp_path):
    yaml_content = """
bindings:
  - agent_id: sage
    tier: 1
    match_key: peer_id
    match_value: "feishu:admin-001"
    priority: 10
  - agent_id: luna
    tier: 4
    match_key: channel
    match_value: feishu
  - agent_id: default
    tier: 5
    match_key: default
    match_value: "*"
"""
    yaml_file = tmp_path / "bindings.yaml"
    yaml_file.write_text(yaml_content)
    
    table = load_bindings_from_yaml(yaml_file)
    
    assert len(table.list_bindings()) == 3
    
    # Test resolution
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="admin-001")
    assert agent_id == "sage"


def test_load_bindings_missing_file(tmp_path):
    table = load_bindings_from_yaml(tmp_path / "nonexistent.yaml")
    assert len(table.list_bindings()) == 0
