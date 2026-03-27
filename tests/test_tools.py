from picoclaw.tools.base import Tool, SafetyLevel


def test_safety_level_enum():
    assert SafetyLevel.SAFE.value == "safe"
    assert SafetyLevel.DANGEROUS.value == "dangerous"


def test_tool_interface():
    class DummyTool(Tool):
        @property
        def name(self) -> str:
            return "dummy"

        @property
        def description(self) -> str:
            return "A dummy tool"

        @property
        def parameters(self) -> dict:
            return {"type": "object", "properties": {}}

        def execute(self, **kwargs) -> str:
            return "done"

    tool = DummyTool()
    assert tool.name == "dummy"
    assert tool.safety_level == SafetyLevel.MODERATE
    assert tool.execute() == "done"