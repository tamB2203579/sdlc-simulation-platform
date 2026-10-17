import Image from "next/image";
import { SparklesIcon } from "lucide-react";

/**
 * Top hero panel. Fills the viewport on first load; the workspace sits below
 * and is revealed on scroll.
 */
export function HeroSection() {
  return (
    <div className="grid items-center gap-10 lg:grid-cols-[1.1fr_0.9fr]">
      <div className="space-y-6">
        <span className="animate-fade-up inline-flex items-center gap-2 rounded-full border border-border bg-card/70 px-3 py-1 font-mono text-xs text-muted-foreground backdrop-blur">
          <SparklesIcon className="size-3.5 text-brand-secondary" />
          Multi-agent requirements engineering
        </span>

        <h1 className="animate-fade-up delay-100 font-heading text-4xl font-extrabold leading-[1.18] tracking-tight sm:text-5xl">
          <span className="block sm:whitespace-nowrap">
            From Simple Ideas to
          </span>
          {/* pb keeps the descender of "y" from being clipped by background-clip:text */}
          <span className="block pb-1.5 text-gradient-brand">
            Software Reality
          </span>
        </h1>

        <p className="animate-fade-up delay-200 font-heading text-lg font-semibold text-foreground sm:text-xl">
          Autonomous Multi-Agent SDLC Specification Engine
        </p>

        <p className="animate-fade-up delay-200 max-w-md text-pretty leading-relaxed text-muted-foreground">
          Simulate stakeholder dynamics through multi-agent interactions to
          resolve requirement trade-offs and deliver verified software
          specifications.
        </p>
      </div>

      <div className="animate-fade-up delay-300 relative">
        {/* soft brand glow */}
        <div
          aria-hidden
          className="bg-gradient-brand absolute inset-6 -z-10 rounded-[2rem] opacity-20 blur-3xl"
        />
        <div className="rounded-3xl border border-border/60 bg-card/80 p-8 shadow-xl shadow-brand-primary/5 backdrop-blur">
          <Image
            src="/agora-logo.jpg"
            alt="Multi-agent SDLC simulation"
            width={560}
            height={380}
            className="mx-auto h-auto w-full max-w-md object-contain mix-blend-multiply dark:mix-blend-normal"
            priority
          />
        </div>
      </div>
    </div>
  );
}
