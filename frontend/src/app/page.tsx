import { SiteHeader } from "@/components/common/site-header";
import { ScrollHint } from "@/components/common/scroll-hint";
import { HeroSection } from "@/components/step1/hero-section";
import { WorkflowPanel } from "@/components/step1/workflow-panel";
import { SpecificationInput } from "@/components/step1/specification-input";

const WORKSPACE_ID = "workspace";

/**
 * Home / intake screen (Step 1). A scroll-snapping container shows two
 * full-height screens: the hero, then the workflow + specification workspace.
 * `scroll-pt-16` offsets the snap for the sticky header so nothing is clipped.
 */
export default function HomePage() {
  return (
    <div className="bg-app-surface h-[100dvh] snap-y snap-mandatory overflow-y-auto scroll-smooth scroll-pt-16">
      <SiteHeader />

      {/* Screen 1 — hero */}
      <section className="relative snap-start">
        <div className="mx-auto flex min-h-[calc(100dvh-4rem)] w-full max-w-6xl flex-col justify-center px-4 sm:px-6">
          <HeroSection />
        </div>
        <ScrollHint targetId={WORKSPACE_ID} />
      </section>

      {/* Screen 2 — workflow + specification input */}
      <section id={WORKSPACE_ID} className="snap-start">
        <div className="mx-auto grid min-h-[calc(100dvh-4rem)] w-full max-w-6xl items-stretch gap-6 px-4 py-6 sm:px-6 lg:h-[calc(100dvh-4rem)] lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
          <WorkflowPanel />
          <SpecificationInput />
        </div>
      </section>
    </div>
  );
}
