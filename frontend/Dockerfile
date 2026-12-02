# Build the React app, then serve it from nginx, which also proxies /api, /ws and /media to the backend.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_ROOT_DOMAIN=ciron.co.ke
ENV VITE_ROOT_DOMAIN=$VITE_ROOT_DOMAIN
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/templates/default.conf.template
EXPOSE 80 443
