"""Resolve the software assigned through client group membership."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SoftwareRule:
	client_group: str
	delivery: Literal["automatic", "kiosk"]
	target_type: Literal["product", "product_group"]
	target_id: str


def resolve_assignments(
	client_groups: Iterable[str],
	rules: Iterable[SoftwareRule],
	product_groups: Mapping[str, Iterable[str]],
) -> dict[str, dict[str, set[str]]]:
	"""Resolve each product and retain all source groups for both delivery methods."""
	# opsi returns group ids in lower case, rules keep the spelling of the WebGUI: compare case-insensitively
	memberships = {group.lower() for group in client_groups}
	assignments: dict[str, dict[str, set[str]]] = {"automatic": {}, "kiosk": {}}
	for rule in rules:
		if rule.client_group.lower() not in memberships:
			continue
		products = (rule.target_id,) if rule.target_type == "product" else product_groups.get(rule.target_id, ())
		for product in products:
			assignments[rule.delivery].setdefault(product, set()).add(rule.client_group)
	return assignments


def needs_setup(
	installation_status: str | None,
	action_request: str | None,
	installed_version: tuple[str, str] | None,
	depot_version: tuple[str, str] | None,
) -> bool:
	"""Preserve existing requests and require the product on the assigned depot."""
	return depot_version is not None and action_request in (None, "", "none") and (
		installation_status != "installed" or installed_version != depot_version
	)
