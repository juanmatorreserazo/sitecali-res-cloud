# syntax=docker/dockerfile:1
# Visor por barrio de SITECALI-Res: nginx sin privilegios (usuario 101, puerto 8080) con el sitio estático.
# La imagen base se fija por versión exacta el día de la construcción (ver LEEME.md).
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:stable-alpine
FROM ${NGINX_IMAGE}
LABEL org.opencontainers.image.title="sitecali-visor" \
      org.opencontainers.image.description="Visor por barrio de SITECALI-Res · Microproyecto 2" \
      org.opencontainers.image.source="https://github.com/juanmatorreserazo/sitecali-res-cloud"
ENV API_UPSTREAM=api:80
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY sitio/ /usr/share/nginx/html/
EXPOSE 8080
