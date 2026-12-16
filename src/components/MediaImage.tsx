import { useState } from 'react';
import { Sparkles } from 'lucide-react';

interface MediaImageProps {
  src?: string;
  alt: string;
  className?: string;
  fallbackLabel?: string;
  /** Avatar fallback: just the initial, centred, with no padding (fits any small circle). */
  variant?: 'media' | 'avatar';
}

export function MediaImage({ src, alt, className = '', fallbackLabel, variant = 'media' }: MediaImageProps) {
  const [failed, setFailed] = useState(false);

  if ((!src || failed) && variant === 'avatar') {
    return (
      <span
        className={`flex items-center justify-center bg-gradient-to-br from-violet-200 to-rose-200 dark:from-violet-900 dark:to-rose-900 text-violet-900 dark:text-violet-100 font-semibold uppercase [container-type:size] ${className}`}
        role="img"
        aria-label={alt}
      >
        <span className="text-[45cqh] leading-none">{(fallbackLabel || alt || '?').slice(0, 1)}</span>
      </span>
    );
  }

  if (!src || failed) {
    return (
      <div
        className={`flex flex-col items-center justify-center bg-gradient-to-br from-[#EDE7DD] via-[#E5DDD0] to-[#D6CCBD] dark:from-zinc-900 dark:via-zinc-800 dark:to-zinc-900 text-[#5D574F] dark:text-zinc-400 p-6 text-center ${className}`}
        role="img"
        aria-label={alt}
      >
        <Sparkles className="w-6 h-6 mb-2 opacity-60" strokeWidth={1.5} />
        <span className="font-editorial text-lg tracking-wide">{fallbackLabel || alt}</span>
      </div>
    );
  }

  return (
    <img
      src={src}
      alt={alt}
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      className={className}
    />
  );
}
