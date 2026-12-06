"""A named cosmology is never silently replaced by default values.

Three analysis helpers resolved ``cosmology=<name>`` through ``get_preset``
and, for the legacy Astropy aliases and ``FlatLambdaCDM_H<H0>_Om<Om0>`` specs
(whose preset entry carries no numbers), fell back to the Planck 2018 values.
``compute_luminosity_distance(1, cosmology="WMAP9")`` therefore returned the
Planck 2018 distance under the WMAP9 name. The spec parser likewise filled a
missing or misspelt token with 67.4 / 0.315, and an invalid
``ASTRO_COSMOLOGY`` fell back to planck18 with only a log line.

Expected values are computed from ``get_cosmology`` (Astropy's own Planck15 /
WMAP9 realisations and the spec's stated H0/Om0), not typed in.
"""
from __future__ import annotations

import astropy.units as u
import pytest

from app.services import astro_analysis
from app.services.cosmology import (
    default_cosmology_name,
    get_cosmology,
    get_preset,
    parse_flat_lcdm_spec,
)

LEGACY_NAMES = ("Planck15", "WMAP9", "WMAP7", "WMAP5", "FlatLambdaCDM_H73p8_Om0p295")


@pytest.mark.parametrize("name", LEGACY_NAMES)
def test_luminosity_distance_uses_the_named_cosmology(name) -> None:
    expected = get_cosmology(name).luminosity_distance(1.0).to(u.Mpc).value
    planck = float(astro_analysis.compute_luminosity_distance(1.0, cosmology="planck18"))

    got = float(astro_analysis.compute_luminosity_distance(1.0, cosmology=name))

    assert got == pytest.approx(expected, rel=1e-9)
    assert got != pytest.approx(planck, rel=1e-4)


@pytest.mark.parametrize("name", LEGACY_NAMES)
def test_cosmological_quantities_use_the_named_cosmology(name) -> None:
    cosmo = get_cosmology(name)

    out = astro_analysis.cosmological_calculator(1.0, cosmology=name)

    assert float(out["luminosity_distance_mpc"]) == pytest.approx(
        cosmo.luminosity_distance(1.0).to(u.Mpc).value, rel=1e-9
    )
    assert float(out["age_at_redshift_gyr"]) == pytest.approx(
        cosmo.age(1.0).to(u.Gyr).value, rel=1e-9
    )


@pytest.mark.parametrize("name", LEGACY_NAMES)
def test_age_to_redshift_uses_the_named_cosmology(name) -> None:
    cosmo = get_cosmology(name)
    age = float(cosmo.age(1.0).to(u.Gyr).value)

    assert float(astro_analysis.redshift_at_age(age, cosmology=name)) == pytest.approx(1.0, abs=1e-5)


def test_curated_presets_keep_their_own_numbers() -> None:
    # H0-only anchors keep their H0 and take the Planck 2018 Om0 as the
    # documented background assumption; nothing changes for them.
    h0, om0, named = astro_analysis._named_background("riess22_shoes")
    assert named is None
    assert h0 == pytest.approx(get_preset("riess22_shoes")["H0"])
    assert om0 == pytest.approx(get_preset("planck18")["Om0"])


@pytest.mark.parametrize(
    "spec",
    [
        "FlatLambdaCDM",
        "FlatLambdaCDMfoo",
        "FlatLambdaCDM_H70",
        "FlatLambdaCDM_Om0p3",
        "FlatLambdaCDM_h70_om0p3",
        "FlatLambdaCDM_70_0p3",
        "FlatLambdaCDM_H-70_Om0p3",
        "FlatLambdaCDM_H70_Om5",
        "FlatLambdaCDM_H0p7_Om0p3",
        "FlatLambdaCDM_H70_Om0p3_extra",
    ],
)
def test_partial_or_misspelt_spec_is_refused_everywhere(spec) -> None:
    for resolve in (get_cosmology, get_preset, parse_flat_lcdm_spec):
        with pytest.raises(ValueError, match="malformed cosmology spec"):
            resolve(spec)
    with pytest.raises(ValueError, match="malformed cosmology spec"):
        astro_analysis.compute_luminosity_distance(1.0, cosmology=spec)


def test_complete_spec_still_resolves_to_its_stated_values() -> None:
    assert parse_flat_lcdm_spec("FlatLambdaCDM_H73p8_Om0p295") == pytest.approx((73.8, 0.295))
    assert parse_flat_lcdm_spec("FlatLambdaCDM_H70_Om0.3") == pytest.approx((70.0, 0.3))


def test_invalid_configured_default_is_an_error(monkeypatch) -> None:
    monkeypatch.setenv("ASTRO_COSMOLOGY", "plank18")
    with pytest.raises(ValueError, match="ASTRO_COSMOLOGY"):
        default_cosmology_name()
    with pytest.raises(ValueError, match="ASTRO_COSMOLOGY"):
        get_cosmology(None)

    monkeypatch.setenv("ASTRO_COSMOLOGY", "planck18_bao")
    assert default_cosmology_name() == "planck18_bao"
    monkeypatch.delenv("ASTRO_COSMOLOGY")
    assert default_cosmology_name() == "planck18"


def test_service_startup_checks_the_configured_default() -> None:
    import inspect

    from app import main

    source = inspect.getsource(main.lifespan)
    assert "default_cosmology_name()" in source
