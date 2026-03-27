import pytest
from picoclaw.routing.binding import Binding, BindingTable


def test_binding_creation():
    b = Binding(agent_id="luna", tier=5, match_key="default", match_value="*")
    assert b.agent_id == "luna"
    assert b.tier == 5
    assert b.priority == 0


def test_binding_table_add_and_sort():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=1, match_key="peer_id", match_value="vip"))
    
    # Should be sorted by tier (ascending)
    assert table._bindings[0].tier == 1
    assert table._bindings[1].tier == 5


def test_binding_table_tier5_default():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    
    agent_id, binding = table.resolve(channel="cli", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "luna"


def test_binding_table_tier4_channel():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "sage"
    
    agent_id, _ = table.resolve(channel="cli", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "luna"


def test_binding_table_tier1_peer_id():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=1, match_key="peer_id", match_value="feishu:vip-user"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="vip-user")
    assert agent_id == "sage"
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="normal-user")
    assert agent_id == "luna"


def test_binding_table_tier3_account_id():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=3, match_key="account_id", match_value="bot-001"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="bot-001", guild_id="", peer_id="user1")
    assert agent_id == "sage"


def test_binding_table_tier2_guild_id():
    table = BindingTable()
    table.add(Binding("luna", tier=5, match_key="default", match_value="*"))
    table.add(Binding("sage", tier=2, match_key="guild_id", match_value="group-abc"))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="group-abc", peer_id="user1")
    assert agent_id == "sage"


def test_binding_table_priority_within_tier():
    table = BindingTable()
    table.add(Binding("luna", tier=4, match_key="channel", match_value="feishu", priority=0))
    table.add(Binding("sage", tier=4, match_key="channel", match_value="feishu", priority=10))
    
    agent_id, _ = table.resolve(channel="feishu", account_id="", guild_id="", peer_id="user1")
    assert agent_id == "sage"  # Higher priority wins
