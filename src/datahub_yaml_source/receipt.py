"""The Receipt: what a server holds of the aspects it was sent, one verdict each (ADR-0010 §6)."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from datahub_yaml_source.catalog import Catalog
from datahub_yaml_source.read_back import ASPECT_MISSING, expect


class Verdict(StrEnum):
    CONFIRMED = "confirmed"  # Read back, contains everything that was sent.
    ALTERED = "altered"  # Read back, but a value is missing or different.
    MISSING = "missing"  # Not readable when the timeout ran out.


@dataclass(frozen=True)
class CheckedAspect:
    urn: str
    name: str
    verdict: Verdict
    differences: list[str]
    """Where the aspect was altered, with the path of each value."""


@dataclass(frozen=True)
class Receipt:
    aspects: list[CheckedAspect]
    not_checked: list[str]
    """What was sent but isn't read back. It has no verdict."""
    skipped: list[str] = field(default_factory=list)
    """What wasn't sent, because the server is too old for it. It has no verdict either."""

    def count(self, verdict: Verdict) -> int:
        return sum(aspect.verdict == verdict for aspect in self.aspects)

    @property
    def all_confirmed(self) -> bool:
        return self.count(Verdict.CONFIRMED) == len(self.aspects)


def issue_receipt(catalog: Catalog, mcps: Iterable[Any], timeout: float) -> Receipt:
    """Read back every aspect of `mcps`, and again those not confirmed yet, until all are or
    `timeout` seconds run out. Raises what a failed read raises: there is no receipt then."""
    expected = expect(mcps)
    outcome = catalog.read_until_confirmed(expected.labels, timeout)
    if outcome.error is None and outcome.unconfirmed and outcome.seconds > timeout:
        # Reading them all once took longer than the timeout: the first ones have had no
        # second chance.
        outcome = catalog.read_until_confirmed(outcome.unconfirmed, timeout=0)
    if outcome.error is not None:
        raise outcome.error
    aspects = []
    for expectation, name in expected.labels.items():
        differences = outcome.unconfirmed.get(expectation, [])
        if differences == [ASPECT_MISSING]:
            verdict, differences = Verdict.MISSING, []
        else:
            verdict = Verdict.ALTERED if differences else Verdict.CONFIRMED
        aspects.append(CheckedAspect(expectation.urn, name, verdict, differences))
    return Receipt(
        aspects,
        [
            f"{urn} {name}: {count} other event{'s' if count > 1 else ''}"
            for (urn, name), count in sorted(expected.other_events.items())
        ],
    )
