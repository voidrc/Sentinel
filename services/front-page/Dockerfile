FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY astro.config.mjs ./
COPY src ./src
COPY public ./public
ARG PUBLIC_REPORT_URL=http://localhost:8095
ARG PUBLIC_REPORT_API=http://localhost:8095
ENV PUBLIC_REPORT_URL=$PUBLIC_REPORT_URL
ENV PUBLIC_REPORT_API=$PUBLIC_REPORT_API
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /src/dist /srv
RUN printf ':80 {\n    root * /srv\n    file_server\n    try_files {path} {path}/index.html /index.html\n}\n' > /etc/caddy/Caddyfile
EXPOSE 80
