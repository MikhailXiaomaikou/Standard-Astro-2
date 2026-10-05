"""Frozen NewtonNet gravity -> a projected stellar-mass tidal proxy.

This module never reads SFR, retrains, or edits the original checkpoint. It calls
the original force-times-inertia forward pass with K=0, and differentiates that
acceleration with respect to dimensionless separation. Stellar catalogue masses
and projected separations do NOT specify a galaxy's true gravitational field.

Canonical inputs are Msun and kpc; astropy Quantities are also accepted. Output
tidal units are (km/s)^2/kpc^2, equivalent to s^-2 after length conversion. They
are not km/s^2/kpc^2. Fixed default units M0=1e10 Msun and L0=25 kpc imply
T0=sqrt(L0^3/(G*M0)); using the simulation's numerical G=1 as physical G is wrong.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import types

import numpy as np
import torch
from astropy import constants as const
from astropy import units as u


DEFAULT_LEGACY_DIR = (Path(__file__).resolve().parents[2] /
                      "newtonnet-review/physicsnet-training")
G_KPC_KM2_S2_MSUN = const.G.to_value(u.kpc * (u.km/u.s)**2 / u.Msun)
KPC_IN_KM = u.kpc.to(u.km)
MASS_SCALE_SOLAR = 1e10
LENGTH_SCALE_KPC = 25.0
FROZEN_SHA256 = {
    "compact_model.py": "e8183488c1d29c0d9247d0524371cd33033d11d4eddccb6d925a0c91db29de9f",
    "experiments/compact/compact.pt": "45387c3f94bd470bc9b1ce81dff15c3699f9a5c2f09dffe5d59901b582b396b6",
}


def _positive_values(value, unit, name):
    a = np.asarray(value.to_value(unit) if isinstance(value, u.Quantity) else value,
                   dtype=np.float64)
    if not np.all(np.isfinite(a) & (a > 0)):
        raise ValueError(f"{name} must be finite and positive in {unit}.")
    return a


class NewtonBridge:
    """Read-only adapter; instantiate once for repeated batches of pair proxies."""

    def __init__(self, legacy_dir=DEFAULT_LEGACY_DIR):
        self.legacy_dir = Path(legacy_dir).resolve()
        manifest = json.loads((self.legacy_dir / "experiments/compact/frozen_manifest.json").read_text())
        self.source_hashes = {}
        for rel, expected in FROZEN_SHA256.items():
            observed = hashlib.sha256((self.legacy_dir/rel).read_bytes()).hexdigest()
            if observed != expected or manifest["sha256"][rel] != expected:
                raise ValueError(f"Original frozen source/checkpoint hash mismatch: {rel}")
            self.source_hashes[rel] = observed
        # Execute the exact, hash-verified source without importlib's bytecode
        # cache writes into the original read-only mechanics project.
        source_path = self.legacy_dir/"compact_model.py"
        module = types.ModuleType("frozen_newton_compact")
        module.__file__ = str(source_path)
        exec(compile(source_path.read_text(), str(source_path), "exec"), module.__dict__)
        self._model = module.load_compact(self.legacy_dir/"experiments/compact/compact.pt")
        self._model.requires_grad_(False)
        self._model.eval()
        self.parameter_names = list(module.PARAMETER_NAMES)

    def metadata(self):
        return {
            "original_frozen_sha256": self.source_hashes.copy(),
            "frozen_parameters": dict(zip(self.parameter_names, self._model.theta.detach().tolist())),
            "physical_G_kpc_km2_s2_Msun": G_KPC_KM2_S2_MSUN,
            "G_reference": const.G.reference,
            "G_relative_standard_uncertainty": float(const.G.uncertainty/const.G.value),
            "constants_documentation": "https://docs.astropy.org/en/stable/constants/",
            "training_domain": {"each_mass_dimensionless": [0.25, 4.0],
                                "separation_dimensionless": [0.4, 8.0]},
            "default_units": {"mass_solar": MASS_SCALE_SOLAR, "length_kpc": LENGTH_SCALE_KPC,
                              "time_seconds": float(np.sqrt(LENGTH_SCALE_KPC**3/(G_KPC_KM2_S2_MSUN*MASS_SCALE_SOLAR))*KPC_IN_KM)},
            "declared_bridge_check_domain": {"neighbor_to_target_mass_ratio": [0.01, 100.0],
                                             "target_mass_dimensionless": [0.25, 4.0],
                                             "separation_dimensionless": [0.1, 100.0]},
            "spring": "disabled with K=0; L=1 is an inactive placeholder",
            "source_of_acceleration": "original CompactPhysicsNet.forward (net_force * inertia)",
            "source_of_tidal_derivative": "torch.autograd of that forward pass, not substituted Newtonian exponents",
            "interpretation": "projected stellar-mass point-source proxy; not a true or total-mass gravitational field",
            "SFR_used": False,
        }

    def stellar_tidal_proxy(self, m_target_solar, m_neighbor_solar,
                            projected_sep_kpc, target_radius_kpc, *,
                            n_unit3=None, unit_direction=None, mass_scale_solar=None,
                            length_scale_kpc=None):
        """Broadcast positive pair inputs and return numpy arrays in a dictionary.

        A radius is a normalization scale, not a softening length. No softening,
        clipping or missing-neighbour filling is applied. Default direction is
        the x axis; pass (..., 3) vectors for a consistently defined projected
        direction. Tidal tensor is d(a_target)/d(x_target), with positive radial
        stretching. Summing scalar ``eta_newtonnet`` values gives a scalar
        environment proxy, not the eigenvalue of the summed tidal tensor.

        eta = lambda_max * R_target^3/(G*M_target). For analytic point gravity,
        eta=2*(M_neighbor/M_target)*(R_target/projected_sep)^3. ``q_*`` is eta/2,
        a convenient scalar convention. ``analytic_*`` fields are controls,
        never used to construct the learned forward result.
        """
        raw = [_positive_values(m_target_solar, u.Msun, "target mass"),
               _positive_values(m_neighbor_solar, u.Msun, "neighbor mass"),
               _positive_values(projected_sep_kpc, u.kpc, "projected separation"),
               _positive_values(target_radius_kpc, u.kpc, "target radius")]
        mt, mn, sep, radius = np.broadcast_arrays(*raw)
        m0 = MASS_SCALE_SOLAR if mass_scale_solar is None else _positive_values(mass_scale_solar, u.Msun, "mass scale")
        l0 = LENGTH_SCALE_KPC if length_scale_kpc is None else _positive_values(length_scale_kpc, u.kpc, "length scale")
        mt, mn, sep, radius, m0, l0 = np.broadcast_arrays(mt, mn, sep, radius, m0, l0)
        shape = mt.shape
        if n_unit3 is not None:
            if unit_direction is not None:
                raise ValueError("Supply n_unit3 or unit_direction, not both.")
            unit_direction = n_unit3
        if unit_direction is None:
            direction = np.broadcast_to(np.array([1., 0., 0.]), shape+(3,))
        else:
            direction = np.broadcast_to(np.asarray(unit_direction, dtype=float), shape+(3,)).copy()
            norms = np.linalg.norm(direction, axis=-1)
            if not np.all(np.isfinite(direction)) or np.any(norms <= 0):
                raise ValueError("unit_direction must be finite and nonzero.")
            direction /= norms[..., None]
        mtn, mnn, rn = mt/m0, mn/m0, sep/l0
        r = torch.tensor(rn.reshape(-1), dtype=torch.float64, requires_grad=True)
        n = torch.tensor(direction.reshape(-1, 3), dtype=torch.float64)
        masses = torch.tensor(np.stack([mtn, mnn], axis=-1).reshape(-1, 2), dtype=torch.float64)
        K = torch.zeros((len(r), 2, 2), dtype=torch.float64)
        L = torch.ones_like(K)
        # Keep autograd enabled even if an inference caller uses torch.no_grad().
        with torch.enable_grad():
            # Reconstruct x here so a caller's no_grad context does not detach r.
            x = torch.stack([torch.zeros_like(n), r[:, None]*n], dim=1)
            acceleration = self._model(x, masses, K, L)
            radial_a = (acceleration[:, 0, :]*n).sum(-1)
            derivative = torch.autograd.grad(radial_a.sum(), r)[0]
        a = radial_a.detach().numpy().reshape(shape)
        da_dr = derivative.detach().numpy().reshape(shape)
        a_scale = G_KPC_KM2_S2_MSUN*m0/l0**2
        t_scale = G_KPC_KM2_S2_MSUN*m0/l0**3
        radial_t = -da_dr*t_scale
        tangential_t = -a/rn*t_scale
        nn = direction[..., :, None]*direction[..., None, :]
        tensor = radial_t[..., None, None]*nn + tangential_t[..., None, None]*(np.eye(3)-nn)
        eigen_max = np.maximum(radial_t, tangential_t)
        eta = eigen_max*radius**3/(G_KPC_KM2_S2_MSUN*mt)
        analytic_a = G_KPC_KM2_S2_MSUN*mn/sep**2
        analytic_eigen = 2*G_KPC_KM2_S2_MSUN*mn/sep**3
        analytic_eta = 2*(mn/mt)*(radius/sep)**3
        target_tidal_scale = G_KPC_KM2_S2_MSUN*mt/radius**3
        analytic_tensor = (analytic_eigen/2)[..., None, None]*(3*nn-np.eye(3))
        in_training = ((mtn >= .25) & (mtn <= 4) & (mnn >= .25) & (mnn <= 4)
                       & (rn >= .4) & (rn <= 8))
        q = mn/mt
        in_checked_domain = ((q >= .01) & (q <= 100) & (rn >= .1) & (rn <= 100)
                             & (mtn >= .25) & (mtn <= 4))
        return {
            "acceleration_km2_s2_per_kpc": a*a_scale,
            "acceleration_km_s2": a*a_scale/KPC_IN_KM,
            "acceleration_vector_km_s2": (a*a_scale/KPC_IN_KM)[..., None]*direction,
            "tidal_radial_km2_s2_per_kpc2": radial_t,
            "tidal_tangential_km2_s2_per_kpc2": tangential_t,
            "tidal_tensor_km2_s2_per_kpc2": tensor,
            "tensor_newtonnet_dimensionless": tensor/target_tidal_scale[..., None, None],
            "tensor_analytic_dimensionless": analytic_tensor/target_tidal_scale[..., None, None],
            "tidal_radial_dimensionless": radial_t/target_tidal_scale,
            "tidal_tangential_dimensionless": tangential_t/target_tidal_scale,
            "target_tidal_scale_km2_s2_per_kpc2": target_tidal_scale,
            "tidal_max_eigenvalue_km2_s2_per_kpc2": eigen_max,
            "tidal_max_eigenvalue_s2_inverse": eigen_max/KPC_IN_KM**2,
            "eta_newtonnet": eta, "q_newtonnet": eta/2,
            "analytic_acceleration_km2_s2_per_kpc": analytic_a,
            "analytic_tidal_max_eigenvalue_km2_s2_per_kpc2": analytic_eigen,
            "eta_analytic": analytic_eta, "q_analytic": analytic_eta/2,
            "target_mass_dimensionless": mtn, "neighbor_mass_dimensionless": mnn,
            "separation_dimensionless": rn,
            "mass_scale_solar": m0, "length_scale_kpc": l0,
            "time_scale_seconds": np.sqrt(l0**3/(G_KPC_KM2_S2_MSUN*m0))*KPC_IN_KM,
            "in_original_training_domain": in_training,
            "extrapolation_from_original_training": ~in_training,
            "in_declared_bridge_check_domain": in_checked_domain,
        }


_DEFAULT_BRIDGE = None


def stellar_tidal_proxy(m_target_solar, m_neighbor_solar, projected_sep_kpc,
                       target_radius_kpc, **kwargs):
    """Convenience function with a cached, hash-verified frozen adapter."""
    global _DEFAULT_BRIDGE
    if _DEFAULT_BRIDGE is None:
        _DEFAULT_BRIDGE = NewtonBridge()
    return _DEFAULT_BRIDGE.stellar_tidal_proxy(m_target_solar, m_neighbor_solar,
                                             projected_sep_kpc, target_radius_kpc,
                                             **kwargs)
