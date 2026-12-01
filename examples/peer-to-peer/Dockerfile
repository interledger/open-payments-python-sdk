FROM python:3.12-slim

RUN pip install poetry
RUN apt-get update && apt-get install -y --no-install-recommends curl
RUN rm -rf /var/lib/apt/lists/*

ENV POETRY_VIRTUALENVS_CREATE=false

WORKDIR /app
COPY pyproject.toml poetry.lock README.md LICENSE ./
COPY src/open_payments_sdk/ ./src/open_payments_sdk/
COPY examples/peer-to-peer/run.py examples/peer-to-peer/callback_server.py ./examples/peer-to-peer/
RUN poetry install --only main,examples --no-interaction

EXPOSE 3999
