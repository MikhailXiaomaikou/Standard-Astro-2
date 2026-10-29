"""Read-only replay of the frozen exploratory NewtonNet / SDSS experiment.

The package has no scientific dependency import at service startup. The runner
loads those dependencies only in its separately configured Python interpreter.
"""

from .provenance import BUNDLE_DIR, ReplayVerificationError, verify_bundle

__all__ = ["BUNDLE_DIR", "ReplayVerificationError", "run_replay", "verify_bundle"]


def run_replay(bundle_dir=None):
    """Recompute the frozen experiment; callers must supply only trusted data."""
    from .engine import run_replay as replay

    return replay(BUNDLE_DIR if bundle_dir is None else bundle_dir)
