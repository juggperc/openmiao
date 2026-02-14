"""Agent core module."""

__all__ = ["AgentLoop", "ContextBuilder", "MemoryStore", "SkillsLoader"]


def __getattr__(name: str):
    if name == "AgentLoop":
        from openmiao.agent.loop import AgentLoop
        return AgentLoop
    if name == "ContextBuilder":
        from openmiao.agent.context import ContextBuilder
        return ContextBuilder
    if name == "MemoryStore":
        from openmiao.agent.memory import MemoryStore
        return MemoryStore
    if name == "SkillsLoader":
        from openmiao.agent.skills import SkillsLoader
        return SkillsLoader
    raise AttributeError(name)
