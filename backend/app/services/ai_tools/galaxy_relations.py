"""Galaxy absolute magnitude versus star-formation-rate relation on an uploaded catalog.

Task-layer analysis tool behind the ``galaxy_absmag_sfr`` research-task workflow
(an undergraduate one-semester project adapter, 2026-10-02). The tool is
dispatched by the research task coordinator through ``execute_tool``; it is not
listed in any prompt-module manifest, so the chat model cannot call it.

The tool never fetches data. The student uploads a CSV exported from SDSS
SkyServer (MPA-JHU value-added columns) or any catalog that already carries
absolute magnitudes, through the existing owner-scoped general upload
(``POST /api/data/files/upload`` -> ``uploads/...``). Ownership of
``user_file`` is enforced centrally by ``_authorize_tool_storage_inputs`` and
the bytes are read through ``app.storage.download_fits``, which verifies the
recorded SHA-256. Every result records that hash, the user's declared source
note, and every analysis assumption, and it is never publication-ready: the
catalog provenance is user-declared, no K-correction is applied, and the sample
is magnitude limited rather than volume limited.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
from typing import Any

import numpy as np

TOOL_NAME = "analyze_galaxy_absmag_sfr"
COSMOLOGY_PRESET = "planck18"
MIN_SAMPLE_SIZE = 30
MIN_SUBSET_SIZE = 30
MIN_BIN_COUNT = 10
THEIL_SEN_MAX_POINTS = 2000
ABSMAG_PIVOT = -20.0
LOG_SENTINEL = 90.0
CATALOG_PROFILES = ("sdss_mpajhu_csv", "generic_absmag_csv")

# Lower-cased header aliases. SDSS SkyServer keeps the MPA-JHU column names
# (``sfr_tot_p50`` is log10 SFR in Msun/yr, ``lgm_tot_p50`` is log10 M*/Msun).
_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "redshift": ("z", "redshift", "spec_z", "zspec", "z_spec"),
    "mag_r": ("modelmag_r", "mag_r", "cmodelmag_r", "petromag_r", "r_mag", "rmag"),
    "extinction_r": ("extinction_r", "a_r", "ext_r"),
    "absmag_r": ("absmag_r", "abs_mag_r", "m_r_abs", "mr_abs", "absmag", "m_r"),
    "log_sfr": ("sfr_tot_p50", "log_sfr", "logsfr", "lgsfr", "log_sfr_tot"),
    "log_sfr_p16": ("sfr_tot_p16", "log_sfr_p16"),
    "log_sfr_p84": ("sfr_tot_p84", "log_sfr_p84"),
    "log_sfr_err": ("log_sfr_err", "e_log_sfr", "sfr_err", "logsfr_err"),
    "log_mstar": ("lgm_tot_p50", "log_mstar", "logmstar", "lgm", "log_mass", "logm", "log_stellar_mass"),
}

TOOL_SCHEMAS = [
    {
        "name": TOOL_NAME,
        "description": (
            "Measure the relation between galaxy r-band absolute magnitude and star-formation "
            "rate on a catalog CSV the user uploaded (SDSS SkyServer MPA-JHU export or any table "
            "with absolute magnitudes). Computes Pearson, Spearman and Kendall correlations, an "
            "OLS fit with bootstrap intervals, a Theil-Sen slope, binned medians and an optional "
            "star-forming/quiescent split by specific SFR. Absolute magnitudes derived from "
            "apparent magnitudes use the Planck 2018 preset distance modulus without K-correction. "
            "Results are exploratory supplied-catalog statistics with user-declared provenance; "
            "they are never publication-ready."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "user_file": {
                    "type": "string",
                    "description": "Uploaded CSV path beginning with 'uploads/' (POST /api/data/files/upload).",
                },
                "catalog_profile": {
                    "type": "string",
                    "enum": list(CATALOG_PROFILES),
                    "description": (
                        "sdss_mpajhu_csv: columns z, modelMag_r, extinction_r (required when deriving absolute magnitudes), sfr_tot_p50, "
                        "sfr_tot_p16/p84 (optional), lgm_tot_p50 (optional). generic_absmag_csv: columns "
                        "absmag_r, log_sfr, with optional z, log_sfr_err, log_mstar."
                    ),
                },
                "redshift_min": {"type": "number", "description": "Lower redshift cut (inclusive)."},
                "redshift_max": {"type": "number", "description": "Upper redshift cut (inclusive)."},
                "ssfr_split_log10": {
                    "type": "number",
                    "description": "log10 sSFR [1/yr] dividing star-forming (above) from quiescent (below); used only when a stellar-mass column exists.",
                },
                "n_bootstrap": {"type": "integer", "description": "Bootstrap resamples for the OLS slope interval (200-5000)."},
                "random_seed": {"type": "integer", "description": "Seed for bootstrap and subsampling."},
                "max_rows": {"type": "integer", "description": "Maximum rows analysed after cuts; larger catalogs are subsampled with the seed."},
                "source_note": {"type": "string", "description": "User-declared origin of the CSV (data release, query). Recorded verbatim, not verified."},
            },
            "required": ["user_file"],
        },
    },
]


def _failure(message: str, error_class: str) -> dict[str, Any]:
    return {
        "success": False,
        "error": message,
        "error_class": error_class,
        "__tool_status__": "FAILED",
        "analysis_status": "FAILED",
        "publication_ready": False,
        "__do_not_claim__": True,
        "tool": TOOL_NAME,
    }


def _finite(value: Any) -> float | None:
    try:
        if value is None:
            return None
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _log_quantity(value: Any) -> float | None:
    """Catalog log10 quantity; MPA-JHU encodes missing values as -9999."""
    number = _finite(value)
    if number is None or abs(number) >= LOG_SENTINEL:
        return None
    return number


def _resolve_columns(header: list[str]) -> dict[str, int]:
    normalized = [str(name).strip().lower() for name in header]
    resolved: dict[str, int] = {}
    for field, aliases in _COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                resolved[field] = normalized.index(alias)
                break
    return resolved


def _download(path: str) -> bytes:
    """Read the owner-authorized upload; storage verifies the recorded SHA-256."""
    from app.storage import download_fits

    return download_fits(path)


def _parse_catalog(raw: bytes) -> tuple[list[str], list[list[str]], str]:
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    rows = [row for row in csv.reader(io.StringIO("\n".join(lines))) if any(str(cell).strip() for cell in row)]
    if len(rows) < 2:
        raise ValueError("The CSV needs a header row plus at least one data row.")
    return [str(cell).strip() for cell in rows[0]], rows[1:], digest


def _round(value: Any, digits: int = 6) -> float | None:
    number = _finite(value)
    return None if number is None else round(number, digits)


def _correlations(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    from scipy import stats

    if np.ptp(y) == 0.0:
        return {
            "n": int(x.size),
            "pearson_r": None, "pearson_p": None,
            "spearman_rho": None, "spearman_p": None,
            "kendall_tau": None, "kendall_p": None,
            "undefined_reason": "constant response values",
        }
    pearson = stats.pearsonr(x, y)
    spearman = stats.spearmanr(x, y)
    kendall = stats.kendalltau(x, y)
    return {
        "n": int(x.size),
        "pearson_r": _round(pearson[0]),
        "pearson_p": _round(pearson[1], 8),
        "spearman_rho": _round(spearman[0]),
        "spearman_p": _round(spearman[1], 8),
        "kendall_tau": _round(kendall[0]),
        "kendall_p": _round(kendall[1], 8),
    }


def _fits(x: np.ndarray, y: np.ndarray, *, n_bootstrap: int, seed: int) -> dict[str, Any]:
    from app.services.astro_statistics import bootstrap_linear_regression, linear_regression

    pivoted = (x - ABSMAG_PIVOT).tolist()
    ols = bootstrap_linear_regression(pivoted, y.tolist(), n_bootstrap=n_bootstrap, seed=seed)
    theil_points = int(x.size)
    theil_x, theil_y = pivoted, y.tolist()
    if x.size > THEIL_SEN_MAX_POINTS:
        rng = np.random.default_rng(seed)
        index = np.sort(rng.choice(x.size, size=THEIL_SEN_MAX_POINTS, replace=False))
        theil_x = (x[index] - ABSMAG_PIVOT).tolist()
        theil_y = y[index].tolist()
        theil_points = THEIL_SEN_MAX_POINTS
    theil = linear_regression(theil_x, theil_y, method="theil_sen")

    def interval(value: Any) -> list[float | None] | None:
        return [_finite(item) for item in value] if isinstance(value, (list, tuple)) else None

    out = {
        "pivot_absmag": ABSMAG_PIVOT,
        "model": "log_sfr = intercept + slope * (M_r - pivot_absmag)",
        "ols_slope": _finite(ols.get("slope")),
        "ols_intercept": _finite(ols.get("intercept")),
        "ols_slope_stderr": _finite(ols.get("slope_stderr")),
        "ols_slope_ci_16_84": interval(ols.get("slope_ci_16_84")),
        "ols_intercept_ci_16_84": interval(ols.get("intercept_ci_16_84")),
        "ols_residual_rms": _finite(ols.get("residual_rms")),
        "n_bootstrap": n_bootstrap,
        "theil_sen_slope": _finite(theil.get("slope")),
        "theil_sen_intercept": _finite(theil.get("intercept")),
        "theil_sen_slope_ci_95": interval(theil.get("slope_ci_95")),
        "theil_sen_points": theil_points,
    }
    if ols.get("success") is False or out["ols_slope"] is None:
        out["ols_error"] = ols.get("error") or "OLS slope is not finite"
    if theil.get("success") is False or out["theil_sen_slope"] is None:
        out["theil_sen_error"] = theil.get("error") or "Theil-Sen slope is not finite"
    return out


def _binned_medians(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    low, high = math.floor(float(np.min(x))), math.ceil(float(np.max(x)))
    edges = np.arange(low, high + 1.0, 1.0)
    bins: list[dict[str, Any]] = []
    for left, right in zip(edges[:-1], edges[1:]):
        mask = (x >= left) & (x < right) if right < edges[-1] else (x >= left) & (x <= right)
        count = int(np.count_nonzero(mask))
        if count < MIN_BIN_COUNT:
            continue
        values = y[mask]
        bins.append({
            "absmag_low": float(left), "absmag_high": float(right), "n": count,
            "median": _round(np.median(values), 4),
            "p16": _round(np.percentile(values, 16), 4),
            "p84": _round(np.percentile(values, 84), 4),
        })
    return {"bin_width_mag": 1.0, "min_bin_count": MIN_BIN_COUNT, "bins": bins}


def _relation(x: np.ndarray, y: np.ndarray, *, n_bootstrap: int, seed: int) -> dict[str, Any]:
    if np.ptp(x) == 0.0:
        return {"n": int(x.size), "skipped": "constant absolute magnitudes; a slope cannot be estimated"}
    return {
        "correlation": _correlations(x, y),
        "linear_fit": _fits(x, y, n_bootstrap=n_bootstrap, seed=seed),
        "binned": _binned_medians(x, y),
    }


def _summary(values: np.ndarray) -> dict[str, Any]:
    return {"min": _round(np.min(values), 4), "median": _round(np.median(values), 4), "max": _round(np.max(values), 4)}


def analyze_galaxy_absmag_sfr(inp: dict[str, Any]) -> dict[str, Any]:
    """Compute the M_r versus log SFR relation on an owner-authorized uploaded CSV."""
    path = str(inp.get("user_file") or "").strip()
    if not path.startswith("uploads/") or not path.lower().endswith(".csv"):
        return _failure("user_file must be an uploaded CSV path beginning with 'uploads/'.", "invalid_user_file")
    profile = str(inp.get("catalog_profile") or "sdss_mpajhu_csv").strip()
    if profile not in CATALOG_PROFILES:
        return _failure(f"catalog_profile must be one of {list(CATALOG_PROFILES)}.", "invalid_catalog_profile")
    z_min = _finite(inp.get("redshift_min", 0.02))
    z_max = _finite(inp.get("redshift_max", 0.05))
    if z_min is None or z_max is None or z_min < 0.0 or z_max <= z_min or z_max > 0.3:
        return _failure("Redshift cuts must satisfy 0 <= redshift_min < redshift_max <= 0.3.", "invalid_redshift_range")
    split = _finite(inp.get("ssfr_split_log10", -11.0))
    if split is None or not (-13.0 <= split <= -9.0):
        return _failure("ssfr_split_log10 must lie between -13 and -9.", "invalid_ssfr_split")
    try:
        n_bootstrap = int(inp.get("n_bootstrap", 1000))
        seed = int(inp.get("random_seed", 20260503))
        max_rows = int(inp.get("max_rows", 20000))
    except (TypeError, ValueError):
        return _failure("n_bootstrap, random_seed and max_rows must be integers.", "invalid_integer_input")
    if not (200 <= n_bootstrap <= 5000) or not (0 <= seed <= 4294967295) or not (50 <= max_rows <= 50000):
        return _failure("n_bootstrap (200-5000), random_seed (0-4294967295) or max_rows (50-50000) is out of range.", "input_out_of_range")
    source_note = str(inp.get("source_note") or "").strip()[:500]

    try:
        raw = _download(path)
    except FileNotFoundError:
        return _failure("The uploaded CSV could not be found.", "storage_file_not_found")
    except ValueError:
        # normalize_storage_key rejects traversal and malformed keys.
        return _failure("user_file is not a valid uploaded storage path.", "invalid_user_file")
    except Exception as exc:  # integrity failures must never be hidden behind a number
        return _failure(f"The uploaded CSV could not be read safely: {type(exc).__name__}", "csv_read_failed")
    try:
        header, rows, digest = _parse_catalog(raw)
    except ValueError as exc:
        return _failure(str(exc), "invalid_csv")

    columns = _resolve_columns(header)
    have_absmag = "absmag_r" in columns
    required = ["log_sfr"] + (["absmag_r"] if profile == "generic_absmag_csv" else ["redshift"])
    if profile == "sdss_mpajhu_csv" and not have_absmag:
        required.extend(["mag_r", "extinction_r"])
    missing = [field for field in required if field not in columns]
    if missing:
        return _failure(
            "Required columns are missing: " + ", ".join(missing) + f". Header columns were {header}. "
            "Accepted aliases: " + "; ".join(f"{field}: {', '.join(aliases)}" for field, aliases in _COLUMN_ALIASES.items() if field in missing),
            "missing_columns",
        )

    def cell(row: list[str], field: str) -> Any:
        index = columns.get(field)
        return row[index] if index is not None and index < len(row) else None

    rejected = {"non_numeric": 0, "redshift_cut": 0, "missing_sfr": 0, "missing_magnitude": 0,
                "missing_extinction": 0, "nonpositive_redshift": 0}
    redshifts: list[float] = []
    mags: list[float] = []
    ext: list[float] = []
    absmags: list[float] = []
    log_sfrs: list[float] = []
    log_sfr_errs: list[float | None] = []
    invalid_sfr_uncertainties = 0
    log_mstars: list[float | None] = []
    for row in rows:
        log_sfr = _log_quantity(cell(row, "log_sfr"))
        if log_sfr is None:
            rejected["missing_sfr"] += 1
            continue
        redshift = _finite(cell(row, "redshift")) if "redshift" in columns else None
        if "redshift" in columns:
            if redshift is None:
                rejected["non_numeric"] += 1
                continue
            if redshift <= 0.0:
                rejected["nonpositive_redshift"] += 1
                continue
            if redshift < z_min or redshift > z_max:
                rejected["redshift_cut"] += 1
                continue
        if have_absmag:
            absmag = _finite(cell(row, "absmag_r"))
            if absmag is None or abs(absmag) >= LOG_SENTINEL:
                rejected["missing_magnitude"] += 1
                continue
            absmags.append(absmag)
        else:
            mag = _finite(cell(row, "mag_r"))
            if mag is None or abs(mag) >= LOG_SENTINEL:
                rejected["missing_magnitude"] += 1
                continue
            extinction = _finite(cell(row, "extinction_r"))
            if extinction is None or abs(extinction) >= LOG_SENTINEL:
                rejected["missing_extinction"] += 1
                continue
            mags.append(mag)
            ext.append(extinction)
        redshifts.append(redshift if redshift is not None else math.nan)
        log_sfrs.append(log_sfr)
        err = None
        if "log_sfr_err" in columns:
            err = _log_quantity(cell(row, "log_sfr_err"))
            if err is not None and err < 0.0:
                err = None
                invalid_sfr_uncertainties += 1
        elif "log_sfr_p16" in columns and "log_sfr_p84" in columns:
            p16, p84 = _log_quantity(cell(row, "log_sfr_p16")), _log_quantity(cell(row, "log_sfr_p84"))
            err = (p84 - p16) / 2.0 if p16 is not None and p84 is not None and p84 >= p16 else None
        log_sfr_errs.append(err)
        log_mstars.append(_log_quantity(cell(row, "log_mstar")) if "log_mstar" in columns else None)

    n_selected = len(log_sfrs)
    if n_selected < MIN_SAMPLE_SIZE:
        return _failure(
            f"Only {n_selected} usable galaxies remain after the cuts (minimum {MIN_SAMPLE_SIZE}). Rejected rows: {rejected}.",
            "sample_too_small",
        )

    subsampled = False
    index = np.arange(n_selected)
    if n_selected > max_rows:
        rng = np.random.default_rng(seed)
        index = np.sort(rng.choice(n_selected, size=max_rows, replace=False))
        subsampled = True

    z_arr = np.asarray(redshifts, dtype=float)[index]
    y = np.asarray(log_sfrs, dtype=float)[index]
    if have_absmag:
        x = np.asarray(absmags, dtype=float)[index]
        distance_modulus = None
        magnitude_method = "absolute magnitudes taken verbatim from the catalog column"
    else:
        from app.services.cosmology import build_cosmology_from_preset, get_preset

        cosmo = build_cosmology_from_preset(COSMOLOGY_PRESET)
        distance_modulus = np.asarray(cosmo.distmod(z_arr).value, dtype=float)
        x = np.asarray(mags, dtype=float)[index] - np.asarray(ext, dtype=float)[index] - distance_modulus
        preset = get_preset(COSMOLOGY_PRESET)
        magnitude_method = (
            "M_r = modelMag_r - extinction_r - DM(z); DM from the Planck 2018 preset "
            f"(H0={preset['H0']} km/s/Mpc, Om0={preset['Om0']}); no K-correction or evolution correction"
        )
    finite = np.isfinite(x) & np.isfinite(y)
    x, y, z_arr = x[finite], y[finite], z_arr[finite]
    errs = np.asarray([math.nan if value is None else value for value in log_sfr_errs], dtype=float)[index][finite]
    masses = np.asarray([math.nan if value is None else value for value in log_mstars], dtype=float)[index][finite]
    if x.size < MIN_SAMPLE_SIZE:
        return _failure(f"Only {int(x.size)} galaxies have finite magnitude and SFR values (minimum {MIN_SAMPLE_SIZE}).", "sample_too_small")
    if np.ptp(x) == 0.0:
        return _failure("The selected absolute magnitudes are constant; a relation slope cannot be estimated.", "constant_absolute_magnitude")

    relations: dict[str, Any] = {"absmag_vs_log_sfr": _relation(x, y, n_bootstrap=n_bootstrap, seed=seed)}
    subsets: dict[str, Any] = {}
    has_mass = bool(np.count_nonzero(np.isfinite(masses)) >= MIN_SAMPLE_SIZE)
    if has_mass:
        mass_mask = np.isfinite(masses)
        log_ssfr = y[mass_mask] - masses[mass_mask]
        relations["absmag_vs_log_ssfr"] = _relation(x[mass_mask], log_ssfr, n_bootstrap=n_bootstrap, seed=seed)
        for name, member in (("star_forming", log_ssfr >= split), ("quiescent", log_ssfr < split)):
            count = int(np.count_nonzero(member))
            if count >= MIN_SUBSET_SIZE:
                subsets[name] = {"n": count, "definition": f"log10 sSFR {'>=' if name == 'star_forming' else '<'} {split}",
                                 **_relation(x[mass_mask][member], y[mass_mask][member], n_bootstrap=n_bootstrap, seed=seed)}
            else:
                subsets[name] = {"n": count, "skipped": f"fewer than {MIN_SUBSET_SIZE} galaxies"}

    gate_reasons = [
        "user_declared_catalog_provenance_unverified",
        "magnitude_limited_sample_not_volume_limited",
        "catalog_sfr_systematics_not_propagated",
        "peculiar_velocity_distance_errors_not_modelled",
    ]
    if not have_absmag:
        gate_reasons.insert(1, "no_k_correction_applied")
        gate_reasons.append("absolute_magnitude_depends_on_adopted_h0")
    limitations = [
        "The catalog was supplied by the user; its origin is recorded from the source note and file hash, not independently verified.",
        "A magnitude-limited spectroscopic sample over-represents luminous galaxies at higher redshift (Malmquist bias); the relation is not volume limited or Vmax weighted.",
        "Catalog star-formation rates carry their own calibration, aperture-correction and IMF assumptions, which are not propagated here.",
        "Luminosity and star-formation rate both scale with stellar mass, so a correlation between them does not by itself establish a physical link beyond the mass sequence; use the specific-SFR relation and the subsets to separate the two.",
        "Correlation coefficients and p-values describe this sample only; they are not corrected for selection effects.",
    ]
    if not have_absmag:
        limitations.insert(1, "Absolute magnitudes omit the K-correction and evolution correction and assume the Planck 2018 preset distance scale; at z <= 0.05 the K-correction is a tenth-of-a-magnitude effect that should be discussed, not ignored.")
        limitations.append("Peculiar velocities of a few hundred km/s change distance moduli by roughly 0.1-0.3 mag at z ~ 0.02; they are not modelled.")
        if rejected["missing_extinction"]:
            limitations.append(
                f"Excluded {rejected['missing_extinction']} rows with missing extinction; "
                "the relation only describes rows with usable Galactic extinction corrections."
            )
    if invalid_sfr_uncertainties:
        limitations.append(
            f"Ignored {invalid_sfr_uncertainties} negative SFR uncertainty values among selected rows; "
            "those galaxies remain in the analysis, with their uncertainty treated as missing."
        )

    result: dict[str, Any] = {
        "success": True,
        "tool": TOOL_NAME,
        "__tool_status__": "EXPLORATORY",
        "analysis_status": "EXPLORATORY",
        "scientific_status": "exploratory",
        "publication_ready": False,
        "preliminary_ready": True,
        "claim_scope": "user_catalog_exploratory_relation",
        "data_origin": "user_uploaded",
        "input_data_origin": "user_uploaded",
        "source_authority": "user_provided",
        "row_count": int(x.size),
        "catalog": {
            "claim_scope": "context_only",
            "user_file": path,
            "sha256": digest,
            "profile": profile,
            "source_note": source_note,
            "header": header,
            "resolved_columns": {field: header[idx] for field, idx in columns.items()},
            "n_rows_in_file": len(rows),
            "n_after_cuts": n_selected,
            "n_analysed": int(x.size),
            "rejected_rows": rejected,
            "invalid_sfr_uncertainty_rows": invalid_sfr_uncertainties,
            "subsampled_to_max_rows": subsampled,
        },
        "selection": {
            "claim_scope": "context_only",
            "redshift_min": z_min, "redshift_max": z_max,
            "redshift_applied": "redshift" in columns,
            "ssfr_split_log10": split if has_mass else None,
            "stellar_mass_available": has_mass,
            "max_rows": max_rows,
        },
        "sample": {
            "n": int(x.size),
            "redshift": _summary(z_arr[np.isfinite(z_arr)]) if np.any(np.isfinite(z_arr)) else None,
            "absmag_r": _summary(x),
            "log_sfr": _summary(y),
            "log_sfr_err_median": _round(np.nanmedian(errs), 4) if np.any(np.isfinite(errs)) else None,
            "log_mstar": _summary(masses[np.isfinite(masses)]) if has_mass else None,
        },
        "method": {
            "claim_scope": "context_only",
            "absolute_magnitude": magnitude_method,
            "extinction_policy": (
                "catalog absolute magnitudes used verbatim; no additional extinction correction applied"
                if have_absmag else
                "extinction_r is required; rows with missing extinction (non-finite, non-numeric or sentinel) "
                "are excluded, never replaced with zero; explicit zero values are retained"
            ),
            "cosmology_preset": None if have_absmag else COSMOLOGY_PRESET,
            "distance_modulus_range": None if distance_modulus is None else _summary(distance_modulus[finite]),
            "statistics": ["pearson_r", "spearman_rho", "kendall_tau", "ols_bootstrap", "theil_sen", "binned_medians"],
            "ols_pivot_absmag": ABSMAG_PIVOT,
            "n_bootstrap": n_bootstrap,
            "theil_sen_max_points": THEIL_SEN_MAX_POINTS,
            "random_seed": seed,
            "log_sentinel_abs": LOG_SENTINEL,
        },
        "relations": relations,
        "subsets": subsets,
        "datasets_used": [{
            "claim_scope": "context_only",
            "key": f"user_galaxy_catalog:{digest[:12]}",
            "display_name": path.rsplit("/", 1)[-1],
            "version": digest,
            "execution_mode": "user_uploaded_csv",
            "source_url": "",
            "citations": [],
            "declared_source_note": source_note,
        }],
        "publication_gate": {
            "eligible": False,
            "passed": False,
            "reasons": gate_reasons,
            "thresholds": {"min_sample_size": MIN_SAMPLE_SIZE, "min_subset_size": MIN_SUBSET_SIZE, "min_bin_count": MIN_BIN_COUNT},
        },
        "publication_gate_reasons": gate_reasons,
        "limitations": limitations,
        "random_seed": seed,
        "__message_to_model__": (
            "Exploratory relation on a user-supplied catalog. Quote coefficients with their sample "
            "size and selection, keep the listed limitations, and do not describe the result as a "
            "new measurement or as publication-ready."
        ),
    }
    return result
