import { randomBytes } from 'crypto';
import { mkdir, writeFile } from 'fs/promises';
import path from 'path';

// Uploaded images live on local disk (a Docker volume in production) and are served at /uploads.
export const UPLOAD_DIR = path.resolve(process.env.UPLOAD_DIR || 'uploads');
export const UPLOAD_URL_PREFIX = '/uploads/';
export const MAX_UPLOAD_BYTES = 7 * 1024 * 1024;

const UPLOAD_URL_PATTERN = /^\/uploads\/[a-f0-9]{32}\.(jpg|png|webp|gif)$/;

export class UploadError extends Error {}

/** Detect the image type from its first bytes; the client's declared type is not trusted. */
function sniffImage(buf: Buffer): 'jpg' | 'png' | 'webp' | 'gif' | null {
  if (buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) return 'jpg';
  if (buf.length >= 8 && buf.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))) {
    return 'png';
  }
  if (buf.length >= 12 && buf.toString('ascii', 0, 4) === 'RIFF' && buf.toString('ascii', 8, 12) === 'WEBP') {
    return 'webp';
  }
  if (buf.length >= 6 && ['GIF87a', 'GIF89a'].includes(buf.toString('ascii', 0, 6))) return 'gif';
  return null;
}

/** Save a base64 data URL ("data:image/...;base64,...") or bare base64 string. Returns its public URL. */
export async function saveImageUpload(data: unknown): Promise<string> {
  if (typeof data !== 'string' || !data) throw new UploadError('An image is required.');
  const base64 = data.startsWith('data:') ? data.slice(data.indexOf(',') + 1) : data;
  const buf = Buffer.from(base64, 'base64');
  if (buf.length === 0) throw new UploadError('The image is empty.');
  if (buf.length > MAX_UPLOAD_BYTES) throw new UploadError('Images must be 7 MB or smaller.');
  const ext = sniffImage(buf);
  if (!ext) throw new UploadError('Only JPEG, PNG, WebP or GIF images are supported.');

  const name = `${randomBytes(16).toString('hex')}.${ext}`;
  await mkdir(UPLOAD_DIR, { recursive: true });
  await writeFile(path.join(UPLOAD_DIR, name), buf, { flag: 'wx' });
  return `${UPLOAD_URL_PREFIX}${name}`;
}

/** True for URLs produced by saveImageUpload. */
export function isUploadUrl(url: unknown): url is string {
  return typeof url === 'string' && UPLOAD_URL_PATTERN.test(url);
}
