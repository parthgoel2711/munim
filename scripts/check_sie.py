"""Confirm the model ids Munim uses are live on your SIE account. Run first."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from munim import sie_io  # noqa: E402

if sie_io.OFFLINE:
    sys.exit("Set SIE_API_KEY first (console.superlinked.com, US region key).")

available = {m["name"] if isinstance(m, dict) else getattr(m, "name", str(m)) for m in sie_io.client().list_models()}
for role, model in sie_io.MODELS.items():
    print(f"{'OK     ' if model in available else 'MISSING'} {role:<6} {model}")
