"""Exercise the proposed broker-side namespace boundary with local sockets only."""

from unittest.mock import patch

import pytest

from scripts import offline_broker_boundary
from src.control_plane.isolated_team import detector_sandbox_available


@pytest.fixture
def linux_sandbox():
    if not detector_sandbox_available():
        pytest.skip("Linux broker namespace unavailable")


def test_confined_broker_has_only_the_fixed_unix_fixture(linux_sandbox):
    result = offline_broker_boundary.probe()
    assert result["baseline_ip_hits"] == 4
    assert result["confined_ip_hits"] == 0
    assert result["unix_hits"] == 1
    assert result["tls_identity_verified"] is True
    assert result["different_network_namespace"] is True
    assert result["different_user_namespace"] is True
    assert result["host_uid_from_unix_peer"] == result["launcher_uid"]


def test_shared_network_namespace_fails_with_observed_endpoint_hits(linux_sandbox):
    sandbox = offline_broker_boundary.detector_sandbox_command()
    with patch.object(
        offline_broker_boundary, "detector_sandbox_command", return_value=[*sandbox, "--share-net"]
    ):
        with pytest.raises(RuntimeError, match=r"confined_ip_hits:4"):
            offline_broker_boundary.probe()


@pytest.mark.parametrize("certificate_case", ["wrong_host", "untrusted"])
def test_bad_tls_identity_cannot_receive_application_bytes(linux_sandbox, certificate_case):
    with patch.object(offline_broker_boundary, "_certificate_case", new=certificate_case):
        with pytest.raises(RuntimeError, match=r"^fixture_tls_rejected:0$"):
            offline_broker_boundary.probe()
