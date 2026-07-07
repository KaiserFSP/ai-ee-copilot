"""
Agent factory — create and register all agents.
"""
from agents.base import BaseAgent
from agents.orchestrator import Orchestrator
from agents.bom_agent import create_bom_agent
from agents.pcb_agent import create_pcb_agent
from agents.test_analyst import create_test_agent
from agents.knowledge_agent import create_knowledge_agent
from agents.jlc_agent import create_jlc_agent


__all__ = [
    "BaseAgent",
    "Orchestrator",
    "create_bom_agent",
    "create_pcb_agent",
    "create_test_agent",
    "create_knowledge_agent",
    "create_jlc_agent",
    "create_all_agents",
    "setup_orchestrator",
]


def create_all_agents() -> dict:
    """Create all specialized agents."""
    agents = {
        "bom": create_bom_agent(),
        "pcb": create_pcb_agent(),
        "test": create_test_agent(),
        "knowledge": create_knowledge_agent(),
    }
    # JLC agent is optional — only register if jlcmcp is available
    try:
        agents["jlc"] = create_jlc_agent()
    except Exception as e:
        print(f"[Agents] JLC agent not available (jlcmcp may not be built): {e}")
    return agents


def setup_orchestrator() -> Orchestrator:
    """Create and configure the orchestrator with all agents."""
    orchestrator = Orchestrator()
    agents = create_all_agents()
    for agent in agents.values():
        orchestrator.register_agent(agent)
    return orchestrator
