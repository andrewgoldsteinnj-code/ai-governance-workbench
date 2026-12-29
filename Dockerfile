# Runs the workbench on Cloud Run. Standard library only, so there is nothing to pip install.
# Pinned by digest (looked up Dec 29, 2026). Update on purpose, then run the tests.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --no-create-home app
WORKDIR /srv
COPY workbench ./workbench
USER app
# Cloud Run sets PORT. Settings come from environment variables (see deploy/gcp-cloudrun.sh).
CMD ["python", "-m", "workbench"]
