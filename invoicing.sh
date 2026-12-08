#!/usr/bin/env sh
# Start the invoicing GUI on Linux or macOS.
exec uv run --project "$(dirname "$0")" inv gui
