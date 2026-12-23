# The public page, with its models hosted elsewhere. Not built or run yet: see docs/hosting-options.md.
# Needs a disk at /data, and the model's key as an environment variable. config.yaml is copied in and must hold no keys.
FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE config.yaml ./
COPY app app
COPY evals evals
COPY showcase showcase
COPY travel travel
RUN pip install --no-cache-dir -e ".[pdf,certs]"
ENV PYTHONUNBUFFERED=1
# The first start downloads the pages that may be shown and indexes them. Later starts use what is on the disk.
CMD ["sh", "-c", "[ -f /data/travel/current.json ] || python -m showcase build travel --download --root /data && exec python -m showcase serve travel --root /data --bind 0.0.0.0"]
