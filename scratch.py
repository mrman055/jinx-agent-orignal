import asyncio
from src.agents.companion import CompanionAgent
agent = CompanionAgent()
print(f"Tools count: {len(agent.tools)}")
print("Tools:", [t.info.name if hasattr(t, "info") else t for t in agent.tools])
