"""Profile-scoped wording for renderer-owned prompt blocks; no transcript-wide rewriting."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache, wraps
from hashlib import sha256
import logging
import re

from agent.cloud_prompt_zh import BOUNDARY_ZH, REVIEWED, WORDING, WORKSPACE_HEADER_ZH

logger = logging.getLogger(__name__)
_FIELDS = re.compile(r"\{([a-z_]+)\}")
_STRUCTURAL_KEYS = {"runtime.boundary", "coding.workspace_heading"}

# Existing operator-written templates may have used the preview's field shapes.
# Removed guidance fields expand to empty; payload-bearing fields still have to match.
_PREVIEW_FIELDS = {
    "memory.notes": {"skill_route", "profile_note"},
    "memory.profile_only": set(),
    "skills.interactive": {"basic_tools", "self_help", "manage"},
}


def _matches_fields(key, value):
    fields = set(_FIELDS.findall(value))
    return fields == set(_FIELDS.findall(WORDING[key])) or fields == _PREVIEW_FIELDS.get(key)



@dataclass(frozen=True)
class PromptReplacements:
    preset: bool = False
    originals: frozenset[str] = frozenset()
    custom: tuple[tuple[str, str], ...] = ()


ORIGINAL = PromptReplacements()
_current = ContextVar("hermes_prompt_replacements", default=ORIGINAL)


def from_config(section) -> PromptReplacements:
    """Read agent.prompt_replacements. Invalid overrides keep the upstream block."""
    if not isinstance(section, dict):
        return ORIGINAL
    preset = section.get("preset") == "cloud-zh"
    disabled, custom = set(), []
    overrides = section.get("overrides")
    for key, value in (overrides.items() if isinstance(overrides, dict) else ()):
        if key not in WORDING and key not in _STRUCTURAL_KEYS:
            logger.warning("Ignoring an unknown agent.prompt_replacements override")
            continue
        if value is None:
            disabled.add(key)
        elif (key not in _STRUCTURAL_KEYS and isinstance(value, str) and value.strip()
              and _matches_fields(key, value)):
            custom.append((key, value))
        else:
            disabled.add(key)
            logger.warning("Invalid prompt override for %s; using the upstream block", key)
    return PromptReplacements(preset, frozenset(disabled), tuple(sorted(custom)))


def from_active_profile() -> PromptReplacements:
    from hermes_cli.config import load_config_readonly
    try:
        agent_config = load_config_readonly().get("agent")
        return from_config(agent_config.get("prompt_replacements") if isinstance(agent_config, dict) else None)
    except Exception as exc:
        logger.warning("Cannot read prompt replacements (%s); using upstream wording", type(exc).__name__)
        return ORIGINAL


def for_agent(agent) -> PromptReplacements:
    value = getattr(agent, "_prompt_replacements", None)
    return value if isinstance(value, PromptReplacements) else ORIGINAL


@contextmanager
def scope(settings):
    token = _current.set(settings)
    try:
        yield
    finally:
        _current.reset(token)


def scoped_to_agent(render):
    @wraps(render)
    def scoped(agent, *args, **kwargs):
        with scope(for_agent(agent)):
            return render(agent, *args, **kwargs)
    return scoped


def current() -> PromptReplacements:
    """Also partitions the shared rendered skills cache."""
    return _current.get()


def source_digest(source: str) -> str:
    """Fingerprint the English literal or named template, never a rendered user value."""
    return sha256(source.encode("utf-8")).hexdigest()


@lru_cache(maxsize=128)
def _warn_once(key: str) -> None:
    logger.warning("cloud-zh: unreviewed prompt %s, using upstream wording until reviewed", key)


def _approved(key: str, source: str) -> bool:
    if source_digest(source) in REVIEWED.get(key, ()):
        return True
    _warn_once(key)
    return False


def _template(key, original):
    settings = current()
    if key in settings.originals:
        return None
    if settings.custom:
        for name, value in settings.custom:
            if name == key:
                return value
    if settings.preset and _approved(key, original):
        return WORDING.get(key)
    return None


def render(key, original, **fields):
    # A localization may replace an upstream block, never create one at an empty slot.
    if not original:
        return original
    selected = _template(key, original)
    if selected is None:
        return original
    # Only fixed, named fields in the template are expanded. A user-provided field
    # value is inserted once, verbatim, even if it contains braces or another field.
    return _expand(selected, fields)


def _expand(template, fields):
    return _FIELDS.sub(lambda m: fields.get(m[1], m[0]), template)


def render_template(key, original, **fields):
    """Check the untranslated template before interpolating payloads, including on fallback."""
    if not original:
        return original
    return _expand(_template(key, original) or original, fields)


def runtime_boundary(heading, end):
    settings = current()
    key = "runtime.boundary"
    if settings.preset and key not in settings.originals and heading and end and _approved(key, heading + "\n" + end):
        return BOUNDARY_ZH
    return heading, end


def workspace_heading(original):
    settings = current()
    key = "coding.workspace_heading"
    if settings.preset and key not in settings.originals and original and _approved(key, original):
        return WORKSPACE_HEADER_ZH
    return original
