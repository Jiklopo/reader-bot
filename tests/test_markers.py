from typing import cast

import pytest


def test_live_marker_is_registered(request: pytest.FixtureRequest) -> None:
    markers = cast(list[str], request.config.getini("markers"))
    assert any(marker.split(":")[0].strip() == "live" for marker in markers)


def test_live_tests_are_deselected_by_default(request: pytest.FixtureRequest) -> None:
    markexpr = str(request.config.getoption("markexpr"))
    assert "not live" in markexpr
