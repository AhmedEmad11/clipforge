"use client";

import { useQuery } from "@tanstack/react-query";

import { Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  CLIP_STATUSES,
  RENDER_LABELS,
  RENDER_STATES,
  STATUS_LABELS,
  type QueueFilters,
  type QueueSort,
  type RenderStatus,
} from "@/lib/api/clips";
import { campaignKeys, fetchCampaigns } from "@/lib/api/campaigns";
import { fetchSources, sourceKeys, sourceName } from "@/lib/api/sources";

interface Props {
  filters: QueueFilters;
  onChange: (f: QueueFilters) => void;
}

export function QueueFiltersBar({ filters, onChange }: Props) {
  const sources = useQuery({ queryKey: sourceKeys.list(), queryFn: fetchSources, staleTime: 30_000 });
  const campaigns = useQuery({
    queryKey: campaignKeys.list(null),
    queryFn: () => fetchCampaigns(null),
    staleTime: 30_000,
  });
  const toggleStatus = (s: (typeof CLIP_STATUSES)[number]) => {
    const has = filters.statuses.includes(s);
    onChange({
      ...filters,
      statuses: has ? filters.statuses.filter((x) => x !== s) : [...filters.statuses, s],
    });
  };
  return (
    <div className="space-y-3" role="search" aria-label="Review filters">
      <div className="space-y-1">
        <Label htmlFor="filter-source">Video</Label>
        <Select
          id="filter-source"
          value={filters.sourceId ?? ""}
          onChange={(e) => onChange({ ...filters, sourceId: e.target.value || null })}
        >
          <option value="">All videos</option>
          {(sources.data ?? []).map((s) => (
            <option key={s.id} value={s.id}>
              {sourceName(s)}
            </option>
          ))}
        </Select>
      </div>
      <div className="space-y-1">
        <Label htmlFor="filter-campaign">Campaign</Label>
        <Select
          id="filter-campaign"
          value={filters.campaignId ?? ""}
          onChange={(e) => onChange({ ...filters, campaignId: e.target.value || null })}
        >
          <option value="">All campaigns</option>
          {(campaigns.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
      </div>
      <fieldset className="space-y-1">
        <legend className="text-sm font-medium">Status</legend>
        <div className="flex flex-wrap gap-x-3 gap-y-1">
          {CLIP_STATUSES.map((s) => (
            <label key={s} className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                checked={filters.statuses.includes(s)}
                onChange={() => toggleStatus(s)}
              />
              {STATUS_LABELS[s]}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label htmlFor="filter-render">Render</Label>
          <Select
            id="filter-render"
            value={filters.renderStates[0] ?? ""}
            onChange={(e) =>
              onChange({ ...filters, renderStates: e.target.value ? [e.target.value as RenderStatus] : [] })
            }
          >
            <option value="">Any</option>
            {RENDER_STATES.map((r) => (
              <option key={r} value={r}>
                {RENDER_LABELS[r]}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="filter-sort">Sort</Label>
          <Select
            id="filter-sort"
            value={filters.sort}
            onChange={(e) => onChange({ ...filters, sort: e.target.value as QueueSort })}
          >
            <option value="score">Best score</option>
            <option value="rank">Rank in video</option>
            <option value="newest">Newest</option>
            <option value="oldest">Oldest</option>
          </Select>
        </div>
      </div>
    </div>
  );
}
