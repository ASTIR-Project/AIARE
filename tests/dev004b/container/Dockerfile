FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN --mount=type=bind,target=/input \
    python -I -B -m pip --isolated install --disable-pip-version-check --no-cache-dir \
      --no-index --only-binary=:all: --require-hashes --find-links=/input/wheels -r /input/requirements.lock && \
    python -I -B -m pip --disable-pip-version-check check
USER 65532:65532
WORKDIR /workspace
