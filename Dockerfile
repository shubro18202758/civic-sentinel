# Civic Sentinel API + dashboard. Model services (decider, generator, embeddings) and PostgreSQL run separately: see docker-compose.yml and docs/DEPLOYMENT.md.
FROM python:3.12-slim-bookworm

# Pango and HarfBuzz shape Gujarati and Devanagari in PDF reports; the Noto fonts supply the glyphs; the PostgreSQL client takes backups.
# The client must match the server's major version (16), so it comes from the PostgreSQL project's own repository.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates postgresql-common libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-noto-core \
 && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
 && apt-get install -y --no-install-recommends postgresql-client-16 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY civic ./civic
COPY data ./data
COPY web ./web
COPY scripts ./scripts

RUN useradd --system --uid 1000 --home /app civic && mkdir -p /app/var && chmod -R a+rX /app && chown -R civic /app/var
USER civic

ENV CIVIC_API_HOST=0.0.0.0 CIVIC_PG_CONTAINER= PYTHONUNBUFFERED=1
EXPOSE 8900
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8900/api/health', timeout=4)"
CMD ["python", "-m", "civic", "serve"]
