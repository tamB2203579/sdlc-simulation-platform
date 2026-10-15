import { SiteHeader } from "@/components/common/site-header";
import { ScrollHint } from "@/components/common/scroll-hint";
import { HeroSection } from "@/components/step1/hero-section";
import { WorkflowPanel } from "@/components/step1/workflow-panel";
import { SpecificationInput } from "@/components/step1/specification-input";

const WORKSPACE_ID = "workspace";

/**
 * Home / intake screen (Step 1). Normal document scrolling: a full-height hero,
 * then the workflow + specification workspace below with comfortable spacing.
 */
export default function HomePage() {
  return (
    <div className="bg-app-surface min-h-[100dvh]">
      <SiteHeader />

      {/* Hero — fills the space under the sticky header */}
      <section className="relative mx-auto flex min-h-[calc(100dvh-4rem)] w-full max-w-6xl flex-col justify-center px-4 sm:px-6">
        <HeroSection />
        <ScrollHint targetId={WORKSPACE_ID} />
      </section>

      {/* Workflow + specification input */}
      <section
        id={WORKSPACE_ID}
        className="mx-auto w-full max-w-6xl scroll-mt-16 px-4 pb-16 pt-10 sm:px-6"
      >
        <div className="grid items-stretch gap-6 lg:h-[calc(100dvh-11rem)] lg:grid-cols-[1.05fr_1.1fr]">
          <WorkflowPanel />
          <SpecificationInput />
        </div>
      </section>
    </div>
  );
}
