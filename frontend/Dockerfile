FROM node:22-alpine AS builder

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json vite.config.ts ./
COPY public ./public
COPY src ./src

ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine

ENV PORT=8080 \
    BACKEND_INTERNAL_URL=http://backend:8000

USER root
RUN chown -R nginx:nginx /etc/nginx/conf.d && chmod 755 /etc/nginx/conf.d
USER nginx

COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 8080
CMD ["sh", "-c", "export PORT=${PORT:-8080} BACKEND_INTERNAL_URL=${BACKEND_INTERNAL_URL%/} && export DNS_RESOLVER=$(awk '/^nameserver/{print ($2 ~ /:/ ? \"[\"$2\"]\" : $2); exit}' /etc/resolv.conf) && export DNS_RESOLVER=${DNS_RESOLVER:-127.0.0.11} && envsubst '${PORT} ${DNS_RESOLVER} ${BACKEND_INTERNAL_URL}' < /etc/nginx/templates/default.conf.template > /etc/nginx/conf.d/default.conf && exec nginx -g 'daemon off;'"]
