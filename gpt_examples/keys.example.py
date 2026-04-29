import os

# Copy to keys.py or set in the shell:
#   export ANTHROPIC_API_KEY="sk-ant-api03-..."
ANTHROPIC_API_KEY = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
