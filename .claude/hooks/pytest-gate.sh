#!/usr/bin/env bash
# Stop hook: block Claude from finishing while tests fail.
# Exit 0 = allow stop. Exit 2 = block stop; stderr is shown to Claude.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 2

if ! command -v pytest >/dev/null 2>&1; then
  echo "pytest not found. Run: pip install -r requirements-dev.txt" >&2
  exit 2
fi

output=$(pytest -q 2>&1)
code=$?

# 0 = all passed, 5 = no tests collected (treated as pass until tests exist).
if [ "$code" -eq 0 ] || [ "$code" -eq 5 ]; then
  exit 0
fi

echo "pytest failed (exit $code). Fix the tests before finishing:" >&2
echo "$output" | tail -n 40 >&2
exit 2
