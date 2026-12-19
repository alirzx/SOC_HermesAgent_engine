# Supply a digest-pinned upstream runtime built with revision provenance.
ARG HERMES_BASE
FROM ${HERMES_BASE}
LABEL org.opencontainers.image.version="0.1.0" \
      org.opencontainers.image.base.revision="364f6582025d4c9c85690e1030924699f175b02d"
WORKDIR /opt/hermes
COPY soc_engine/ /opt/hermes/soc_engine/
USER 10001:10001
ENV HOME=/tmp HERMES_HOME=/tmp/state PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
RUN ["/opt/hermes/.venv/bin/python", "-c", "import json,sys,aiohttp,openai,pydantic; assert sys.version_info[:2]==(3,14) and json.load(open('/etc/hermes/image-provenance.json'))['revision']=='364f6582025d4c9c85690e1030924699f175b02d'"]
ENTRYPOINT ["/opt/hermes/.venv/bin/python", "-B", "-m", "soc_engine.server"]
CMD []
