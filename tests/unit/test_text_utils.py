import pytest

from app.core.text_utils import humanize_pascal_case


@pytest.mark.parametrize("name, expected", [
    ("VegetationComponent", "Vegetation Component"),
    ("Space", "Space"),
    ("FlowAccumulatorComponent", "Flow Accumulator Component"),
    ("", ""),
])
def test_humanize_pascal_case(name, expected):
    assert humanize_pascal_case(name) == expected
