"""Fixed-input, stdout-only CLI for the administrator-selected CPU interpreter."""

from __future__ import annotations

import json
import sys


def main() -> int:
    # Direct script execution supports an isolated scientific Python environment.
    if __package__ in (None, ""):
        from pathlib import Path

        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    try:
        if len(sys.argv) != 1:
            raise ValueError("This runner accepts no arguments or user-supplied paths")
        from app.services.newton_sfr import run_replay

        result = run_replay()
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        result = {
            "success": False,
            "__tool_status__": "ERROR",
            "analysis_status": "ERROR",
            "publication_ready": False,
            "__do_not_claim__": True,
            "error": f"{type(exc).__name__}: {exc}",
        }
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
