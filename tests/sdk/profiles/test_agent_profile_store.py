"""Tests for ``AgentProfileStore`` — mirrors the ``LLMProfileStore`` suite.

Adds the profile-specific contracts: both union variants round-trip, the
``id`` is stable across rename, and ``list_summaries`` projects the FK fields.
The profile is secret-free at rest (#4017) — every field is a reference or a
plain value, so no cipher is involved anywhere in this store.
"""

import concurrent.futures
import json
import re
import threading
from pathlib import Path

import pytest

from openhands.sdk.profiles import (
    ACPAgentProfile,
    AgentProfileStore,
    ProfileLimitExceeded,
)
from openhands.sdk.profiles.agent_profile import AGENT_PROFILE_SCHEMA_VERSION


@pytest.fixture
def agent_store(tmp_path: Path) -> AgentProfileStore:
    return AgentProfileStore(base_dir=tmp_path)


@pytest.fixture
def stored_profile() -> ACPAgentProfile:
    return ACPAgentProfile(
        name="oh",
        acp_model="default",
        revision=2,
        mcp_server_refs=["fetch"],
    )


@pytest.fixture
def acp_profile() -> ACPAgentProfile:
    return ACPAgentProfile(name="acp", acp_server="codex", acp_model="gpt-5.5/medium")


# ── Init ────────────────────────────────────────────────────────────────────


def test_init_creates_directory(tmp_path: Path) -> None:
    profile_dir = tmp_path / "agent-profiles"
    assert not profile_dir.exists()

    AgentProfileStore(base_dir=profile_dir)

    assert profile_dir.exists()
    assert profile_dir.is_dir()


def test_init_with_string_path(tmp_path: Path) -> None:
    profile_dir = str(tmp_path / "agent-profiles")
    store = AgentProfileStore(base_dir=profile_dir)

    assert store.base_dir == Path(profile_dir)
    assert store.base_dir.exists()


def test_init_with_existing_directory(tmp_path: Path) -> None:
    profile_dir = tmp_path / "agent-profiles"
    profile_dir.mkdir()

    store = AgentProfileStore(base_dir=profile_dir)
    assert store.base_dir == profile_dir


# ── List ────────────────────────────────────────────────────────────────────


def test_list_empty_store(agent_store: AgentProfileStore) -> None:
    assert agent_store.list() == []


def test_list_with_profiles(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    agent_store.save(stored_profile.model_copy(update={"name": "oh2"}))

    profiles = agent_store.list()
    assert len(profiles) == 2
    assert "oh.json" in profiles
    assert "oh2.json" in profiles


def test_list_excludes_non_json_files(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    (agent_store.base_dir / "not_a_profile.txt").write_text("hello")

    assert agent_store.list() == ["oh.json"]


# ── Save ────────────────────────────────────────────────────────────────────


def test_save_creates_file(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    assert (agent_store.base_dir / "oh.json").exists()


def test_save_writes_schema_version(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    data = json.loads((agent_store.base_dir / "oh.json").read_text())
    assert data["schema_version"] == AGENT_PROFILE_SCHEMA_VERSION


@pytest.mark.parametrize("fields", [{"tools": []}, {"skills": []}])
def test_legacy_profile_is_preserved_on_disk(agent_store, fields):
    path = agent_store.base_dir / "default.json"
    original = json.dumps(
        {"schema_version": 1, "name": "default", "llm_profile_ref": "default", **fields}
    ).encode()
    path.write_bytes(original)
    with pytest.raises(ValueError, match="Legacy profile"):
        agent_store.load("default")
    assert path.read_bytes() == original


def test_save_persists_id_inside_file(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    data = json.loads((agent_store.base_dir / "oh.json").read_text())
    assert data["id"] == str(stored_profile.id)


def test_load_rejects_newer_schema_version(agent_store: AgentProfileStore) -> None:
    (agent_store.base_dir / "future.json").write_text(
        json.dumps(
            {
                "schema_version": AGENT_PROFILE_SCHEMA_VERSION + 1,
                "name": "future",
                "agent_kind": "acp",
                "llm_profile_ref": "default",
            }
        )
    )
    with pytest.raises(ValueError, match="newer than supported"):
        agent_store.load("future")


@pytest.mark.parametrize(
    "name",
    [
        # Empty names are rejected by the model (``name`` has min_length=1), so
        # only names the model accepts but the store rejects are covered here.
        ".",
        "..",
        "my/profile",
        ".leading-dot",
        "-leading-dash",
        "name with space",
        "name@symbol",
        "a" * 65,
    ],
)
def test_save_with_invalid_profile_name(
    name: str, agent_store: AgentProfileStore
) -> None:
    profile = ACPAgentProfile(name=name, acp_model="default")
    with pytest.raises(ValueError, match=re.escape(f"Invalid profile name: {name!r}.")):
        agent_store.save(profile)


def test_save_writes_valid_json(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    data = json.loads((agent_store.base_dir / "oh.json").read_text())
    assert data["agent_kind"] == "acp"
    assert data["acp_model"] == "default"
    assert data["mcp_server_refs"] == ["fetch"]


def test_save_overwrites_existing(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    agent_store.save(stored_profile.model_copy(update={"acp_model": "other"}))

    loaded = agent_store.load("oh")
    assert isinstance(loaded, ACPAgentProfile)
    assert loaded.acp_model == "other"


# ── Round-trip (secret-free, no cipher) ─────────────────────────────────────


def test_roundtrip_stored_profile(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    loaded = agent_store.load("oh")

    assert isinstance(loaded, ACPAgentProfile)
    assert loaded.id == stored_profile.id
    assert loaded.acp_model == "default"
    assert loaded.mcp_server_refs == ["fetch"]
    assert loaded.revision == 2


def test_roundtrip_acp(
    agent_store: AgentProfileStore, acp_profile: ACPAgentProfile
) -> None:
    agent_store.save(acp_profile)
    loaded = agent_store.load("acp")

    assert isinstance(loaded, ACPAgentProfile)
    assert loaded.id == acp_profile.id
    assert loaded.acp_server == "codex"
    assert loaded.acp_model == "gpt-5.5/medium"


# ── Load ────────────────────────────────────────────────────────────────────


def test_load_nonexistent_profile(agent_store: AgentProfileStore) -> None:
    with pytest.raises(FileNotFoundError) as exc_info:
        agent_store.load("nonexistent")
    assert "nonexistent" in str(exc_info.value)
    assert "not found" in str(exc_info.value)


def test_load_nonexistent_shows_available(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    with pytest.raises(FileNotFoundError) as exc_info:
        agent_store.load("nonexistent")
    assert "oh.json" in str(exc_info.value)


def test_load_corrupted_profile(agent_store: AgentProfileStore) -> None:
    (agent_store.base_dir / "corrupted.json").write_text("{ invalid json }")
    with pytest.raises(ValueError) as exc_info:
        agent_store.load("corrupted")
    assert "Failed to load profile" in str(exc_info.value)


# ── Delete ──────────────────────────────────────────────────────────────────


def test_delete_existing_profile(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    assert "oh.json" in agent_store.list()

    agent_store.delete("oh")
    assert "oh.json" not in agent_store.list()


def test_delete_nonexistent_profile(agent_store: AgentProfileStore) -> None:
    agent_store.delete("nonexistent")


# ── Rename ──────────────────────────────────────────────────────────────────


def test_rename_moves_file(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    agent_store.rename("oh", "renamed")

    assert (agent_store.base_dir / "renamed.json").exists()
    assert not (agent_store.base_dir / "oh.json").exists()


def test_rename_syncs_internal_name_and_preserves_id(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    original_id = stored_profile.id
    agent_store.rename("oh", "renamed")

    loaded = agent_store.load("renamed")
    assert loaded.name == "renamed"
    assert loaded.id == original_id


def test_rename_source_missing_raises(agent_store: AgentProfileStore) -> None:
    with pytest.raises(FileNotFoundError, match="missing"):
        agent_store.rename("missing", "anywhere")


def test_rename_target_exists_raises(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    agent_store.save(stored_profile.model_copy(update={"name": "taken"}))

    with pytest.raises(FileExistsError, match="taken"):
        agent_store.rename("oh", "taken")

    assert (agent_store.base_dir / "oh.json").exists()
    assert (agent_store.base_dir / "taken.json").exists()


def test_rename_same_name_is_noop(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    agent_store.rename("oh", "oh")
    assert agent_store.list() == ["oh.json"]


def test_rename_same_name_missing_raises(agent_store: AgentProfileStore) -> None:
    with pytest.raises(FileNotFoundError, match="ghost"):
        agent_store.rename("ghost", "ghost")


def test_rename_case_only_change(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)

    agent_store.rename("oh", "OH")

    assert agent_store.list() == ["OH.json"]
    assert agent_store.load("OH").name == "OH"


def test_rename_invalid_name_raises(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    with pytest.raises(ValueError, match="Invalid profile name"):
        agent_store.rename("oh", "../escape")


# ── list_summaries ──────────────────────────────────────────────────────────


def test_list_summaries_empty(agent_store: AgentProfileStore) -> None:
    assert agent_store.list_summaries() == []


def test_list_summaries_returns_fk_fields(
    agent_store: AgentProfileStore,
    stored_profile: ACPAgentProfile,
    acp_profile: ACPAgentProfile,
) -> None:
    agent_store.save(stored_profile)
    agent_store.save(acp_profile)

    by_name = {s["name"]: s for s in agent_store.list_summaries()}

    oh = by_name["oh"]
    assert oh["id"] == str(stored_profile.id)
    assert oh["agent_kind"] == "acp"
    assert oh["revision"] == 2
    assert oh["llm_profile_ref"] is None
    assert oh["mcp_server_refs"] == ["fetch"]

    acp = by_name["acp"]
    assert acp["agent_kind"] == "acp"
    # ACP profiles have no llm_profile_ref.
    assert acp["llm_profile_ref"] is None


def test_list_summaries_projects_only_fk_fields(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)

    summaries = agent_store.list_summaries()
    assert summaries[0]["name"] == "oh"
    assert set(summaries[0]) == {
        "id",
        "name",
        "agent_kind",
        "revision",
        "llm_profile_ref",
        "mcp_server_refs",
    }


def test_list_summaries_skips_corrupted(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    (agent_store.base_dir / "bad.json").write_text("{ not valid json")

    assert [s["name"] for s in agent_store.list_summaries()] == ["oh"]


def test_list_summaries_skips_non_dict(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    (agent_store.base_dir / "list.json").write_text("[1, 2, 3]")

    assert [s["name"] for s in agent_store.list_summaries()] == ["oh"]


def test_list_summaries_skips_invalid_filename(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    (agent_store.base_dir / ".hidden.json").write_text('{"name": "x"}')
    (agent_store.base_dir / "bad@name.json").write_text('{"name": "x"}')

    assert [s["name"] for s in agent_store.list_summaries()] == ["oh"]


def test_list_summaries_skips_undecodable_file(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile)
    (agent_store.base_dir / "binary.json").write_bytes(b"\xff\xfe\x00garbage")

    assert [s["name"] for s in agent_store.list_summaries()] == ["oh"]


# ── max_profiles ────────────────────────────────────────────────────────────


def test_save_with_max_profiles_blocks_over_limit(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile.model_copy(update={"name": "a"}))
    agent_store.save(stored_profile.model_copy(update={"name": "b"}))

    with pytest.raises(ProfileLimitExceeded, match="2"):
        agent_store.save(
            stored_profile.model_copy(update={"name": "c"}), max_profiles=2
        )


def test_save_with_max_profiles_allows_overwrite(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile.model_copy(update={"name": "a"}))
    agent_store.save(stored_profile.model_copy(update={"name": "b"}))

    agent_store.save(stored_profile.model_copy(update={"name": "a"}), max_profiles=2)
    assert len(agent_store.list()) == 2


def test_save_with_max_profiles_ignores_invalid_filenames(
    agent_store: AgentProfileStore, stored_profile: ACPAgentProfile
) -> None:
    agent_store.save(stored_profile.model_copy(update={"name": "real"}))
    (agent_store.base_dir / ".hidden.json").write_text('{"name": "x"}')
    (agent_store.base_dir / "bad@name.json").write_text('{"name": "x"}')

    agent_store.save(
        stored_profile.model_copy(update={"name": "another"}), max_profiles=2
    )
    assert "another.json" in agent_store.list()


def test_save_cleans_up_tmp_on_replace_failure(
    agent_store: AgentProfileStore,
    stored_profile: ACPAgentProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", boom)

    with pytest.raises(OSError, match="disk full"):
        agent_store.save(stored_profile)

    assert list(agent_store.base_dir.glob("*.tmp")) == []


# ── Concurrency ─────────────────────────────────────────────────────────────


def test_concurrent_saves(tmp_path: Path) -> None:
    store = AgentProfileStore(base_dir=tmp_path)
    num_threads = 10
    results: list[int] = []
    errors: list[tuple[int, Exception]] = []

    def save_profile(index: int) -> None:
        try:
            store.save(
                ACPAgentProfile(name=f"profile_{index}", acp_model=f"llm_{index}")
            )
            results.append(index)
        except Exception as e:
            errors.append((index, e))

    threads = [
        threading.Thread(target=save_profile, args=(i,)) for i in range(num_threads)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(results) == num_threads
    assert len(store.list()) == num_threads


def test_concurrent_reads_and_writes(tmp_path: Path) -> None:
    store = AgentProfileStore(base_dir=tmp_path)
    for i in range(5):
        store.save(ACPAgentProfile(name=f"profile_{i}", acp_model=f"llm_{i}"))

    errors: list[tuple[str, str | int, Exception]] = []
    read_results: list[str] = []
    write_results: list[int] = []

    def read_profile(name: str) -> None:
        try:
            loaded = store.load(name)
            read_results.append(loaded.name)
        except Exception as e:
            errors.append(("read", name, e))

    def write_profile(index: int) -> None:
        try:
            store.save(ACPAgentProfile(name=f"new_profile_{index}", acp_model="x"))
            write_results.append(index)
        except Exception as e:
            errors.append(("write", index, e))

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        futures = []
        for i in range(5):
            futures.append(executor.submit(read_profile, f"profile_{i}"))
        for i in range(5):
            futures.append(executor.submit(write_profile, i))
        concurrent.futures.wait(futures)

    assert errors == []
    assert len(read_results) == 5
    assert len(write_results) == 5


def test_full_workflow(agent_store: AgentProfileStore) -> None:
    profile = ACPAgentProfile(name="wf", acp_model="default", revision=1)

    agent_store.save(profile)
    assert "wf.json" in agent_store.list()

    loaded = agent_store.load("wf")
    assert loaded.id == profile.id
    assert isinstance(loaded, ACPAgentProfile)
    assert loaded.acp_model == "default"

    agent_store.rename("wf", "wf2")
    assert agent_store.load("wf2").id == profile.id

    agent_store.delete("wf2")
    assert agent_store.list() == []
