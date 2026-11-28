FROM python:3.11-slim

# Install system dependencies for PostgreSQL client libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy project files and install Python dependencies
COPY pyproject.toml ./
COPY services/core/src ./services/core/src
COPY services/core/alembic ./services/core/alembic
COPY services/core/alembic.ini ./services/core/alembic.ini
COPY config.yaml ./
COPY services/core/requirements-freeze.txt ./constraints.txt

# pip pinned: 26.x changes constraint handling and rejects this tree
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install "pip==24.0" && \
    pip install -e "." -c constraints.txt

# Ensure runtime directories exist
RUN mkdir -p /app/sessions /app/logs

# Default command runs the CLI help
CMD ["python", "-m", "sentinel.cli.main", "--help"]
