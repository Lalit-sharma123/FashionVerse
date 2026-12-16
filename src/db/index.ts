import { drizzle } from 'drizzle-orm/node-postgres';
import { Pool } from 'pg';
import * as schema from './schema.ts';

declare global {
  var _postgresPool: Pool | undefined;
}

/** Connection string for your PostgreSQL server, e.g. postgres://fashionverse:secret@localhost:5432/fashionverse */
export function databaseUrl(): string {
  const url = process.env['DATABASE_URL'];
  if (!url) {
    throw new Error('DATABASE_URL is not set. Add it to .env, e.g. postgres://user:password@localhost:5432/fashionverse');
  }
  return url;
}

export const createPool = () => {
  if (!global._postgresPool) {
    global._postgresPool = new Pool({
      connectionString: databaseUrl(),
      // Set DATABASE_SSL=true for servers that require TLS (most managed Postgres services).
      ssl: process.env['DATABASE_SSL'] === 'true' ? { rejectUnauthorized: false } : undefined,
      max: Number(process.env['DATABASE_POOL_MAX'] || 10),
      connectionTimeoutMillis: 15000,
    });

    global._postgresPool.on('error', (err) => {
      console.error('Unexpected error on idle PostgreSQL client:', err);
    });
  }
  return global._postgresPool;
};

const pool = createPool();
export const db = drizzle(pool, { schema });
