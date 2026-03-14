# Stage 1: Builder with Poetry
FROM python:3.12-slim AS builder

WORKDIR /app

# Install poetry
RUN pip install --no-cache-dir poetry

# Copy project files
COPY pyproject.toml poetry.lock* ./
COPY src ./src

# Configure poetry to not create virtualenv and install dependencies
RUN poetry config virtualenvs.create false \
    && poetry install --no-interaction --no-ansi --only main

# Stage 2: Runtime image
FROM python:3.12-slim AS runtime

WORKDIR /app

# Install git (required for sync operations)
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    openssh-client \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application
COPY --from=builder /app/src ./src

# Create config directory
RUN mkdir -p /root/.config/git-contrib-sync

# Allow git operations in mounted volumes (ownership mismatch)
RUN git config --global safe.directory '*'

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV GIT_CONTRIB_SYNC_CONFIG=/root/.config/git-contrib-sync

# Default command
ENTRYPOINT ["python", "-m", "git_contrib_sync"]
CMD ["--help"]
