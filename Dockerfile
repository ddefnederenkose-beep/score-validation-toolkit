# Walk-forward score validation: one image, one daily command.
#   docker build -t score-validation .
#   docker run --rm -v /srv/walkforward:/work score-validation            # runs `daily`
#   docker run --rm -v /srv/walkforward:/work score-validation init /work # first time only
# /work holds walkforward.toml and data/ (ledger, prices, reports). Keep it on persistent storage
# and back it up: the ledger is the evidence.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Istanbul
WORKDIR /app
COPY pyproject.toml README.md ./
COPY score_validation ./score_validation
COPY scripts ./scripts
RUN pip install --no-cache-dir ".[plots]"
WORKDIR /work
ENTRYPOINT ["python", "-m", "score_validation.walkforward", "--config", "/work/walkforward.toml"]
CMD ["daily"]
