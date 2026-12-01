# Stage 1: build the static site from content/site.json
FROM python:3.12-slim AS build
WORKDIR /src
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY build.py ./
COPY generator ./generator
COPY templates ./templates
COPY assets ./assets
COPY public ./public
COPY content ./content
RUN python build.py --out /site

# Stage 2: serve the files with Nginx. Nothing from stage 1 except /site ships.
FROM nginx:stable-alpine
COPY deploy/nginx-container.conf /etc/nginx/conf.d/default.conf
COPY --from=build /site /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1/healthz || exit 1
