# Two images from one file:
#   web       (the default, last stage): the API. No browser in it.
#   scheduler (--target scheduler): the API code + Playwright's headless Chromium, which
#             draws the chart images of scheduled reports (Part 19). Only this image has it.
FROM python:3.12-slim AS deps

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dev tools (pytest, ruff, mypy) are left out of the production images:
#   docker build --build-arg INSTALL_DEV=false ./backend
ARG INSTALL_DEV=true
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements.txt \
    && if [ "$INSTALL_DEV" = "true" ]; then pip install -r requirements-dev.txt; fi


FROM deps AS scheduler
COPY requirements-render.txt ./
# The headless shell only (no full browser UI), with the system libraries and fonts it needs.
# (Playwright's own Node needs libatomic1, missing from the slim image.)
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && pip install -r requirements-render.txt \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY . .
CMD ["python", "-m", "app.scheduler"]


FROM deps AS web
COPY . .
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
