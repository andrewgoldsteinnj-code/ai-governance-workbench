# Runs the workbench on Cloud Run. Standard library only, so there is nothing to pip install.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --no-create-home app
WORKDIR /srv
COPY workbench ./workbench
USER app
# Cloud Run sets PORT. Settings come from environment variables (see deploy/gcp-cloudrun.sh).
CMD ["python", "-m", "workbench"]
