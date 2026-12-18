// Must be the first import: route modules connect to the database as soon as they are imported.
import 'dotenv/config';
import express from 'express';
import path from 'path';
import { fileURLToPath } from 'url';
import { createServer as createViteServer } from 'vite';
import { authRouter } from './src/routes/authRoutes.ts';
import { socialRouter } from './src/routes/socialRoutes.ts';
import { fashionRouter } from './src/routes/fashionRoutes.ts';
import { marketplaceRouter } from './src/routes/marketplaceRoutes.ts';
import { monetizationRouter } from './src/routes/monetizationRoutes.ts';
import { aiRouter } from './src/routes/aiRoutes.ts';
import { adminRouter } from './src/routes/adminRoutes.ts';
import { mediaRouter } from './src/routes/mediaRoutes.ts';
import { sessionRouter } from './src/routes/sessionRoutes.ts';
import { shopLookRouter } from './src/routes/shopLookRoutes.ts';
import { fitRouter } from './src/routes/fitRoutes.ts';
import { fitIntelRouter } from './src/routes/fitIntelRoutes.ts';
import { occasionRouter } from './src/routes/occasionRoutes.ts';
import { pollRouter } from './src/routes/pollRoutes.ts';
import { resaleRouter } from './src/routes/resaleRoutes.ts';
import { assistantRouter } from './src/routes/assistantRoutes.ts';
import { listingRouter } from './src/routes/listingRoutes.ts';
import { UPLOAD_DIR } from './src/services/uploadService.ts';
import { aiRateLimiter, writeRateLimiter } from './src/middleware/rateLimit.ts';
import { fashionVerseOpenApiSpec } from './src/lib/openapi.ts';


const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

async function startServer() {
  const app = express();
  // Only believe X-Forwarded-For when the operator says a reverse proxy sits in front (TRUST_PROXY=1 = one hop).
  // Otherwise any client could spoof the header and dodge per-IP rate limits.
  const trustProxy = process.env.TRUST_PROXY?.trim();
  app.set('trust proxy', trustProxy ? (/^\d+$/.test(trustProxy) ? Number(trustProxy) : trustProxy) : false);
  const port = Number(process.env.PORT || 3000);

  app.use(
    express.json({
      limit: '10mb',
      // Keep the exact bytes for signed webhooks: the HMAC must be checked against what was sent, not re-serialised JSON.
      verify: (req, _res, buf) => {
        if ((req as { url?: string }).url?.startsWith('/api/v1/payments/webhook')) {
          (req as { rawBody?: Buffer }).rawBody = Buffer.from(buf);
        }
      },
    }),
  );
  app.use(express.urlencoded({ extended: true, limit: '10mb' }));

  // User-uploaded images (profile pictures, stories). File names are random and never reused.
  app.use(
    '/uploads',
    express.static(UPLOAD_DIR, {
      immutable: true,
      maxAge: '30d',
      setHeaders: (res) => res.setHeader('X-Content-Type-Options', 'nosniff'),
    }),
    (_req: express.Request, res: express.Response) => res.status(404).end(),
  );

  // Health check & API Documentation
  app.get('/api/health', (_req, res) => {
    res.json({ status: 'ok', service: 'fashionverse-api' });
  });
  app.get('/api/v1/docs', (_req, res) => {
    res.json(fashionVerseOpenApiSpec);
  });

  // Apply sliding-window rate limits to write operations and AI routes
  app.use('/api/v1', (req, res, next) => {
    if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(req.method)) {
      writeRateLimiter(req, res, next);
      return;
    }
    next();
  });

  // Modular REST API v1
  app.use('/api/v1/auth', sessionRouter);
  app.use('/api/v1/auth', authRouter);
  app.use('/api/v1', authRouter);
  app.use('/api/v1', socialRouter);
  app.use('/api/v1', fashionRouter);
  app.use('/api/v1', marketplaceRouter);
  app.use('/api/v1', monetizationRouter);
  app.use('/api/v1', mediaRouter);
  app.use('/api/v1', shopLookRouter);
  app.use('/api/v1', fitRouter);
  app.use('/api/v1', fitIntelRouter);
  app.use('/api/v1', occasionRouter);
  app.use('/api/v1', pollRouter);
  app.use('/api/v1', resaleRouter);
  app.use('/api/v1', assistantRouter);
  app.use('/api/v1', listingRouter);
  app.use('/api/v1/ai', aiRateLimiter, aiRouter);
  app.use('/api/v1/admin', adminRouter);

  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.resolve(__dirname, 'dist');
    app.use(express.static(distPath));
    app.get('*', (_req, res) => {
      res.sendFile(path.join(distPath, 'index.html'));
    });
  }

  app.listen(port, '0.0.0.0', () => {
    console.log(`FashionVerse server running at http://0.0.0.0:${port}`);
  });
}

startServer().catch((err) => {
  console.error('Server failed to start:', err);
  process.exit(1);
});
