import { defineConfig } from 'drizzle-kit';
import * as dotenv from 'dotenv';

dotenv.config();

const url = process.env['DATABASE_URL'];
if (!url) throw new Error('DATABASE_URL must be set in .env (e.g. postgres://user:password@localhost:5432/fashionverse).');

export default defineConfig({
  schema: './src/db/schema.ts',
  out: './drizzle',
  dialect: 'postgresql',
  schemaFilter: ['public'],
  dbCredentials: { url, ssl: process.env['DATABASE_SSL'] === 'true' },
  verbose: true,
});
