# Follow Active LTS; pin the multi-platform image so updates require a reviewed PR.
FROM node:lts-bookworm-slim@sha256:4a5807762790d6e489c993634938788d597859e636be4c5219f4f3690119ba2f AS node
FROM python:3.14-bookworm

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && apt-get update \
    && apt-get install -y --no-install-recommends git build-essential pkg-config inotify-tools \
    && rm -rf /var/lib/apt/lists/*

ENV TZ=UTC
ENV MPLBACKEND=Agg
