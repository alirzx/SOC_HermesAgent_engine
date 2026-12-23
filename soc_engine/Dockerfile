# Digest-pinned upstream runtime, built with its sealed Python environment.
ARG HERMES_BASE
FROM ${HERMES_BASE}
ARG HERMES_BASE
LABEL org.opencontainers.image.version="0.2.0" \
      org.opencontainers.image.base.revision="364f6582025d4c9c85690e1030924699f175b02d"
WORKDIR /opt/hermes
COPY soc_engine/*.py /opt/hermes/soc_engine/
USER 10001:10001
ENV HOME=/tmp HERMES_HOME=/tmp/state HERMES_WRITE_SAFE_ROOT=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
RUN printf '%s\n' "$HERMES_BASE" | grep -Eq '^.+@sha256:[0-9a-f]{64}$' && \
    /opt/hermes/.venv/bin/python -B -m soc_engine.verify_build --image && \
    /opt/hermes/.venv/bin/python -B -c 'import aiohttp, openai, pydantic'
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD ["/opt/hermes/.venv/bin/python", "-B", "-m", "soc_engine.ready"]
ENTRYPOINT ["/opt/hermes/.venv/bin/python", "-B", "-m", "soc_engine.server"]
CMD []
