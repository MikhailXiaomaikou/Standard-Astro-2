"""Audit finding T7: the worker image digest gate does not depend on ENV.

A configured ``DOCKER_IMAGE_DIGEST`` is enforced at enrollment in every
environment; production additionally refuses to run without one. The digest is
still self-reported by the worker (no attestation), which these tests do not
and cannot change. Lease-time enforcement outside production is covered by
``test_worker_protocol.test_v2_builtin_task_rejects_unconfigured_self_reported_image``.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api import worker_control
from app.api.worker_control import EnrollNodeRequest
from app.config import settings
from app.services.registered_workflows import UNION3_REPRODUCTION_WORKFLOW_ID
from app.services.worker_contract import LEGACY_WORKER_PROTOCOL_VERSION
from app.services.workflow_registry_v2 import worker_image_digest_is_approved

_APPROVED = "sha256:" + "1" * 64
_OBSERVED = "sha256:" + "2" * 64


def _request(protocol_version: str, image_digest: str) -> EnrollNodeRequest:
    if protocol_version == LEGACY_WORKER_PROTOCOL_VERSION:
        capabilities = {"workflows": [UNION3_REPRODUCTION_WORKFLOW_ID], "concurrency": 1}
    else:
        capabilities = {
            "entrypoints": worker_control.list_static_worker_entrypoint_capabilities(
                worker_image_digest=image_digest
            ),
            "concurrency": 1,
        }
    return EnrollNodeRequest(
        enrollment_code="x" * 32,
        name="Development node",
        public_key="x" * 40,
        protocol_version=protocol_version,
        capabilities=capabilities,
        release_manifest={"git_commit": "a" * 40, "image_digest": image_digest},
    )


@pytest.mark.parametrize(
    "protocol_version",
    [LEGACY_WORKER_PROTOCOL_VERSION, worker_control.WORKER_PROTOCOL_VERSION],
)
@pytest.mark.parametrize("environment", ["dev", "development", "staging"])
async def test_configured_digest_is_enforced_at_enrollment_outside_production(
    monkeypatch, protocol_version, environment,
):
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setattr(settings, "local_science_worker_enabled", True)
    monkeypatch.setattr(settings, "docker_image_digest", _APPROVED)

    with pytest.raises(HTTPException) as refused:
        await worker_control.enroll_node(_request(protocol_version, _OBSERVED), db=object())

    assert refused.value.status_code == 422
    assert refused.value.detail == "worker_image_digest_mismatch"


def test_only_the_pinned_builtin_digest_is_approved():
    assert worker_image_digest_is_approved(_APPROVED, builtin_worker_image_digest=_APPROVED)
    assert not worker_image_digest_is_approved(_OBSERVED, builtin_worker_image_digest=_APPROVED)
    assert not worker_image_digest_is_approved("unknown", builtin_worker_image_digest=_APPROVED)
