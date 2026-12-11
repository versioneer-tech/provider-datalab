# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

FROM python:3.13-slim@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50
COPY tests/vcluster/requirements.txt /opt/probe/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r /opt/probe/requirements.txt
COPY tests/vcluster/probe.py /opt/probe/probe.py
USER 1000:1000
CMD ["python", "-u", "/opt/probe/probe.py"]
