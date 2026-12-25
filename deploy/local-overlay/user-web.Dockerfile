# Local overlay image for movo-user-web.
#
# Base:    the ACR `latest` image currently used by the PoC stack
#          (nginx serving /usr/share/nginx/html).
# Overlay: the freshly built apps/user-web/dist (index.html + hashed assets +
#          public files), replacing the old frontend bundle that used to be
#          `docker cp`-ed into the running container.
#
# IMPORTANT: the build context is a staged copy of apps/user-web/dist
# (deploy/local-overlay/.build/frontend/user-web), NOT apps/user-web itself:
# apps/user-web/.dockerignore excludes dist/. build.ps1 stages it after
# `pnpm run build`.
#
# Build (normally done through build.ps1):
#   docker build -f deploy/local-overlay/user-web.Dockerfile ^
#     --build-arg BASE_IMAGE=registry.cn-beijing.aliyuncs.com/himovo-cn/movo-user-web:latest ^
#     -t registry.cn-beijing.aliyuncs.com/himovo-cn/movo-user-web:local ^
#     deploy/local-overlay/.build/frontend/user-web
ARG BASE_IMAGE=registry.cn-beijing.aliyuncs.com/himovo-cn/movo-user-web:latest
FROM ${BASE_IMAGE}

# Container layout: nginx root is /usr/share/nginx/html (see nginx.conf:
# `root /usr/share/nginx/html;`). COPY merges the new bundle over the base.
COPY dist/ /usr/share/nginx/html/
