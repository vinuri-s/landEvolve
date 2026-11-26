"""The controller's naming helpers, checked with stand-in components so no
database is needed."""
from types import SimpleNamespace

from app.controllers.component_controller import ComponentController


def component(name="SpaceComponent", display_name=None, badge=None, tooltip=None):
    return SimpleNamespace(
        name=name, display_name=display_name,
        prerequisite_badge=badge, prerequisite_tooltip=tooltip,
    )


class TestDisplayName:
    def test_uses_the_curated_name_when_set(self):
        assert ComponentController.display_name(
            component(display_name="Erosion & Sediment Transport")
        ) == "Erosion & Sediment Transport"

    def test_falls_back_to_the_readable_class_name(self):
        assert ComponentController.display_name(component("FaultComponent")) == "Fault Component"


class TestPrerequisiteBadge:
    def test_none_when_the_process_has_no_badge(self):
        assert ComponentController.prerequisite_badge(component()) is None

    def test_label_and_tooltip_when_set(self):
        assert ComponentController.prerequisite_badge(
            component(badge="Required", tooltip="Needed by erosion")
        ) == ("Required", "Needed by erosion")

    def test_missing_tooltip_becomes_empty_text(self):
        assert ComponentController.prerequisite_badge(component(badge="Required")) == ("Required", "")
