"""Email hygiene, syntax, disposable-domain validation, and pluggable MX/SMTP verifier."""

from __future__ import annotations

import re
from typing import Awaitable, Callable, Protocol, runtime_checkable

from .models import VerificationStatus

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")

DEFAULT_DISPOSABLE_DOMAINS: frozenset[str] = frozenset(
    {
        "mailinator.com",
        "guerrillamail.com",
        "10minutemail.com",
        "tempmail.com",
        "throwaway.email",
        "yopmail.com",
        "sharklasers.com",
    }
)

DEFAULT_ROLE_PREFIXES: frozenset[str] = frozenset(
    {
        "info",
        "support",
        "sales",
        "admin",
        "noreply",
        "no-reply",
        "contact",
        "help",
        "billing",
    }
)


@runtime_checkable
class EmailVerifier(Protocol):
    """Protocol for verifying candidate email addresses."""

    async def verify(self, email: str) -> VerificationStatus:
        ...


class HygieneEmailVerifier:
    """Offline-safe email hygiene validator with optional pluggable MX/SMTP probe hook."""

    def __init__(
        self,
        disposable_domains: frozenset[str] = DEFAULT_DISPOSABLE_DOMAINS,
        role_prefixes: frozenset[str] = DEFAULT_ROLE_PREFIXES,
        reject_role_based: bool = True,
        mx_smtp_probe: Callable[[str], Awaitable[bool]] | None = None,
    ) -> None:
        self.disposable_domains = disposable_domains
        self.role_prefixes = role_prefixes
        self.reject_role_based = reject_role_based
        self._mx_smtp_probe = mx_smtp_probe

    async def verify(self, email: str) -> VerificationStatus:
        candidate = email.strip().lower()
        if not _EMAIL_RE.match(candidate):
            return VerificationStatus.INVALID_SYNTAX

        local_part, domain = candidate.split("@", 1)
        if domain in self.disposable_domains:
            return VerificationStatus.DISPOSABLE

        if self.reject_role_based and local_part in self.role_prefixes:
            return VerificationStatus.ROLE_BASED

        if self._mx_smtp_probe is not None:
            deliverable = await self._mx_smtp_probe(candidate)
            return VerificationStatus.VALID if deliverable else VerificationStatus.RISKY

        return VerificationStatus.VALID
