/** Fixed English display names; backend role codes and custom names stay unchanged. */
const ROLE_LABELS: Record<string, string> = {
  customer: "Customer",
  ba: "Business Analyst",
  business_analyst: "Business Analyst",
  domain_expert: "Domain Expert",
  product_manager: "Product Manager",
  software_architect: "Software Architect",
  qa_lead: "QA Lead",
  participant: "Participant",
};

export function roleLabel(role: string | null | undefined): string {
  const normalized = (role ?? "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (!normalized) return "Participant";
  return Object.hasOwn(ROLE_LABELS, normalized) ? ROLE_LABELS[normalized] : (role ?? "Participant");
}
