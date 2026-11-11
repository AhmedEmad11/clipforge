"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { campaignKeys, updateCampaign, type Campaign, type CampaignStatus } from "@/lib/api/campaigns";
import { ApiRequestError, describeApiError } from "@/lib/api/errors";

function isHttpUrl(value: string): boolean {
  try {
    const u = new URL(value);
    return u.protocol === "http:" || u.protocol === "https:";
  } catch {
    return false;
  }
}

/** Name, link, deadline, status, notes and rules text (FR-CMP-01). The link is never fetched. */
export function CampaignFields({ campaign }: { campaign: Campaign }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(campaign.name);
  const [link, setLink] = useState(campaign.link ?? "");
  const [deadline, setDeadline] = useState(campaign.deadline ?? "");
  const [status, setStatus] = useState<CampaignStatus>(campaign.status);
  const [notes, setNotes] = useState(campaign.notes ?? "");
  const [rules, setRules] = useState(campaign.rules_text ?? "");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const nameError = name.trim() ? undefined : "Name is required.";
  const save = useMutation({
    mutationFn: () =>
      updateCampaign(campaign.id, {
        name: name.trim(),
        link: link.trim() || null,
        deadline: deadline || null,
        status,
        notes: notes.trim() || null,
        rules_text: rules.trim() || null,
      }),
    onSuccess: (c) => {
      setError(null);
      setFieldErrors({});
      queryClient.setQueryData(campaignKeys.detail(c.id), c);
      void queryClient.invalidateQueries({ queryKey: campaignKeys.all });
      toast.success("Campaign saved.");
    },
    onError: (err) => {
      if (err instanceof ApiRequestError) setFieldErrors(err.fields);
      setError(describeApiError("Saving the campaign", err));
    },
  });

  const dirty =
    name.trim() !== campaign.name ||
    (link.trim() || null) !== campaign.link ||
    (deadline || null) !== campaign.deadline ||
    status !== campaign.status ||
    (notes.trim() || null) !== (campaign.notes ?? null) ||
    (rules.trim() || null) !== (campaign.rules_text ?? null);

  return (
    <form
      className="space-y-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (!nameError && !save.isPending) save.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="c-name">Name</Label>
          <Input
            id="c-name"
            value={name}
            maxLength={200}
            aria-invalid={!!(nameError || fieldErrors.name)}
            onChange={(e) => setName(e.target.value)}
          />
          {(nameError || fieldErrors.name) && (
            <p role="alert" className="text-destructive text-sm">
              {nameError ?? fieldErrors.name}
            </p>
          )}
        </div>
        <div className="space-y-1">
          <Label htmlFor="c-status">Status</Label>
          <Select id="c-status" value={status} onChange={(e) => setStatus(e.target.value as CampaignStatus)}>
            <option value="active">Active</option>
            <option value="ended">Ended</option>
          </Select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="c-link">Link (stored, never opened by ClipForge)</Label>
          <Input
            id="c-link"
            type="url"
            inputMode="url"
            placeholder="https://"
            value={link}
            aria-invalid={!!fieldErrors.link}
            onChange={(e) => setLink(e.target.value)}
          />
          {fieldErrors.link && (
            <p role="alert" className="text-destructive text-sm">
              {fieldErrors.link}
            </p>
          )}
          {campaign.link && isHttpUrl(campaign.link) && (
            <a href={campaign.link} target="_blank" rel="noreferrer noopener" className="text-xs underline">
              Open the saved link in a new tab
            </a>
          )}
        </div>
        <div className="space-y-1">
          <Label htmlFor="c-deadline">Deadline</Label>
          <Input id="c-deadline" type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} />
        </div>
      </div>
      <div className="space-y-1">
        <Label htmlFor="c-rules">Rules text</Label>
        <Textarea
          id="c-rules"
          rows={8}
          value={rules}
          maxLength={100000}
          onChange={(e) => setRules(e.target.value)}
        />
        <p className="text-muted-foreground text-xs">
          Paste the campaign brief here. Detection and the checklist draft read this text and your TXT and MD
          files.
        </p>
      </div>
      <div className="space-y-1">
        <Label htmlFor="c-notes">Notes</Label>
        <Textarea
          id="c-notes"
          rows={3}
          value={notes}
          maxLength={20000}
          onChange={(e) => setNotes(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
      <Button type="submit" disabled={!dirty || !!nameError || save.isPending}>
        {save.isPending ? "Saving..." : "Save campaign"}
      </Button>
    </form>
  );
}
