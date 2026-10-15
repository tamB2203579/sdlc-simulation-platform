import Image from "next/image";

/**
 * Top hero panel. On first load this fills the viewport; the workflow +
 * specification panels sit below and are revealed on scroll.
 */
export function HeroSection() {
  return (
    <section className="rounded-3xl border border-border/60 bg-gradient-to-br from-accent/60 via-card to-card p-8 shadow-sm sm:p-12">
      <div className="grid items-center gap-8 lg:grid-cols-2">
        <div className="space-y-5">
          <h1 className="font-heading text-4xl font-extrabold leading-[1.05] tracking-tight sm:text-5xl">
            From Simple Ideas to
            <br />
            <span className="text-gradient-brand">Software Reality</span>
          </h1>
          <p className="font-heading text-lg font-semibold text-foreground sm:text-xl">
            Autonomous Multi-Agent SDLC Specification Engine
          </p>
          <p className="max-w-md text-balance text-muted-foreground">
            Simulate stakeholder dynamics through multi-agent interactions to
            resolve requirement trade-offs and deliver verified software
            specifications.
          </p>
        </div>

        <div className="rounded-2xl border border-border/60 bg-card p-6 shadow-sm">
          <Image
            src="/agora-logo.jpg"
            alt="Multi-agent SDLC simulation"
            width={560}
            height={380}
            className="mx-auto h-auto w-full max-w-md object-contain"
            priority
          />
        </div>
      </div>
    </section>
  );
}
