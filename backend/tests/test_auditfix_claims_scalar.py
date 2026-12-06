"""Audit A8: a scalar receipt must not hand a model-supplied number back.

``verify_scalar_derivation`` outputs are re-admitted after the structural
anti-echo so that a propagated uncertainty equal to an input uncertainty
stays quotable.  The re-admission was unconditional, so an identity
calculation ("5.3 × 1", "5.3 − 0") returned the model's own number as a
"verified derived value" that then supported a significance, a redshift or
an age.  Genuine derived outputs must stay claimable.
"""
from __future__ import annotations

import pytest

from app.services import claim_validator as cv
from app.services.claim_validator import validate_claims


def _receipt(quantities: list[dict], derived: dict, *, operation: str) -> list[dict]:
    return [
        {
            "tool": "verify_scalar_derivation",
            "input": {"operation": operation, "quantities": quantities},
            "result": {
                "success": True,
                "calculation_status": "verified_deterministic",
                "source_status": "user_supplied_unverified",
                "claim_scopes": {"derived_numeric": True, "source_measurement": False},
                "result": derived,
            },
        }
    ]


_PRODUCT_IDENTITY = _receipt(
    [{"value": 5.3, "standard_uncertainty": 0.0}, {"value": 1.0, "standard_uncertainty": 0.0}],
    {"value": 5.3, "standard_uncertainty": 0.0},
    operation="product",
)
_DIFFERENCE_IDENTITY = _receipt(
    [{"value": 5.3, "standard_uncertainty": 1.0}, {"value": 0.0, "standard_uncertainty": 0.0}],
    {"value": 5.3, "standard_uncertainty": 1.0, "standardized_difference_abs": 5.3},
    operation="difference",
)
_UNCERTAINTY_SMUGGLE = _receipt(
    [{"value": 0.0, "standard_uncertainty": 5.3}, {"value": 0.0, "standard_uncertainty": 0.0}],
    {"value": 0.0, "standard_uncertainty": 5.3, "standardized_difference_abs": 0.0},
    operation="difference",
)
_GENUINE_DIFFERENCE = _receipt(
    [{"value": 67.6, "standard_uncertainty": 1.2}, {"value": 73.0, "standard_uncertainty": 0.0}],
    {"value": -5.4, "standard_uncertainty": 1.2, "standardized_difference_abs": 4.5},
    operation="difference",
)

_LAUNDERED_REPLIES = [
    "The two measurements are in 5.3σ tension.",
    "The two measurements are in 5.3 sigma tension.",
    "The redshift is z = 5.3.",
    "The inferred age = 5.3 Gyr.",
]


@pytest.mark.parametrize("reply", _LAUNDERED_REPLIES)
@pytest.mark.parametrize(
    "turn",
    [_PRODUCT_IDENTITY, _DIFFERENCE_IDENTITY, _UNCERTAINTY_SMUGGLE],
    ids=["product_identity", "difference_identity", "uncertainty_smuggle"],
)
def test_identity_receipt_cannot_ground_the_models_own_number(turn, reply):
    result = validate_claims(reply, turn)
    assert result.claims
    assert not result.ok
    assert all(claim.value == pytest.approx(5.3) for claim in result.uncited)


def test_identity_outputs_are_not_readmitted():
    assert 5.3 not in cv._verified_scalar_derived_numbers(_PRODUCT_IDENTITY)
    assert 5.3 not in cv._verified_scalar_derived_numbers(_DIFFERENCE_IDENTITY)
    assert 5.3 not in cv._verified_scalar_derived_numbers(_UNCERTAINTY_SMUGGLE)
    assert cv._verified_scalar_echoed_uncertainties(_UNCERTAINTY_SMUGGLE) == {5.3}


def test_genuine_derived_outputs_are_still_readmitted():
    assert cv._verified_scalar_derived_numbers(_GENUINE_DIFFERENCE) == {-5.4, 4.5}
    assert cv._verified_scalar_echoed_uncertainties(_GENUINE_DIFFERENCE) == {1.2}


@pytest.mark.parametrize(
    "reply",
    [
        "The controlled difference is -5.4 ± 1.2 km/s/Mpc.",
        "The controlled difference is -5.4 km/s/Mpc with a standard uncertainty of 1.2 km/s/Mpc.",
        "The absolute standardized difference is 4.5 sigma.",
    ],
)
def test_genuine_difference_receipt_still_supports_the_reply(reply):
    result = validate_claims(reply, _GENUINE_DIFFERENCE)
    assert result.ok, [(claim.label, claim.value) for claim in result.uncited]


@pytest.mark.parametrize(
    "reply",
    [
        "The two measurements are in 1.2σ tension.",
        "The redshift is z = 1.2.",
        "The central value is 1.2 ± 0.1 km/s/Mpc.",
    ],
)
def test_echoed_propagated_uncertainty_supports_only_an_uncertainty(reply):
    # 1.2 is the propagated uncertainty and equals an input uncertainty: it
    # may be quoted as that uncertainty, never as another kind of quantity.
    result = validate_claims(reply, _GENUINE_DIFFERENCE)
    assert not result.ok
    assert any(claim.value == pytest.approx(1.2) for claim in result.uncited)
