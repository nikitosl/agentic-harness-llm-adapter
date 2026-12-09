"""The store-agnostic prereqs for the cloud AgentProfiles surface (#3730).

Proves the FK helpers (``profile_refs``), the id/revision lifecycle
(``save_profile_preserving_identity``), and the seed/422 hoists work against a
**non-file** store — i.e. a backend that satisfies ``AgentProfileStoreProtocol``
without ``base_dir`` / ``_atomic_write``, the way a cloud DB-backed store will.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

import pytest

from openhands.sdk.profiles import (
    SEED_PROFILE_NAME,
    ACPAgentProfile,
    AgentProfileStoreProtocol,
    ProfileLimitExceeded,
    build_seed_profile,
    safe_validation_error_detail,
    save_profile_preserving_identity,
    validate_agent_profile,
)
from openhands.sdk.settings.model import validate_agent_settings


class InMemoryAgentProfileStore:
    """Minimal non-file ``AgentProfileStoreProtocol`` impl (the cloud envelope).

    Holds profiles in a dict keyed by name, exposes the metadata + write
    primitives the SDK FK / identity helpers need, and provides a re-entrant
    no-op ``lock`` (a cloud store's router holds the row transaction instead).
    """

    def __init__(self) -> None:
        self._profiles: dict[str, ACPAgentProfile] = {}

    @contextmanager
    def lock(self, timeout: float = 30.0):
        yield  # re-entrant no-op

    def list(self) -> list[str]:
        return [f"{name}.json" for name in self._profiles]

    def list_summaries(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, p in self._profiles.items():
            d = p.model_dump(mode="json")
            kind = d.get("agent_kind", "openhands")
            out.append(
                {
                    "id": d.get("id"),
                    "name": name,
                    "agent_kind": kind,
                    "revision": d.get("revision"),
                    "llm_profile_ref": (
                        d.get("llm_profile_ref") if kind == "openhands" else None
                    ),
                    "mcp_server_refs": d.get("mcp_server_refs"),
                }
            )
        return out

    def save(self, profile, *, max_profiles=None) -> None:
        if (
            max_profiles is not None
            and profile.name not in self._profiles
            and len(self._profiles) >= max_profiles
        ):
            raise ProfileLimitExceeded(f"Profile limit reached ({max_profiles}).")
        self._profiles[profile.name] = profile

    def load(self, name):
        if name not in self._profiles:
            raise FileNotFoundError(name)
        return self._profiles[name]

    def delete(self, name) -> None:
        self._profiles.pop(name, None)

    def rename(self, old_name, new_name) -> None:
        if old_name not in self._profiles:
            raise FileNotFoundError(old_name)
        if new_name in self._profiles:
            raise FileExistsError(new_name)
        p = self._profiles.pop(old_name)
        self._profiles[new_name] = p.model_copy(update={"name": new_name})

    def name_for_id(self, profile_id) -> str | None:
        target = str(profile_id)
        for name, p in self._profiles.items():
            if str(p.id) == target:
                return name
        return None


def test_inmemory_store_satisfies_protocol():
    # runtime_checkable: a non-file backend is structurally interchangeable.
    assert isinstance(InMemoryAgentProfileStore(), AgentProfileStoreProtocol)


def test_save_preserving_identity_mints_then_keeps_id_and_bumps_revision():
    store = InMemoryAgentProfileStore()
    created = save_profile_preserving_identity(
        store, ACPAgentProfile(name="p", acp_model="gpt")
    )
    assert created.revision == 0
    first_id = created.id

    # Overwrite keeps the id and bumps revision; a client-supplied id is ignored.
    again = save_profile_preserving_identity(
        store, ACPAgentProfile(name="p", acp_model="haiku")
    )
    assert again.id == first_id
    assert again.revision == 1
    reloaded = store.load("p")
    assert isinstance(reloaded, ACPAgentProfile)
    assert reloaded.acp_model == "haiku"

    # A different name mints a fresh id.
    other = save_profile_preserving_identity(
        store, ACPAgentProfile(name="q", acp_model="gpt")
    )
    assert other.id != first_id
    assert other.revision == 0


def test_save_preserving_identity_enforces_limit():
    store = InMemoryAgentProfileStore()
    save_profile_preserving_identity(
        store, ACPAgentProfile(name="a", acp_model="gpt"), max_profiles=1
    )
    with pytest.raises(ProfileLimitExceeded):
        save_profile_preserving_identity(
            store,
            ACPAgentProfile(name="b", acp_model="gpt"),
            max_profiles=1,
        )
    # Overwriting the existing one is allowed at the cap.
    save_profile_preserving_identity(
        store, ACPAgentProfile(name="a", acp_model="haiku"), max_profiles=1
    )


def test_build_seed_profile_acp_branch():
    settings = validate_agent_settings(
        {"agent_kind": "acp", "acp_server": "claude-code"}
    )
    profile = build_seed_profile(settings, active_llm_profile="ignored")
    assert isinstance(profile, ACPAgentProfile)
    assert profile.name == SEED_PROFILE_NAME
    assert profile.acp_server == "claude-code"
    assert profile.mcp_server_refs is None
    # ACP profiles have no skill-selection field — they own their tooling.
    assert not hasattr(profile, "skill_refs")
    assert not hasattr(profile, "disabled_skills")
    assert not hasattr(profile, "llm_profile_ref")


def test_safe_validation_error_detail_surfaces_msg_without_input():
    secret = "sk-super-secret-value"
    with pytest.raises(Exception) as exc_info:
        # extra=forbid -> the unexpected key (carrying a value) triggers a
        # ValidationError whose ``input`` echoes the rejected value.
        validate_agent_profile({"name": "p", "llm_profile_ref": "gpt", "leak": secret})
    from pydantic import ValidationError

    assert isinstance(exc_info.value, ValidationError)
    detail = safe_validation_error_detail(exc_info.value)
    assert detail, "expected at least one error entry"
    # loc/type/msg are surfaced so a client can see *why* the save failed;
    # ``input`` (which echoes the whole rejected payload) is dropped.
    for entry in detail:
        assert set(entry.keys()) == {"loc", "type", "msg"}
    # The rejected value lived in ``input``, which is dropped — so a value passed
    # in an unexpected field never appears in the detail.
    assert secret not in repr(detail)
