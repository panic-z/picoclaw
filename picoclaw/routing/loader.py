from pathlib import Path

import yaml

from picoclaw.routing.binding import Binding, BindingTable


def load_bindings_from_yaml(path: Path) -> BindingTable:
    table = BindingTable()

    if not path.exists():
        return table

    with open(path) as f:
        data = yaml.safe_load(f)

    for binding_data in data.get("bindings", []):
        binding = Binding(
            agent_id=binding_data["agent_id"],
            tier=binding_data["tier"],
            match_key=binding_data["match_key"],
            match_value=binding_data["match_value"],
            priority=binding_data.get("priority", 0),
        )
        table.add(binding)

    return table
