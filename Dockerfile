# The public page, with its models hosted elsewhere. Not built or run yet: see docs/hosting-options.md.
# Needs a disk at /data, and the model's key as an environment variable. Its settings come from config.hosted.yaml, so your own config.yaml never gets in.
# You write that file first, as the guide says, with the page's real address. Without it the build stops.
FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY config.hosted.yaml config.yaml
COPY app app
COPY evals evals
COPY showcase showcase
COPY travel travel
RUN pip install --no-cache-dir ".[pdf,certs]"
ENV PYTHONUNBUFFERED=1
# The first start downloads the pages that may be shown and indexes them. Later starts use what is on the disk:
# "python -m showcase refresh travel --root /data" brings it up to date, and has to be scheduled.
CMD ["sh", "-c", "if [ ! -f /data/travel/current.json ]; then python -m showcase build travel --fetch --root /data || exit 1; fi; exec python -m showcase serve travel --root /data --bind 0.0.0.0"]
