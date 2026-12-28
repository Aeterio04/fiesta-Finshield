import { PrimitivesSection } from "./PrimitivesSection";
import { DomainSection } from "./DomainSection";

export default function ComponentsGalleryPage() {
  return (
    <div className="space-y-8">
      <div>
        <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
          Component gallery
        </h1>
        <p className="mt-1 type-body text-ink-muted prose-measure">
          Development reference for FinShield design tokens, primitives, charts, and domain components.
        </p>
      </div>

      <DomainSection />
      <PrimitivesSection />
    </div>
  );
}
