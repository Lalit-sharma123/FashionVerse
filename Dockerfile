# syntax=docker/dockerfile:1.7
# FashionVerse web app: React (Vite) frontend + its Express API server (server.ts).
FROM node:22-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
# Dev dependencies are needed at runtime too: the server runs through tsx and drizzle-kit creates the tables.
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund

FROM deps AS build
COPY . .
RUN npm run build

FROM node:22-slim AS runtime
ENV NODE_ENV=production PORT=3000 UPLOAD_DIR=/app/uploads
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY package.json package-lock.json server.ts tsconfig.json firebase-applet-config.json metadata.json ./
COPY src ./src
RUN mkdir -p /app/uploads && chown -R node:node /app
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD node -e "fetch('http://127.0.0.1:3000/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["npx", "tsx", "server.ts"]
