from pathlib import Path

from openhands.sdk import ACPAgentSettings, Conversation


agent = ACPAgentSettings(acp_server="codex").create_agent()
conversation = Conversation(agent=agent, workspace=Path.cwd())
try:
    conversation.send_message("Write 3 facts about the current project into FACTS.txt.")
    conversation.run()
finally:
    conversation.close()
