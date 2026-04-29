import os

# Anthropic (Claude). Prefer: export ANTHROPIC_API_KEY=sk-ant-...
# Or set the string below for local runs (do not commit real keys to git).
ANTHROPIC_API_KEY = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
