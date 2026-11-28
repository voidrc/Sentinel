FROM node:20-alpine AS build
WORKDIR /app
COPY services/admin-ui/package.json services/admin-ui/package-lock.json services/admin-ui/tsconfig.json ./
RUN npm ci
COPY services/admin-ui/index.html services/admin-ui/vite.config.ts ./
COPY services/admin-ui/src ./src
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /app/dist /srv
RUN cat > /etc/caddy/Caddyfile <<'EOF'
:80 {
    root * /srv
    encode gzip
    try_files {path} /index.html
    file_server
}
EOF
EXPOSE 80
