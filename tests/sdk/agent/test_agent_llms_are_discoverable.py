from pydantic import Field

from openhands.sdk import LLM
from tests.fixtures.agents import FixtureAgent


def check_usage_id_exists(usage_id: str, llms: list[LLM]):
    usage_ids = [llm.usage_id for llm in llms]
    return usage_id in usage_ids


# Define CustomAgent at module level to avoid "local class not supported" error
# during serialization tests. Local classes (defined inside functions) cannot be
# deserialized because they may not exist at deserialization time.
class CustomAgentWithRouters(FixtureAgent):
    """Custom agent with additional LLM routers for testing LLM discovery."""

    model_routers: list[LLM] = Field(default_factory=list)


def test_automatic_llm_discovery():
    llm_usage_id = "main-agent"
    agent = FixtureAgent(llm=LLM(model="test-model", usage_id=llm_usage_id))

    llms = list(agent.get_all_llms())
    assert len(llms) == 1
    assert check_usage_id_exists(llm_usage_id, llms)


def test_automatic_llm_discovery_for_custom_agent_with_duplicates():
    llm_usage_id = "main-agent"
    router_usage_id = "secondary_llm"
    router_usage_id_2 = "tertiary_llm"

    agent_llm = LLM(model="test-model", usage_id=llm_usage_id)
    router_llm = LLM(model="test-model", usage_id=router_usage_id)
    router_llm_2 = LLM(model="test-model", usage_id=router_usage_id_2)

    agent = CustomAgentWithRouters(
        llm=agent_llm,
        model_routers=[agent_llm, router_llm, router_llm_2],
    )

    llms = list(agent.get_all_llms())
    assert len(llms) == 3
    assert check_usage_id_exists(llm_usage_id, llms)
    assert check_usage_id_exists(router_usage_id, llms)
    assert check_usage_id_exists(router_usage_id_2, llms)


def test_automatic_llm_discovery_with_llm_as_base_class():
    class NewLLM(LLM):
        list_llms: list[LLM] = Field(default_factory=list)
        dict_llms: dict[str, LLM] = Field(default_factory=dict)
        raw_llm: LLM | None = None

    list_llm = LLM(model="list-model", usage_id="list-model")
    dict_llm = LLM(model="dict-model", usage_id="dict-model")
    raw_llm = LLM(model="raw_llm", usage_id="raw_llm")

    new_llm = NewLLM(
        model="new-llm-type",
        usage_id="new-llm-test",
        list_llms=[list_llm],
        dict_llms={"key": dict_llm},
        raw_llm=raw_llm,
    )

    agent = FixtureAgent(llm=new_llm)
    llms = list(agent.get_all_llms())

    assert len(llms) == 3
