"""Fingerprint the *official image's* prompts whose behavioral rules changed in v0.23.5."""
from hashlib import sha256
import json
import os
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


# Captured from nousresearch/hermes-agent:v0.23.5. These values fingerprint
# rendered inputs, so harmless source formatting or comments don't trigger a review.
REVIEWED = {
    "identity and help": "d21ae0fcc1350de7b86a464ce9b360a734eadc09b42f18d6ed0192c122a49c41",
    "memory": "806546ea7d85e55cf15468599079ca80e9918282de1537d216b0d14e3e1f2862",
    "session search": "a765feedacd0b0087dac5ab4b5fe24be8b3231f05c09b106026627824c633ca9",
    "skills": "4054683f59ba97b1a00dee83f005a66fc343a5a9a3e67b619844db183f7e68c0"
}


def source_groups():
    from agent import prompt_builder as pb, system_prompt as sp

    memory = [
        pb.build_memory_guidance(notes, profile, skill_manage_available=write_skills)
        for notes in (False, True) for profile in (False, True) for write_skills in (False, True)
    ]
    history = [
        sp._tool_guidance_block(SimpleNamespace(valid_tool_names=names, _kanban_worker_guidance="")) or ""
        for names in (set(), {"session_search"}, {"tool_search", "tool_call"})
    ]
    skills = [pb.SKILLS_GUIDANCE]
    entries = {"example": [("example", "Example skill")]}
    for oneshot in (False, True):
        with patch("agent.oneshot_footprint.is_single_query_session", return_value=oneshot):
            for tools in ({"skill_view"}, {"skill_view", "skill_manage", "web_search", "terminal"}):
                skills.append(pb._render_skills_index(entries, None, tools))
    return {
        "identity and help": [pb.DEFAULT_AGENT_IDENTITY, pb.HERMES_AGENT_HELP_GUIDANCE, pb.HERMES_AGENT_HELP_GUIDANCE_NO_SKILLS],
        "memory": memory,
        "session search": history,
        "skills": skills,
    }


def main():
    sys.path.insert(0, "/opt/hermes")
    with TemporaryDirectory() as home:
        os.environ["HERMES_HOME"] = home
        digests = {
            name: sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()
            for name, values in source_groups().items()
        }
    changed = [name for name, digest in digests.items() if REVIEWED.get(name) != digest]
    if changed:
        raise SystemExit("Review the cloud translations for changed upstream prompts: " + ", ".join(changed)
                         + "\nRendered source fingerprints: " + json.dumps(digests, indent=2))
    print("Reviewed upstream identity, help, memory, session-search and skills prompts match.")


if __name__ == "__main__":
    main()
