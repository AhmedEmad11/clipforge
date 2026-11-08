"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PLATFORM_LABELS, PLATFORMS, type Platform, type PostLink } from "@/lib/api/clips";
import { dateOnly, todayIso, validatePostedDate, validatePostUrl } from "@/lib/post-link";

export interface PostLinkValues {
  platform: Platform;
  url: string;
  posted_at: string;
}

interface FormProps {
  clipId: string;
  initial?: PostLink;
  submitLabel: string;
  pending: boolean;
  error?: string | null;
  onSubmit: (v: PostLinkValues) => void;
  onCancel?: () => void;
}

/** Add or edit a post link. Links are typed in by hand and never opened by the app. */
export function PostLinkForm({
  clipId,
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onCancel,
}: FormProps) {
  const [platform, setPlatform] = useState<Platform>(initial?.platform ?? "tiktok");
  const [url, setUrl] = useState(initial?.url ?? "");
  const [date, setDate] = useState(initial ? dateOnly(initial.posted_at) : todayIso());
  const [errors, setErrors] = useState<{ url?: string; date?: string }>({});
  const id = `${clipId}-${initial?.id ?? "new"}`;

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const next = { url: validatePostUrl(url) ?? undefined, date: validatePostedDate(date) ?? undefined };
    setErrors(next);
    if (next.url || next.date) return;
    onSubmit({ platform, url: url.trim(), posted_at: date });
  };

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label={initial ? "Edit post link" : "Add post link"}
      className="space-y-2"
    >
      <div className="flex flex-wrap items-start gap-2">
        <div className="space-y-1">
          <Label htmlFor={`pl-platform-${id}`}>Platform</Label>
          <Select
            id={`pl-platform-${id}`}
            value={platform}
            onChange={(e) => setPlatform(e.target.value as Platform)}
          >
            {PLATFORMS.map((p) => (
              <option key={p} value={p}>
                {PLATFORM_LABELS[p]}
              </option>
            ))}
          </Select>
        </div>
        <div className="min-w-56 flex-1 space-y-1">
          <Label htmlFor={`pl-url-${id}`}>Link</Label>
          <Input
            id={`pl-url-${id}`}
            type="url"
            inputMode="url"
            placeholder="https://..."
            value={url}
            aria-invalid={!!errors.url}
            aria-describedby={errors.url ? `pl-url-err-${id}` : undefined}
            onChange={(e) => setUrl(e.target.value)}
          />
          {errors.url && (
            <p id={`pl-url-err-${id}`} role="alert" className="text-destructive text-xs">
              {errors.url}
            </p>
          )}
        </div>
        <div className="space-y-1">
          <Label htmlFor={`pl-date-${id}`}>Posted on</Label>
          <Input
            id={`pl-date-${id}`}
            type="date"
            value={date}
            aria-invalid={!!errors.date}
            onChange={(e) => setDate(e.target.value)}
          />
          {errors.date && (
            <p role="alert" className="text-destructive text-xs">
              {errors.date}
            </p>
          )}
        </div>
      </div>
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={pending}>
          {pending ? "Saving..." : submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

interface ListProps {
  clipId: string;
  links: PostLink[];
  pending: boolean;
  error: string | null;
  /** Reject to keep the form open; the error text comes from `error`. */
  onAdd: (v: PostLinkValues) => Promise<unknown>;
  onEdit: (id: string, v: PostLinkValues) => Promise<unknown>;
  onDelete: (id: string) => void;
}

export function PostLinks({ clipId, links, pending, error, onAdd, onEdit, onDelete }: ListProps) {
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  return (
    <div className="space-y-2">
      {links.length > 0 && (
        <ul aria-label="Post links" className="space-y-1">
          {links.map((l) =>
            editing === l.id ? (
              <li key={l.id}>
                <PostLinkForm
                  clipId={clipId}
                  initial={l}
                  submitLabel="Save link"
                  pending={pending}
                  error={error}
                  onCancel={() => setEditing(null)}
                  onSubmit={(v) => {
                    onEdit(l.id, v).then(
                      () => setEditing(null),
                      () => undefined,
                    );
                  }}
                />
              </li>
            ) : (
              <li key={l.id} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">{PLATFORM_LABELS[l.platform]}</span>
                {/* The URL is shown as text, never fetched; opening it is the owner's own click. */}
                <a
                  href={l.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="min-w-0 break-all underline"
                >
                  {l.url}
                </a>
                <span className="text-muted-foreground text-xs">{dateOnly(l.posted_at)}</span>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Edit ${PLATFORM_LABELS[l.platform]} link`}
                  onClick={() => setEditing(l.id)}
                >
                  Edit
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Delete ${PLATFORM_LABELS[l.platform]} link`}
                  onClick={() => onDelete(l.id)}
                >
                  Delete
                </Button>
              </li>
            ),
          )}
        </ul>
      )}
      {adding ? (
        <PostLinkForm
          clipId={clipId}
          submitLabel="Add link"
          pending={pending}
          error={error}
          onCancel={() => setAdding(false)}
          onSubmit={(v) => {
            onAdd(v).then(
              () => setAdding(false),
              () => undefined,
            );
          }}
        />
      ) : (
        <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
          Add post link
        </Button>
      )}
    </div>
  );
}
