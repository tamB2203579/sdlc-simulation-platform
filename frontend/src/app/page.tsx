import { SiteHeader } from "@/components/common/site-header";
import { ScrollHint } from "@/components/common/scroll-hint";
import { HeroSection } from "@/components/home/hero-section";
import { WorkflowPanel } from "@/components/home/workflow-panel";
import { SpecificationInput } from "@/components/home/specification-input";
import { ProjectHistory } from "@/components/home/project-history";

const WORKSPACE_ID = "workspace";

/** Home / intake screen: a full-height hero, then the workflow + specification workspace and the project history. */
export default function HomePage() {
  return (
    <div className="bg-app-surface min-h-[100dvh]">
      <SiteHeader />

      {/* Hero — fills the space under the sticky header */}
      <section className="relative mx-auto flex min-h-[calc(100dvh-4rem)] w-full max-w-6xl flex-col justify-center px-4 pt-12 pb-28 sm:px-6 sm:pt-20 sm:pb-44">
        <HeroSection />
        <ScrollHint targetId={WORKSPACE_ID} />
      </section>

      {/* At least one screen tall so scrolling to the end never shows the hero's blank lower half. */}
      <div className="min-h-[calc(100dvh-4rem)]">
        <section id={WORKSPACE_ID} className="mx-auto w-full max-w-6xl scroll-mt-20 px-4 pt-6 pb-6 sm:px-6">
          <div className="grid items-stretch gap-6 lg:grid-cols-[4fr_6fr]">
            <WorkflowPanel />
            <SpecificationInput />
          </div>
        </section>

        <section className="mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
          <ProjectHistory />
        </section>
      </div>
    </div>
  );
}
