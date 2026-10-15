import { SiteHeader } from "@/components/common/site-header";
import { ScrollHint } from "@/components/common/scroll-hint";
import { HeroSection } from "@/components/step1/hero-section";
import { WorkflowPanel } from "@/components/step1/workflow-panel";
import { SpecificationInput } from "@/components/step1/specification-input";

/**
 * Home / intake screen (Step 1). On load the hero fills the viewport; the
 * workflow + specification panels are revealed as the user scrolls down.
 */
export default function HomePage() {
  return (
    <>
      <SiteHeader />
      <main className="mx-auto w-full max-w-6xl px-4 sm:px-6">
        {/* Hero — sized to fill the space under the sticky header */}
        <section className="flex min-h-[calc(100vh-4rem)] flex-col justify-center pt-6">
          <HeroSection />
          <ScrollHint />
        </section>

        {/* Workflow + Specification input */}
        <section className="grid gap-6 pb-16 lg:grid-cols-2">
          <WorkflowPanel />
          <SpecificationInput />
        </section>
      </main>
    </>
  );
}
