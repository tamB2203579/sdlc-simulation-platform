"use client";

/**
 * Requirements under review as a filterable table: one row per requirement with its criticality,
 * review status and verification errors. Clicking a row selects it and opens its review card
 * (decisions, refine, ask) right under the row.
 */

import { Fragment, type ReactNode } from "react";
import { ChevronDown, ChevronRight, TriangleAlert } from "lucide-react";

import type { RequirementReviewStatus } from "@/api/report";
import { ReviewStatusBadge } from "@/components/step5/review-status";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export interface RequirementRow {
  id: string;
  title?: string;
  statement?: string;
  /** must / should / could, when the requirement records one. */
  priority?: string;
  status: RequirementReviewStatus;
  errors: number;
  warnings: number;
}

export interface RequirementFilters {
  status: RequirementReviewStatus | "all";
  verify: "all" | "errors" | "clean";
  priority: string;
}

export const NO_FILTERS: RequirementFilters = { status: "all", verify: "all", priority: "all" };

const STATUSES: RequirementReviewStatus[] = ["pending", "approved", "needs_change", "rejected"];

export function matchesFilters(row: RequirementRow, filters: RequirementFilters): boolean {
  if (filters.status !== "all" && row.status !== filters.status) return false;
  if (filters.verify === "errors" && row.errors === 0) return false;
  if (filters.verify === "clean" && row.errors > 0) return false;
  if (filters.priority !== "all" && (row.priority ?? "") !== filters.priority) return false;
  return true;
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
      <span className="font-mono text-[10px] uppercase tracking-widest">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-8 rounded-md border border-border bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-primary/30"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function RequirementsTable({
  rows,
  total,
  priorities,
  filters,
  onFiltersChange,
  selectedId,
  onSelect,
  checked,
  onCheckedChange,
  renderDetail,
}: {
  /** Rows that pass the filters, in document order. */
  rows: RequirementRow[];
  /** All reviewable requirements, for the "n of m" count. */
  total: number;
  /** Criticality values present in the document. */
  priorities: string[];
  filters: RequirementFilters;
  onFiltersChange: (next: RequirementFilters) => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
  checked: ReadonlySet<string>;
  /** Absent when the baseline is locked. */
  onCheckedChange?: (id: string, on: boolean) => void;
  renderDetail: (id: string) => ReactNode;
}) {
  const { t } = useT();
  const all = { value: "all", label: t("step5.table.all") };
  const filtered = filters.status !== "all" || filters.verify !== "all" || filters.priority !== "all";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-border/80 bg-card px-4 py-2.5 ring-1 ring-foreground/5">
        <FilterSelect
          label={t("step5.table.status")}
          value={filters.status}
          options={[all, ...STATUSES.map((s) => ({ value: s, label: t(`step5.status.${s}`) }))]}
          onChange={(value) => onFiltersChange({ ...filters, status: value as RequirementFilters["status"] })}
        />
        <FilterSelect
          label={t("step5.table.verify")}
          value={filters.verify}
          options={[
            all,
            { value: "errors", label: t("step5.table.withErrors") },
            { value: "clean", label: t("step5.table.noErrors") },
          ]}
          onChange={(value) => onFiltersChange({ ...filters, verify: value as RequirementFilters["verify"] })}
        />
        <FilterSelect
          label={t("step5.table.criticality")}
          value={filters.priority}
          options={[all, ...priorities.map((p) => ({ value: p, label: p.toUpperCase() }))]}
          onChange={(value) => onFiltersChange({ ...filters, priority: value })}
        />
        <span className="ml-auto font-mono text-[10px] text-muted-foreground">
          {t("step5.table.count", { shown: rows.length, total })}
        </span>
        {filtered ? (
          <button
            type="button"
            onClick={() => onFiltersChange(NO_FILTERS)}
            className="text-xs text-primary underline-offset-4 hover:underline"
          >
            {t("step5.table.clear")}
          </button>
        ) : null}
      </div>

      <div className="overflow-hidden rounded-xl border border-border/80 bg-card ring-1 ring-foreground/5">
        <table className="w-full table-fixed border-collapse text-sm">
          <thead className="bg-muted/40 font-mono text-[10px] uppercase tracking-widest text-muted-foreground">
            <tr>
              <th className="w-9 px-2 py-2" aria-label={t("step5.table.select")} />
              <th className="w-24 px-2 py-2 text-left font-medium">{t("step5.table.id")}</th>
              <th className="px-2 py-2 text-left font-medium">{t("step5.table.requirement")}</th>
              <th className="w-20 px-2 py-2 text-left font-medium">{t("step5.table.criticality")}</th>
              <th className="w-28 px-2 py-2 text-left font-medium">{t("step5.table.status")}</th>
              <th className="w-24 px-2 py-2 text-left font-medium">{t("step5.table.verify")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-xs text-muted-foreground">
                  {t("step5.table.empty")}
                </td>
              </tr>
            ) : null}
            {rows.map((row) => {
              const open = row.id === selectedId;
              return (
                <Fragment key={row.id}>
                  <tr
                    id={`review-${row.id}`}
                    onClick={() => onSelect(open ? "" : row.id)}
                    aria-expanded={open}
                    className={cn(
                      "cursor-pointer border-t border-border/60 align-top transition-colors hover:bg-muted/40",
                      open && "bg-primary/5",
                    )}
                  >
                    <td className="px-2 py-2.5 text-center" onClick={(event) => event.stopPropagation()}>
                      {onCheckedChange ? (
                        <input
                          type="checkbox"
                          aria-label={t("step5.table.selectOne", { id: row.id })}
                          checked={checked.has(row.id)}
                          onChange={(event) => onCheckedChange(row.id, event.target.checked)}
                          className="size-3.5 accent-primary"
                        />
                      ) : null}
                    </td>
                    <td className="px-2 py-2.5">
                      <span className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-primary">
                        {open ? <ChevronDown className="size-3" aria-hidden /> : <ChevronRight className="size-3" aria-hidden />}
                        {row.id}
                      </span>
                    </td>
                    <td className="px-2 py-2.5">
                      {row.title ? <p className="truncate font-medium">{row.title}</p> : null}
                      <p className={cn("text-xs text-muted-foreground", open ? "" : "line-clamp-2")}>{row.statement}</p>
                    </td>
                    <td className="px-2 py-2.5 font-mono text-[11px] uppercase">{row.priority || "—"}</td>
                    <td className="px-2 py-2.5">
                      <ReviewStatusBadge status={row.status} />
                    </td>
                    <td className="px-2 py-2.5">
                      {row.errors > 0 ? (
                        <span className="inline-flex items-center gap-1 rounded bg-destructive/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-destructive">
                          <TriangleAlert className="size-3" aria-hidden />
                          {row.errors}
                        </span>
                      ) : row.warnings > 0 ? (
                        <span className="font-mono text-[10px] text-amber-600 dark:text-amber-400">
                          {t("step5.table.warnings", { count: row.warnings })}
                        </span>
                      ) : (
                        <span className="font-mono text-[10px] text-chart-3">OK</span>
                      )}
                    </td>
                  </tr>
                  {open ? (
                    <tr className="border-t border-border/40 bg-muted/20">
                      <td colSpan={6} className="p-3">
                        {renderDetail(row.id)}
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
