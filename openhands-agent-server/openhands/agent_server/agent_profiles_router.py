"""HTTP endpoints for managing named ``AgentProfile`` launch specs.

Mirrors ``profiles_router.py`` (the LLM ``/api/profiles`` router) but serves the
reference-bearing :class:`~openhands.sdk.profiles.AgentProfile` union and keeps a
*separate* active pointer (``active_agent_profile_id``). Activation here is
pointer-only — unlike the LLM ``/activate`` it must **not** write
``agent_settings`` (the creation-time-only contract).

``POST /{name}/materialize`` performs a dry-run resolve of a stored profile, or
of a draft body, and returns
:class:`~openhands.sdk.profiles.AgentProfileDiagnostics` (never raises on
dangling refs — those appear in the body).
"""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, status
from pydantic import BaseModel, ConfigDict, Field, PlainValidator, ValidationError

from openhands.agent_server.config import Config
from openhands.agent_server.dependencies import (
    get_agent_profile_store,
    get_cipher,
    get_config,
    get_settings_store,
    get_stores,
)
from openhands.agent_server.launch import (
    server_launch_stores,
    target_launch_runtime,
)
from openhands.agent_server.persistence import (
    FileSettingsStore,
    PersistedSettings,
    ServerStores,
    run_store,
)
from openhands.sdk.errors import Conflict, NotFound, OperationFailed, Unprocessable
from openhands.sdk.launch import preview_launch
from openhands.sdk.logger import get_logger
from openhands.sdk.profiles import (
    ACPAgentProfile,
    AgentProfile,
    AgentProfileDiagnostics,
    AgentProfileInfo,
    AgentProfileListResponse,
    AgentProfileStore,
    ProfileLimitExceeded,
    safe_validation_error_detail,
    save_profile_preserving_identity,
    validate_agent_profile,
)
from openhands.sdk.profiles.agent_profile_store import (
    PROFILE_NAME_PATTERN,
    canonical_profile_name,
)
from openhands.sdk.utils.cipher import Cipher


logger = get_logger(__name__)

agent_profiles_router = APIRouter(prefix="/agent-profiles", tags=["Agent Profiles"])

MAX_AGENT_PROFILES = 50

ProfileName = Annotated[
    str,
    Path(min_length=1, max_length=64, pattern=PROFILE_NAME_PATTERN),
]
ProfileId = Annotated[str, Path(min_length=1, max_length=128)]


class AgentProfileDetailResponse(BaseModel):
    name: str
    profile: dict[str, Any]


class AgentProfileMutationResponse(BaseModel):
    name: str
    message: str


class ActivateAgentProfileResponse(BaseModel):
    id: str
    message: str
    # Always False: activation is pointer-only by contract. The field documents
    # that agent_settings was untouched; materialize (#3717) is the path that
    # resolves a profile into settings.
    agent_settings_applied: bool = False


def _raw_profile_payload(value: Any) -> dict[str, Any] | None:
    if value is not None and not isinstance(value, dict):
        raise ValueError("profile must be an object")
    return value


class MaterializeAgentProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Kept raw so the draft goes through the same migrations as a save.
    profile: Annotated[
        dict[str, Any] | None,
        PlainValidator(
            _raw_profile_payload, json_schema_input_type=AgentProfile | None
        ),
    ] = Field(
        default=None,
        description=(
            "Draft profile to evaluate instead of the stored one. The path name "
            "overrides the draft's name."
        ),
    )


class RenameAgentProfileRequest(BaseModel):
    new_name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=PROFILE_NAME_PATTERN,
    )


def _ensure_active_profile(stores: ServerStores) -> None:
    """Keep a stored ACP profile active when one exists."""
    store = stores.agent_profiles
    settings_store = stores.settings
    with store.lock():
        settings = settings_store.load_existing() or PersistedSettings()
        active_id = settings.active_agent_profile_id
        if active_id is not None and store.name_for_id(active_id) is not None:
            return
        target = next(
            (
                (p["name"], str(p["id"]))
                for p in store.list_summaries()
                if p["agent_kind"] == "acp" and p["id"]
            ),
            None,
        )
        if target is None and active_id is None:
            return
        name, profile_id = target or (None, None)

        def set_pointer(s: PersistedSettings) -> PersistedSettings:
            s.active_agent_profile_id = profile_id
            return s

        settings_store.update(set_pointer)
        logger.info(f"Activated agent profile '{name}' (id={profile_id})")


def active_agent_profile(stores: ServerStores) -> ACPAgentProfile | None:
    """Return the selected ACP profile, or None if no ACP profile is saved."""
    store = stores.agent_profiles
    _ensure_active_profile(stores)
    settings = stores.settings.load_existing() or PersistedSettings()
    if settings.active_agent_profile_id is None:
        return None
    name = store.name_for_id(settings.active_agent_profile_id)
    if name is None:
        return None
    try:
        profile = store.load(name)
        return profile if isinstance(profile, ACPAgentProfile) else None
    except FileNotFoundError:
        return None


def _summary_id_for_name(store: AgentProfileStore, name: str) -> str | None:
    """Return the stable id of the profile stored under ``name``, if present."""
    name = canonical_profile_name(name)
    for summary in store.list_summaries():
        if summary.get("name") == name:
            sid = summary.get("id")
            return str(sid) if sid is not None else None
    return None


@agent_profiles_router.get(
    "",
    response_model=AgentProfileListResponse,
    responses={409: {"description": "settings.json exists but cannot be read"}},
)
def list_agent_profiles(
    stores: ServerStores = Depends(get_stores),
) -> AgentProfileListResponse:
    """List the stored ACP profiles and the active pointer.

    The first saved ACP profile is selected if the previous selection is unavailable.
    """
    settings_store = stores.settings
    settings = settings_store.load_existing() or PersistedSettings()

    store = stores.agent_profiles
    _ensure_active_profile(stores)
    settings = settings_store.load_existing() or settings

    summaries = store.list_summaries()

    return AgentProfileListResponse(
        profiles=[AgentProfileInfo(**s) for s in summaries if s["agent_kind"] == "acp"],
        active_agent_profile_id=settings.active_agent_profile_id,
    )


@agent_profiles_router.get("/{name}", response_model=AgentProfileDetailResponse)
def get_agent_profile(
    name: ProfileName,
    store: AgentProfileStore = Depends(get_agent_profile_store),
) -> AgentProfileDetailResponse:
    """Get a stored profile.

    A profile is secret-free at rest (#4017), so there is nothing to mask or
    expose — unlike the LLM ``/api/profiles`` router, this endpoint has no
    ``X-Expose-Secrets`` behavior.
    """
    try:
        profile = store.load(name)
    except FileNotFoundError:
        raise NotFound(f"Agent profile '{name}' not found")

    payload = profile.model_dump(mode="json")
    return AgentProfileDetailResponse(name=name, profile=payload)


def _validate_profile_payload(
    payload: dict[str, Any],
) -> ACPAgentProfile:
    try:
        return validate_agent_profile(payload)
    except ValidationError as e:
        # Match FastAPI's request-validation shape (``detail`` is a list of
        # error objects): ``loc``/``type``/``msg`` (``input`` dropped — see
        # safe_validation_error_detail's docstring for why msg is now safe).
        raise Unprocessable(safe_validation_error_detail(e))
    except Exception:
        # Any other validation failure (e.g. a schema/migration error) is a
        # client error, never a 500. Stay generic — these messages can embed
        # the input.
        raise Unprocessable("Invalid agent profile")


@agent_profiles_router.post(
    "/{name}",
    response_model=AgentProfileMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def save_agent_profile(
    name: ProfileName,
    body: dict[str, Any],
    store: AgentProfileStore = Depends(get_agent_profile_store),
) -> AgentProfileMutationResponse:
    """Save an ``AgentProfile`` under ``name`` (overwriting a namesake).

    The path ``name`` is authoritative — it overrides any ``name`` in the body.
    The profile is secret-free at rest (#4017), so no cipher/encryption is
    involved. Returns 409 if creating a new profile would exceed
    ``MAX_AGENT_PROFILES``.
    """
    profile = _validate_profile_payload({**body, "name": name})

    # The id is server-managed (the active pointer is keyed on it): overwrite
    # keeps the namesake's id and bumps revision; create mints a fresh id,
    # ignoring any client-supplied one. ``save_profile_preserving_identity``
    # holds the store lock across read + mint + save so two concurrent creates
    # of the same new name can't both mint an id and clobber each other.
    try:
        save_profile_preserving_identity(
            store, profile, max_profiles=MAX_AGENT_PROFILES
        )
    except ProfileLimitExceeded:
        raise Conflict(
            f"Agent profile limit reached ({MAX_AGENT_PROFILES}). "
            "Delete a profile before saving a new one."
        )

    logger.info(f"Saved agent profile '{name}'")
    return AgentProfileMutationResponse(
        name=name, message=f"Agent profile '{name}' saved"
    )


@agent_profiles_router.delete(
    "/{name}",
    response_model=AgentProfileMutationResponse,
    responses={409: {"description": "settings.json exists but cannot be read"}},
)
def delete_agent_profile(
    name: ProfileName,
    stores: ServerStores = Depends(get_stores),
) -> AgentProfileMutationResponse:
    """Delete a stored profile (idempotent).

    If the selected profile was deleted, select another saved ACP profile if present.
    """
    store = stores.agent_profiles
    deleted_id = _summary_id_for_name(store, name)

    settings_store = stores.settings
    if deleted_id is not None:
        # Read before deleting so corrupt settings fail the request while the
        # profile still exists, instead of after the deletion already happened.
        settings_store.load_existing()

    store.delete(name)

    settings = settings_store.load_existing() if deleted_id is not None else None
    if settings is not None and settings.active_agent_profile_id == deleted_id:
        cleared = False

        def clear_pointer(s: PersistedSettings) -> PersistedSettings:
            nonlocal cleared
            # Re-check under the settings lock: another request may have moved
            # the pointer since the read above.
            if s.active_agent_profile_id != deleted_id:
                return s
            cleared = True
            s.active_agent_profile_id = None
            return s

        settings_store.update(clear_pointer)
        if cleared:
            logger.info(f"Cleared active pointer for deleted profile '{name}'")
            _ensure_active_profile(stores)

    logger.info(f"Deleted agent profile '{name}'")
    return AgentProfileMutationResponse(
        name=name, message=f"Agent profile '{name}' deleted"
    )


@agent_profiles_router.post(
    "/{name}/rename", response_model=AgentProfileMutationResponse
)
def rename_agent_profile(
    name: ProfileName,
    body: RenameAgentProfileRequest,
    store: AgentProfileStore = Depends(get_agent_profile_store),
) -> AgentProfileMutationResponse:
    """Rename a stored profile atomically.

    The stable ``id`` is preserved, so an active pointer (keyed on ``id``)
    survives the rename untouched. Returns 404 if the source is missing, 409 if
    ``new_name`` is taken.
    """
    try:
        store.rename(name, body.new_name)
    except FileNotFoundError:
        raise NotFound(f"Agent profile '{name}' not found")
    except FileExistsError:
        raise Conflict(f"Agent profile '{body.new_name}' already exists")

    if name == body.new_name:
        message = f"Agent profile '{name}' unchanged (same name)"
    else:
        message = f"Agent profile '{name}' renamed to '{body.new_name}'"
    logger.info(message)
    return AgentProfileMutationResponse(name=body.new_name, message=message)


@agent_profiles_router.post(
    "/{profile_id}/activate", response_model=ActivateAgentProfileResponse
)
def activate_agent_profile(
    profile_id: ProfileId,
    store: AgentProfileStore = Depends(get_agent_profile_store),
    settings_store: FileSettingsStore = Depends(get_settings_store),
) -> ActivateAgentProfileResponse:
    """Activate a profile by its stable ``id`` — pointer only.

    Sets ``active_agent_profile_id`` and nothing else: unlike the LLM
    ``/activate``, this does **not** write ``agent_settings`` (the
    creation-time-only contract). Returns 404 if no stored profile has that id.
    """
    if store.name_for_id(profile_id) is None:
        raise NotFound(f"Agent profile with id '{profile_id}' not found")

    def set_pointer(settings: PersistedSettings) -> PersistedSettings:
        settings.active_agent_profile_id = profile_id
        return settings

    try:
        settings_store.update(set_pointer)
    except (OSError, PermissionError):
        logger.error("Failed to activate agent profile - file I/O error")
        raise OperationFailed("Failed to activate agent profile")
    except RuntimeError as e:
        # A corrupted / mis-keyed settings file is a server-side integrity
        # failure, not a client conflict.
        logger.error(f"Failed to activate agent profile: {e}")
        raise OperationFailed("Failed to activate agent profile")

    logger.info(f"Activated agent profile id '{profile_id}'")
    return ActivateAgentProfileResponse(
        id=profile_id,
        message=f"Agent profile '{profile_id}' activated",
    )


@agent_profiles_router.post(
    "/{name}/materialize",
    response_model=AgentProfileDiagnostics,
    responses={409: {"description": "settings.json exists but cannot be read"}},
)
async def materialize_agent_profile(
    name: ProfileName,
    body: MaterializeAgentProfileRequest | None = None,
    config: Config = Depends(get_config),
    stores: ServerStores = Depends(get_stores),
    cipher: Cipher | None = Depends(get_cipher),
) -> AgentProfileDiagnostics:
    """Preview the launch of a profile; return a diagnostics report.

    Previews the stored profile ``name``, or ``body.profile`` when given (so an
    editor can preview before saving), with the same resolve and finalize as a
    launch, against the runtime this server launches into. Dangling references
    are reported in the body (valid=False) rather than raising — the only error
    statuses are 404 (unknown stored profile), 409 (settings.json exists but
    cannot be read) and 422 (invalid draft).
    resolved_settings is redacted (no raw secrets).
    """
    if body is not None and body.profile is not None:
        profile = _validate_profile_payload({**body.profile, "name": name})
    else:
        store = stores.agent_profiles
        try:
            # Off the event loop: the store lock wait blocks (up to 30 s).
            profile = await run_store(store.load, name)
        except FileNotFoundError:
            raise NotFound(f"Agent profile '{name}' not found")

    settings = await run_store(stores.settings.load_existing) or PersistedSettings()
    if not isinstance(profile, ACPAgentProfile):
        raise Unprocessable("Only ACP agent profiles are supported")
    context = settings.agent_settings.agent_context
    return await asyncio.to_thread(
        lambda: preview_launch(
            profile,
            server_launch_stores(
                settings, stores, cipher, config.registered_marketplaces
            ),
            target_launch_runtime(config),
            load_memory=context is not None and context.load_memory,
        )
    )
