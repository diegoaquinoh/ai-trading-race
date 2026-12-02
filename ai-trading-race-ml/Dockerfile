# Research engine service (FastAPI + research_engine) - Production Multi-stage Dockerfile
# Stage 1: Builder - install dependencies
# Stage 2: Runtime - minimal production image

FROM python:3.13-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better layer caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir --user -r requirements.txt

# ----------------------------------
# Stage 2: Runtime
# ----------------------------------
FROM python:3.13-slim AS runtime

WORKDIR /app

# Install runtime dependencies (curl for healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN useradd --create-home --shell /bin/bash appuser

# Copy installed packages from builder and set ownership
COPY --from=builder --chown=appuser:appuser /root/.local /home/appuser/.local

# Make sure scripts in .local are usable
ENV PATH=/home/appuser/.local/bin:$PATH

# Copy application code and set ownership
COPY --chown=appuser:appuser app/ ./app/
COPY --chown=appuser:appuser research_engine/ ./research_engine/
COPY --chown=appuser:appuser fixtures/ ./fixtures/
COPY --chown=appuser:appuser benchmarks/ ./benchmarks/

# Switch to non-root user
USER appuser

# Environment variables (can be overridden at runtime)
# ENVIRONMENT=production: docs are hidden and the public development signing keys
# are refused. Development is an explicit opt-in.
ENV ENVIRONMENT=production \
    ML_SERVICE_LOG_LEVEL=INFO \
    ML_SERVICE_API_KEY="" \
    ML_SERVICE_ALLOWED_ORIGIN=""

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Run with uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
