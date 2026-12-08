import pytest

from src.control_plane.engine import ControlPlane
from src.control_plane.store import Store
from tests.control_plane.test_engine import request
from tests.control_plane.test_lifecycle import process_worker


@pytest.mark.parametrize(
    ("behavior", "code", "diagnostic"),
    [
        ("provider_diagnostic", "provider_authentication_failed", "provider_authentication_failed"),
        ("private_diagnostic", "worker_failed", "worker_execution_failed"),
        ("fail_first", "worker_failed", "worker_process_failed"),
    ],
)
async def test_child_failure_is_bounded_and_private(tmp_path, caplog, behavior, code, diagnostic):
    store = Store(str(tmp_path / "queue.sqlite3"))
    plane = ControlPlane(store)
    plane.register(process_worker(tmp_path, behavior))
    job = store.create(request(), retry_safe=False)
    result = await plane.process_one()
    assert result.error_code == code
    assert store.watch(job.id).attempts[0].error_code == code
    assert diagnostic in caplog.text
    assert "private-fixture-marker" not in caplog.text
    assert job.id in caplog.text


def test_child_diagnostic_rejects_unbounded_content_and_symlinks(tmp_path):
    from src.control_plane.process_worker import _child_diagnostic
    from src.control_plane.worker_diagnostic import Diagnostic

    path = tmp_path / "diagnostic"
    path.write_bytes(b"private-fixture-marker" * 10000)
    assert _child_diagnostic(path) is Diagnostic.PROCESS_FAILED
    path.unlink()
    private = tmp_path / "private"
    private.write_text("provider_authentication_failed")
    path.symlink_to(private)
    assert _child_diagnostic(path) is Diagnostic.PROCESS_FAILED


@pytest.mark.parametrize(
    "code",
    [
        "provider_response_incomplete",
        "provider_no_tool_call",
        "provider_multiple_tool_calls",
        "provider_model_mismatch",
    ],
)
def test_provider_reply_diagnostic_keeps_the_existing_product_category(tmp_path, code):
    from src.control_plane.process_worker import _child_diagnostic

    path = tmp_path / "diagnostic"
    path.write_text(code, encoding="ascii")
    diagnostic = _child_diagnostic(path)
    assert diagnostic.value == code
    assert diagnostic.job_error == "malformed_provider_response"
