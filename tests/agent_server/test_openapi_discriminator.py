"""
Test that discriminated union schemas in OpenAPI have proper discriminator fields.

This ensures that Swagger UI can properly display discriminated unions instead of
showing them as "object | object | object...".
"""

import pytest
from fastapi.testclient import TestClient

from openhands.agent_server.api import create_app


def _variant_refs(schemas: dict, name: str) -> list[str]:
    """Refs a union schema resolves to.

    A union with a single member is rendered as a plain ``$ref`` instead of a
    ``oneOf``; both forms are followed here.
    """
    schema = schemas[name]
    if "$ref" in schema:
        return [schema["$ref"]]
    return [variant["$ref"] for variant in schema["oneOf"]]


@pytest.fixture
def client():
    """Create a test client for the API."""
    return TestClient(create_app())


def test_action_schema_has_discriminator(client):
    """Test that Action schema has proper discriminator field."""
    response = client.get("/openapi.json")
    assert response.status_code == 200

    openapi_schema = response.json()

    # Check that Action schema exists
    assert "components" in openapi_schema
    assert "schemas" in openapi_schema["components"]
    schemas = openapi_schema["components"]["schemas"]

    names = ["Action"] if "Action" in schemas else ["Action-Input", "Action-Output"]
    for name in names:
        assert name in schemas, f"{name} schema should be in components/schemas"
        action_schema = schemas[name]

        refs = _variant_refs(schemas, name)
        assert "#/components/schemas/FinishAction" in refs

        # A single remaining action kind is rendered as a plain $ref; once
        # there are several, Swagger needs the discriminator.
        if "oneOf" in action_schema:
            assert "discriminator" in action_schema, (
                f"{name} should have discriminator field for proper OpenAPI "
                "documentation"
            )
            assert action_schema["discriminator"]["propertyName"] == "kind"


def test_observation_schema_has_discriminator(client):
    """Test that Observation schema has proper discriminator field."""
    response = client.get("/openapi.json")
    assert response.status_code == 200

    openapi_schema = response.json()
    schemas = openapi_schema["components"]["schemas"]

    # Observation schema should also exist and have discriminator
    if "Observation" in schemas:
        observation_schema = schemas["Observation"]

        if "oneOf" in observation_schema:
            # Check that it has discriminator
            assert "discriminator" in observation_schema, (
                "Observation should have discriminator field"
            )

            discriminator = observation_schema["discriminator"]
            assert "propertyName" in discriminator, (
                "discriminator should have propertyName field"
            )
            assert discriminator["propertyName"] == "kind", (
                "discriminator propertyName should be 'kind'"
            )


def test_event_schema_has_discriminator(client):
    """Test that Event schema has proper discriminator field if it uses oneOf."""
    response = client.get("/openapi.json")
    assert response.status_code == 200

    openapi_schema = response.json()
    schemas = openapi_schema["components"]["schemas"]

    # Event schema might also be a discriminated union
    if "Event" in schemas:
        event_schema = schemas["Event"]

        if "oneOf" in event_schema:
            # Check that it has discriminator
            assert "discriminator" in event_schema, (
                "Event should have discriminator field"
            )

            discriminator = event_schema["discriminator"]
            assert "propertyName" in discriminator, (
                "discriminator should have propertyName field"
            )
            assert discriminator["propertyName"] == "kind", (
                "discriminator propertyName should be 'kind'"
            )


def test_action_variants_have_proper_schemas(client):
    """Test that Action variants (FinishAction, etc.) have proper schemas."""
    response = client.get("/openapi.json")
    assert response.status_code == 200

    openapi_schema = response.json()
    schemas = openapi_schema["components"]["schemas"]

    # Extract action type names from $refs
    action_types = [ref.split("/")[-1] for ref in _variant_refs(schemas, "Action")]
    assert action_types

    # Check that referenced schemas exist and are proper objects
    for action_type in action_types:
        assert action_type in schemas, f"{action_type} should be in schemas"

        type_schema = schemas[action_type]

        # Should be an object
        assert type_schema.get("type") == "object", f"{action_type} should be an object"

        # Should have properties
        assert "properties" in type_schema, f"{action_type} should have properties"

        # Should have kind field with const value matching the type name
        properties = type_schema["properties"]
        assert "kind" in properties, f"{action_type} should have 'kind' field"

        kind_field = properties["kind"]
        assert "const" in kind_field or "enum" in kind_field, (
            f"{action_type}.kind should have const or enum"
        )

        # If const, it should match the type name
        if "const" in kind_field:
            assert kind_field["const"] == action_type, (
                f"{action_type}.kind const should be '{action_type}'"
            )

        # Should have title
        assert "title" in type_schema, (
            f"{action_type} should have title for better docs"
        )


def test_conversation_contracts_use_unified_acp_capable_endpoint(client):
    """The main conversation endpoint accepts and returns ACP agents."""
    response = client.get("/openapi.json")
    assert response.status_code == 200

    openapi_schema = response.json()
    schemas = openapi_schema["components"]["schemas"]

    request = schemas["StartConversationRequest"]
    agent_property = request["properties"]["agent"]
    agent_ref = agent_property.get("$ref") or agent_property["anyOf"][0]["$ref"]
    refs = set(_variant_refs(schemas, agent_ref.split("/")[-1]))
    assert "#/components/schemas/ACPAgent-Input" in refs
    assert "#/components/schemas/Agent-Input" not in refs
    assert "agent_settings" in request["properties"]
    assert "agent" not in request.get("required", [])

    response_agent = schemas["ConversationInfo"]["properties"]["agent"]
    response_agent_refs = [
        option["$ref"] for option in response_agent.get("anyOf", [response_agent])
    ]
    response_refs = {
        ref
        for agent_ref in response_agent_refs
        if agent_ref.endswith("/AgentBase-Output")
        for ref in _variant_refs(schemas, agent_ref.split("/")[-1])
    }
    assert "#/components/schemas/ACPAgent-Output" in response_refs
    assert "#/components/schemas/Agent-Output" not in response_refs
    assert "ACPConversationInfo" not in schemas

    page_schema = schemas["ConversationPage"]
    page_items = page_schema["properties"]["items"]["items"]
    assert page_items["$ref"] == "#/components/schemas/ConversationInfo"

    assert "/api/v2/conversations" not in openapi_schema["paths"]
    assert "/api/conversations" in openapi_schema["paths"]
    # The deprecated /api/acp/conversations routes were removed in v1.27.0.
    assert "/api/acp/conversations" not in openapi_schema["paths"]
