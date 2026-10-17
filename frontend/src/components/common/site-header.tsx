import Image from "next/image";
import Link from "next/link";
import { GlobeIcon, ChevronDownIcon } from "lucide-react";
import { APP_NAME } from "@/lib/constants";

/** GitHub mark — lucide dropped brand icons, so inline the official glyph. */
function GithubMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden
      className={className}
    >
      <path d="M12 .5C5.73.5.5 5.73.5 12a11.5 11.5 0 0 0 7.86 10.92c.57.1.78-.25.78-.55v-2c-3.2.7-3.88-1.37-3.88-1.37-.52-1.33-1.28-1.68-1.28-1.68-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.2 1.77 1.2 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.23-1.28-5.23-5.7 0-1.26.45-2.29 1.19-3.1-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.8 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.84 1.19 3.1 0 4.43-2.69 5.41-5.25 5.69.41.36.78 1.07.78 2.16v3.2c0 .31.21.66.79.55A11.5 11.5 0 0 0 23.5 12C23.5 5.73 18.27.5 12 .5Z" />
    </svg>
  );
}

/**
 * Fixed-position top bar: brand mark + name on the left, language selector and
 * GitHub link on the right. Presentational only.
 */
export function SiteHeader() {
  return (
    <header className="sticky top-0 z-40 w-full border-b border-border/60 bg-background/80 backdrop-blur">
      <div className="mx-auto flex h-16 w-full max-w-6xl items-center justify-between px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2.5">
          <Image
            src="/agora-logo.jpg"
            alt={`${APP_NAME} logo`}
            width={32}
            height={32}
            // multiply blends the logo's light background into the header bar
            className="h-8 w-8 object-contain mix-blend-multiply dark:mix-blend-normal"
            priority
          />
          <span className="font-heading text-xl font-bold tracking-tight">
            {APP_NAME}
          </span>
        </Link>

        <div className="flex items-center gap-3">
          <button
            type="button"
            className="flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-sm text-foreground/80 transition-colors hover:bg-accent"
          >
            <GlobeIcon className="size-4" />
            <span className="font-mono text-xs">English</span>
            <ChevronDownIcon className="size-3.5 opacity-60" />
          </button>
          <a
            href="https://github.com/tamB2203579/sdlc-simulation-platform"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="GitHub repository"
            className="text-foreground/70 transition-colors hover:text-foreground"
          >
            <GithubMark className="size-5" />
          </a>
        </div>
      </div>
    </header>
  );
}
