"""B11.3 regression: local concurrency guards and upload-name safety."""

from __future__ import annotations

import pytest

from finagentos.api.errors import ConflictError, ForbiddenError
from finagentos.api.security import OperationGuard, safe_upload_name


def test_one_write_per_workspace_is_enforced() -> None:
    guard = OperationGuard()
    with guard.workspace("alpha", "compute"):
        with pytest.raises(ConflictError) as caught, guard.workspace("alpha", "recompute"):
            pass
        assert caught.value.code == "E_OPERATION_IN_PROGRESS"
        # A different workspace is independent.
        with guard.workspace("beta", "compute"):
            pass


def test_agent_runs_are_serialised() -> None:
    guard = OperationGuard(max_agents=1)
    with guard.agent():
        with pytest.raises(ConflictError) as caught, guard.agent():
            pass
        assert caught.value.code == "E_AGENT_BUSY"


def test_export_concurrency_is_bounded() -> None:
    guard = OperationGuard(max_exports=2)
    with guard.export(), guard.export():
        with pytest.raises(ConflictError) as caught, guard.export():
            pass
        assert caught.value.code == "E_EXPORT_BUSY"


@pytest.mark.parametrize(
    "name",
    ["../../evil.csv", "..\\..\\evil.csv", "C:/Users/x/evil.csv", "bad\x00.csv"],
)
def test_unsafe_upload_names_are_refused(name: str) -> None:
    # Path components are stripped; a stripped name is still only accepted when
    # it is a plain .csv/.xlsx basename. A NUL character is always refused.
    try:
        cleaned = safe_upload_name(name)
    except ForbiddenError as error:
        assert error.code == "E_UNSAFE_FILENAME"
        return
    assert "/" not in cleaned and "\\" not in cleaned
    assert cleaned.lower().endswith((".csv", ".xlsx"))


def test_unsupported_extension_is_refused() -> None:
    with pytest.raises(ForbiddenError) as caught:
        safe_upload_name("report.exe")
    assert caught.value.code == "E_UNSUPPORTED_UPLOAD"
