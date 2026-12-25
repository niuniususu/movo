# Local overlay image for movo-admin-web.
#
# Base:    the ACR `latest` image currently used by the PoC stack
#          (nginx serving /usr/share/nginx/html; the gateway exposes it at /admin/).
# Overlay: the freshly built apps/admin-web/dist (index.html + hashed assets +
#          public files), replacing the old frontend bundle that used to be
#          `docker cp`-ed into the running container.
#
# IMPORTANT: the build context is a staged copy of apps/admin-web/dist
# (deploy/local-overlay/.build/frontend/admin-web), NOT apps/admin-web itself:
# apps/admin-web/.dockerignore excludes dist/. build.ps1 stages it after
# `pnpm run build`.
#
# Build (normally done through build.ps1):
#   docker build -f deploy/local-overlay/admin-web.Dockerfile ^
#     --build-arg BASE_IMAGE=registry.cn-beijing.aliyuncs.com/himovo-cn/movo-admin-web:latest ^
#     -t registry.cn-beijing.aliyuncs.com/himovo-cn/movo-admin-web:local ^
#     deploy/local-overlay/.build/frontend/admin-web
ARG BASE_IMAGE=registry.cn-beijing.aliyuncs.com/himovo-cn/movo-admin-web:latest
FROM ${BASE_IMAGE}

# Container layout: nginx root is /usr/share/nginx/html (see nginx.conf:
# `root /usr/share/nginx/html;`). COPY merges the new bundle over the base.
COPY dist/ /usr/share/nginx/html/
