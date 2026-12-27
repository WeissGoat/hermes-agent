"""Compact copies for interactive local receivers. Original receipts stay in the producer FIFO."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

logger = logging.getLogger(__name__)


def distinct_producers(items, identity):
    """A retry can already be in the same uncommitted batch as its first delivery.

    Keep every legacy item without a stable identity. The caller still settles ALL waiters.
    """
    seen = set()
    kept = []
    for item in items:
        key = identity(item)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        kept.append(item)
    return kept


def _save(home: Path, text: str) -> Path:
    # Write the complete, already redacted notice before showing its short version.
    path = home / "cache" / "completion-notices"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = text.encode("utf-8")
    target = path / (hashlib.sha256(data).hexdigest() + ".txt")
    with NamedTemporaryFile(dir=path, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return target


def _brief(text: str, event: dict) -> str:
    kind = event["type"]
    if kind == "async_delegation":
        ids = list(dict.fromkeys(re.findall(r"\[ASYNC DELEGATION [^\]\n]*? — ([^\]\n]+)\]", text)))
        # A result may contain useful failure details even in a successful batch.
        failures = [
            line
            for line in text.splitlines()
            if re.search(
                r"failed|error\b|interrupted|incomplete|terminated|truncated|失败|异常|中断",
                line,
                re.IGNORECASE,
            )
        ]
        if failures:
            return text[:115] + "\n" + "\n".join(line[:125] for line in failures[:3])
        return text[:105] + ("\n" + ", ".join(ids)[:160] if len(ids) > 1 else "") + "\n" + text[-230:]
    if text.startswith("[IMPORTANT: ") and "background processes completed for this session." in text[:96]:
        # Keep each producer and exit status, including failures in the middle.
        lines = re.split(r"\n(?=- [^\n]+: exit_code=)", text)
        return "\n".join([lines[0].splitlines()[0], *(item[:190] for item in lines[1:])])
    split = "\nOutput since last heartbeat:\n" if kind == "heartbeat" else "\nOutput:\n"
    header, sep, body = text.partition(split)
    if not sep:
        return text
    prefix = header.split("\nCommand:", 1)[0]
    return prefix[:220] + sep + (body if len(body) <= 320 else "… " + body[-320:])


def local_notice(home: Path, event: dict, text: str) -> str:
    """Fail open on an unavailable archive. A shortened notice never replaces a missing original."""
    if event.get("type") not in {"completion", "heartbeat", "async_delegation"}:
        return text
    if len(text) <= 520 and "\nCommand:" not in text:
        return text
    brief = _brief(text, event)
    if len(brief) >= len(text):
        return text
    if event["type"] == "heartbeat":
        # Output is already retained in the admission tick and process log. Avoid a file per tick.
        return brief
    reference = home / "cache" / "completion-notices" / ("0" * 64 + ".txt")
    if len(f"{brief}\n[Full notice: {reference}]") >= len(text):
        return text
    try:
        archive = _save(home, text)
    except (OSError, UnicodeError):
        logger.warning("Could not save local completion. Delivering the original notice.")
        return text
    return f"{brief}\n[Full notice: {archive}]"
