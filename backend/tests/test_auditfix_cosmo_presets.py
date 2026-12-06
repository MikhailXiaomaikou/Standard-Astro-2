"""Audit fix C10: ``get_cosmology`` must not silently return planck18 for an
unknown name.

``get_cosmology("riess22")`` (the preset is called ``riess22_shoes``) used to
log one line and return the Planck 2018 cosmology, so distances computed "with
the SH0ES cosmology" were Planck distances.
"""
from __future__ import annotations

import pytest

from app.services import cosmology
from app.services.cosmology import PRESETS, get_cosmology, list_presets


@pytest.mark.parametrize("name", ["riess22", "plank18", "shoes", "planck2018", "LCDM"])
def test_unknown_cosmology_name_raises_and_lists_the_valid_presets(name) -> None:
    with pytest.raises(ValueError) as excinfo:
        get_cosmology(name)
    message = str(excinfo.value)
    assert repr(name) in message
    for preset in list_presets():
        assert preset in message


def test_malformed_flat_lcdm_spec_raises_instead_of_using_default_values() -> None:
    with pytest.raises(ValueError, match="malformed cosmology spec"):
        get_cosmology("FlatLambdaCDM_Hseventy_Om0p3")


def test_every_preset_and_supported_alias_still_resolves() -> None:
    for name, preset in PRESETS.items():
        cosmo = get_cosmology(name)
        assert cosmo.H0.value == pytest.approx(preset["H0"])
        if preset["Om0"] is not None:  # H0-only anchors carry no Om0 of their own
            assert cosmo.Om0 == pytest.approx(preset["Om0"])
    # The preset the unknown name was presumably aiming for (Riess et al. 2022,
    # ApJL 934, L7: H0 = 73.04 km/s/Mpc; value read from the registry preset).
    assert get_cosmology("riess22_shoes").H0.value == pytest.approx(PRESETS["riess22_shoes"]["H0"])
    assert get_cosmology("riess22_shoes").H0.value != pytest.approx(PRESETS["planck18"]["H0"])
    for alias in ("Planck15", "WMAP9", "WMAP7", "WMAP5"):
        assert get_cosmology(alias).H0.value > 0
    spec = get_cosmology("FlatLambdaCDM_H73p8_Om0p295")
    assert spec.H0.value == pytest.approx(73.8) and spec.Om0 == pytest.approx(0.295)


def test_default_and_legacy_planck18_route_to_the_cited_cmb_only_preset(monkeypatch) -> None:
    monkeypatch.delenv("ASTRO_COSMOLOGY", raising=False)
    planck = PRESETS["planck18"]
    for name in (None, "planck18", "Planck18", "  planck18  "):
        cosmo = get_cosmology(name)
        assert cosmo.H0.value == pytest.approx(planck["H0"])
        assert cosmo.Om0 == pytest.approx(planck["Om0"])
    # Named regression (CLAUDE.md): astropy's built-in Planck18 is a different
    # fit column, so the preset must never alias it.
    assert cosmology.PRESETS["planck18"]["astropy_alias"] is None
