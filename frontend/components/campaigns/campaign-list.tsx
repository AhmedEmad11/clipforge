"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  campaignKeys,
  createCampaign,
  fetchCampaigns,
  formatDeadline,
  type CampaignStatus,
} from "@/lib/api/campaigns";
import { ApiRequestError, describeApiError } from "@/lib/api/errors";

function NewCampaignForm() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [link, setLink] = useState("");
  const [deadline, setDeadline] = useState("");
  const [touched, setTouched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const nameError = name.trim() ? undefined : "Name is required.";

  const create = useMutation({
    mutationFn: () =>
      createCampaign({
        name: name.trim(),
        link: link.trim() || null,
        deadline: deadline || null,
        status: "active",
      }),
    onSuccess: (c) => {
      void queryClient.invalidateQueries({ queryKey: campaignKeys.all });
      toast.success(`Created ${c.name}. Add its rules, checklist and watermark.`);
      router.push(`/campaigns/${c.id}`);
    },
    onError: (err) => {
      if (err instanceof ApiRequestError) setFieldErrors(err.fields);
      setError(
        err instanceof ApiRequestError && err.status === 409
          ? `${err.message} Pick a different name, or open the existing campaign from the list.`
          : describeApiError("Creating the campaign", err),
      );
    },
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>New campaign</CardTitle>
        <CardDescription>
          Only the name is required. Rules, files, checklist and watermark come next.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="space-y-3"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            setError(null);
            setFieldErrors({});
            if (!nameError && !create.isPending) create.mutate();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="space-y-1">
              <Label htmlFor="new-name">Name</Label>
              <Input
                id="new-name"
                value={name}
                maxLength={200}
                aria-invalid={touched && !!nameError}
                onChange={(e) => setName(e.target.value)}
                onBlur={() => setTouched(true)}
              />
              {touched && (nameError ?? fieldErrors.name) && (
                <p role="alert" className="text-destructive text-sm">
                  {nameError ?? fieldErrors.name}
                </p>
              )}
            </div>
            <div className="space-y-1">
              <Label htmlFor="new-link">Link (optional)</Label>
              <Input
                id="new-link"
                type="url"
                inputMode="url"
                placeholder="https://"
                value={link}
                onChange={(e) => setLink(e.target.value)}
              />
              {fieldErrors.link && (
                <p role="alert" className="text-destructive text-sm">
                  {fieldErrors.link}
                </p>
              )}
            </div>
            <div className="space-y-1">
              <Label htmlFor="new-deadline">Deadline (optional)</Label>
              <Input
                id="new-deadline"
                type="date"
                value={deadline}
                onChange={(e) => setDeadline(e.target.value)}
              />
            </div>
          </div>
          {error && (
            <p role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? "Creating..." : "Create campaign"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function CampaignList() {
  const [status, setStatus] = useState<CampaignStatus | null>(null);
  const list = useQuery({ queryKey: campaignKeys.list(status), queryFn: () => fetchCampaigns(status) });

  let body: React.ReactNode;
  if (list.isError) {
    body = (
      <div className="space-y-2">
        <p role="alert" className="text-destructive text-sm">
          {describeApiError("Loading the campaigns", list.error)}
        </p>
        <Button variant="outline" onClick={() => list.refetch()}>
          Try again
        </Button>
      </div>
    );
  } else if (list.isPending) {
    body = <p className="text-muted-foreground text-sm">Loading...</p>;
  } else if (list.data.length === 0) {
    body = (
      <div className="rounded-md border border-dashed p-8 text-center">
        <p className="font-medium">{status ? "No campaigns with this status." : "No campaigns yet."}</p>
        <p className="text-muted-foreground text-sm">
          {status
            ? "Show all statuses to see the rest."
            : "Create one below, or drop a video in inbox/campaign/<name>/."}
        </p>
      </div>
    );
  } else {
    body = (
      <ul aria-label="Campaigns" className="divide-y rounded-md border">
        {list.data.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3 p-3">
            <Link
              href={`/campaigns/${c.id}`}
              className="min-w-0 flex-1 font-medium break-words hover:underline"
            >
              {c.name}
            </Link>
            <Badge variant={c.status === "active" ? "success" : "secondary"}>
              {c.status === "active" ? "Active" : "Ended"}
            </Badge>
            <span className="text-muted-foreground text-sm">{formatDeadline(c.deadline)}</span>
            <span className="text-muted-foreground text-sm tabular-nums">
              {c.source_count} video{c.source_count === 1 ? "" : "s"}
            </span>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Campaigns</h1>
          <p className="text-muted-foreground text-sm">
            Rules, checklist and watermark for the videos you clip for a campaign.
          </p>
        </div>
        <div className="space-y-1">
          <Label htmlFor="campaign-status-filter">Status</Label>
          <Select
            id="campaign-status-filter"
            className="w-40"
            value={status ?? ""}
            onChange={(e) => setStatus((e.target.value || null) as CampaignStatus | null)}
          >
            <option value="">All</option>
            <option value="active">Active</option>
            <option value="ended">Ended</option>
          </Select>
        </div>
      </div>
      {body}
      <NewCampaignForm />
    </div>
  );
}
