"""Regression tests for software group resolution and setup decisions."""

import importlib.util
import sys
from pathlib import Path

# The resolver has no opsiconfd dependency and can also run outside the addon container.
spec = importlib.util.spec_from_file_location(
	"webgui_assignment_resolver", Path(__file__).parents[1] / "webgui/python/software_assignments.py"
)
assert spec and spec.loader
resolver = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = resolver
spec.loader.exec_module(resolver)


def test_resolution_retains_all_sources_and_delivery_modes():
	rules = [
		resolver.SoftwareRule("alle", "automatic", "product_group", "pre-installed"),
		resolver.SoftwareRule("pilot", "automatic", "product", "firefox"),
		resolver.SoftwareRule("pilot", "kiosk", "product_group", "software-catalog"),
		resolver.SoftwareRule("other", "automatic", "product", "unrelated"),
	]
	assert resolver.resolve_assignments(
		["alle", "pilot"], rules, {"pre-installed": ["firefox", "7zip"], "software-catalog": ["firefox", "draw"]}
	) == {
		"automatic": {"firefox": {"alle", "pilot"}, "7zip": {"alle"}},
		"kiosk": {"firefox": {"pilot"}, "draw": {"pilot"}},
	}


def test_setup_preserves_existing_requests_and_checks_both_versions():
	assert resolver.needs_setup(None, None, None, ("1", "1"))
	assert resolver.needs_setup("installed", "none", ("1", "1"), ("1", "2"))
	assert not resolver.needs_setup("installed", "none", ("1", "1"), ("1", "1"))
	assert not resolver.needs_setup("installed", "uninstall", ("1", "1"), ("2", "1"))
	assert not resolver.needs_setup(None, None, None, None)


def test_resolution_ignores_case_of_group_names():
	# opsi returns group ids in lower case ("all"), the WebGUI stores rules as displayed ("All")
	rules = [resolver.SoftwareRule("All", "automatic", "product_group", "pre-installed")]
	assert resolver.resolve_assignments(["all"], rules, {"pre-installed": ["7zip"]}) == {
		"automatic": {"7zip": {"All"}},
		"kiosk": {},
	}
