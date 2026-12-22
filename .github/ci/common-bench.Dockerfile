ARG NODE_VERSION
ARG PYTHON_VERSION
FROM node:${NODE_VERSION}-bookworm AS node
FROM python:${PYTHON_VERSION}-bookworm

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/ /usr/local/lib/node_modules/
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && apt-get update -qq \
    && apt-get install -y -qq --no-install-recommends mariadb-client libmariadb-dev libmariadb-dev-compat \
       libxml2-dev libxslt1-dev libffi-dev libjpeg-dev zlib1g-dev redis-tools file \
       xvfb xauth libgtk-3-0 libgbm1 libnss3 libasound2 libxss1 libxtst6 libatk-bridge2.0-0 libnotify4 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir frappe-bench==5.31.0 \
    && npm install --global yarn@1.22.22 \
    && npm cache clean --force \
    && useradd -u 1001 -m -s /bin/bash frappe \
    && git config --system --add safe.directory /source

ENV CI=true DINEXT_DEPLOY_ENABLED=false DINEXT_NOTIFICATIONS_ENABLED=false \
    DINEXT_DOCS_AGENT_ENABLED=0 DINEXT_WIKI_PUBLISH_ENABLED=0 PYTHONUNBUFFERED=1 \
    YARN_CACHE_FOLDER=/tmp/ci-package-downloads/yarn PIP_CACHE_DIR=/tmp/ci-package-downloads/pip \
    UV_CACHE_DIR=/tmp/ci-package-downloads/uv npm_config_cache=/tmp/ci-package-downloads/npm
USER frappe
WORKDIR /home/frappe
