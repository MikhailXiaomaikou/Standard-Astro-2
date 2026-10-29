"""Compact, trainable power-law network; this is NOT the original unrestricted MLP.

Extra inductive assumptions are explicit:
* one positive gravitational power term and two oppositely signed spring terms;
* exchange-symmetric mass products, central forces and pairwise superposition;
* each term is exp(a learned linear combination of log inputs);
* positive inertial response is a learned power of mass.

All 10 exponents and all 3 force coefficients are learned.  The inertia exponent
is learned too (14 parameters total).  No Newtonian exponent is inserted.
We set h(1)=1 only to fix the unidentifiable overall force/inertia unit gauge.
Training initialization is random and saved by train_compact.py.
"""
import numpy as np
import torch
from torch import nn


PARAMETER_NAMES = [
    "gravity_log_coefficient", "gravity_mass_product_exponent", "gravity_r_exponent",
    "spring_positive_log_coefficient", "spring_positive_mass_product_exponent",
    "spring_positive_k_exponent", "spring_positive_r_exponent", "spring_positive_L_exponent",
    "spring_negative_log_coefficient", "spring_negative_mass_product_exponent",
    "spring_negative_k_exponent", "spring_negative_r_exponent", "spring_negative_L_exponent",
    "inertia_mass_exponent",
]


def random_parameters(seed=427):
    rng = np.random.default_rng(seed)
    p = rng.uniform(-0.5, 0.5, 14)
    p[[0, 3, 8]] = rng.uniform(-0.3, 0.3, 3)
    return p


class CompactPhysicsNet(nn.Module):
    def __init__(self, seed=427):
        super().__init__()
        self.theta = nn.Parameter(torch.tensor(random_parameters(seed), dtype=torch.float64))

    def pair_force(self, mi, mj, r, k, L):
        p = self.theta
        lm = mi.log() + mj.log()
        lr = r.log()
        gravity = torch.exp(p[0] + p[1] * lm + p[2] * lr)
        spring = k > 0
        lk = torch.where(spring, k, torch.ones_like(k)).log()
        ll = torch.where(spring, L, torch.ones_like(L)).log()
        positive = torch.exp(p[3] + p[4] * lm + p[5] * lk + p[6] * lr + p[7] * ll)
        negative = torch.exp(p[8] + p[9] * lm + p[10] * lk + p[11] * lr + p[12] * ll)
        return gravity + spring.to(r.dtype) * (positive - negative)

    def inertia(self, m):
        return torch.exp(self.theta[13] * m.log())

    def net_force(self, x, m, K, L, mask=None):
        if mask is None:
            mask = torch.ones(x.shape[:2], dtype=torch.bool, device=x.device)
        n = x.shape[1]
        pair = mask[:, :, None] & mask[:, None, :] & ~torch.eye(n, dtype=torch.bool, device=x.device)[None]
        safe_m = torch.where(mask, m, torch.ones_like(m))
        d = x[:, None, :, :] - x[:, :, None, :]
        r = torch.sqrt(torch.where(pair, (d*d).sum(-1), torch.ones_like(pair, dtype=x.dtype)))
        f = self.pair_force(safe_m[:, :, None], safe_m[:, None, :], r, K, L)
        f = torch.where(pair, f, torch.zeros_like(f))
        return (f[..., None] * d / r[..., None]).sum(2), mask

    def forward(self, x, m, K, L, mask=None):
        force, mask = self.net_force(x, m, K, L, mask)
        safe_m = torch.where(mask, m, torch.ones_like(m))
        return force * self.inertia(safe_m)[..., None] * mask[..., None]


def load_compact(path):
    model = CompactPhysicsNet()
    payload = torch.load(path, map_location="cpu", weights_only=False)
    model.load_state_dict(payload["state_dict"] if "state_dict" in payload else payload)
    return model.eval()
