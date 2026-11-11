"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { CampaignFields } from "@/components/campaigns/campaign-fields";
import { CampaignFiles } from "@/components/campaigns/campaign-files";
import { ChecklistEditor } from "@/components/campaigns/checklist-editor";
import { WatermarkSection } from "@/components/campaigns/watermark-section";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import {
  campaignKeys,
  deleteCampaign,
  fetchCampaign,
  formatDeadline,
  updateCampaign,
  type Campaign,
} from "@/lib/api/campaigns";
import { ApiError, describeApiError } from "@/lib/api/errors";

export function CampaignDetail({ id }: { id: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [checklistError, setChecklistError] = useState<string | null>(null);

  const query = useQuery({ queryKey: campaignKeys.detail(id), queryFn: () => fetchCampaign(id) });

  const saveChecklist = useMutation({
    mutationFn: (checklist: Campaign["checklist"]) => updateCampaign(id, { checklist }),
    onSuccess: (c) => {
      setChecklistError(null);
      queryClient.setQueryData(campaignKeys.detail(id), c);
      void queryClient.invalidateQueries({ queryKey: campaignKeys.all });
      toast.success("Checklist saved. Keep checks use it from now on.");
    },
    onError: (err) => setChecklistError(describeApiError("Saving the checklist", err)),
  });

  const end = useMutation({
    mutationFn: () => updateCampaign(id, { status: "ended" }),
    onSuccess: (c) => {
      queryClient.setQueryData(campaignKeys.detail(id), c);
      void queryClient.invalidateQueries({ queryKey: campaignKeys.all });
      setConfirmDelete(false);
      setDeleteError(null);
      toast.success("Campaign set to ended.");
    },
    onError: (err) => setDeleteError(describeApiError("Setting the campaign to ended", err)),
  });

  const remove = useMutation({
    mutationFn: () => deleteCampaign(id),
    onSuccess: () => {
      // Only the lists: refetching the deleted campaign would answer 404.
      void queryClient.invalidateQueries({ queryKey: ["campaigns", "list"] });
      toast.success("Campaign deleted.");
      router.push("/campaigns");
    },
    onError: (err) => {
      setDeleteError(
        err instanceof ApiError && err.status === 409
          ? `${err.message} Set the campaign to ended instead; it keeps its videos and clips.`
          : describeApiError("Deleting the campaign", err),
      );
    },
  });

  if (query.isPending) return <p className="text-muted-foreground text-sm">Loading...</p>;
  if (query.isError) {
    const notFound = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className="mx-auto max-w-2xl space-y-4">
        <h1 className="text-2xl font-semibold tracking-tight">
          {notFound ? "Campaign not found" : "Campaign"}
        </h1>
        <p role="alert" className={notFound ? "text-sm" : "text-destructive text-sm"}>
          {notFound
            ? "This campaign does not exist. It may have been deleted."
            : describeApiError("Loading the campaign", query.error)}
        </p>
        <Button variant="outline" onClick={() => router.push("/campaigns")}>
          Back to campaigns
        </Button>
      </div>
    );
  }

  const c = query.data;
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="space-y-2">
        <Link href="/campaigns" className="text-muted-foreground text-sm hover:underline">
          ← Campaigns
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h1 className="text-2xl font-semibold tracking-tight break-words">{c.name}</h1>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge variant={c.status === "active" ? "success" : "secondary"}>
                {c.status === "active" ? "Active" : "Ended"}
              </Badge>
              <span className="text-muted-foreground">
                {formatDeadline(c.deadline)} · {c.source_count} video{c.source_count === 1 ? "" : "s"}
              </span>
            </div>
          </div>
          <Button variant="destructive" onClick={() => setConfirmDelete(true)}>
            Delete
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Details</CardTitle>
        </CardHeader>
        <CardContent>
          <CampaignFields
            key={JSON.stringify([c.name, c.link, c.deadline, c.status, c.notes, c.rules_text])}
            campaign={c}
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Rules files</CardTitle>
          <CardDescription>Briefs and examples to keep with the campaign.</CardDescription>
        </CardHeader>
        <CardContent>
          <CampaignFiles campaignId={c.id} files={c.files} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Rules checklist</CardTitle>
          <CardDescription>
            Every rendered clip of a video in this campaign is checked against this list. A failed check
            blocks Keep until you override it with a reason. An empty checklist never blocks.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ChecklistEditor
            key={JSON.stringify(c.checklist)}
            campaignId={c.id}
            checklist={c.checklist}
            onSave={(cl) => saveChecklist.mutate(cl)}
            saving={saveChecklist.isPending}
            saveError={checklistError}
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Watermark</CardTitle>
          <CardDescription>
            Burned into every frame of the campaign&apos;s clips. Clips that are already rendered keep their
            watermark; the next re-cut uses the current one.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <WatermarkSection key={JSON.stringify(c.watermark)} campaign={c} />
        </CardContent>
      </Card>

      <Dialog
        open={confirmDelete}
        onOpenChange={(o) => {
          if (!o) {
            setConfirmDelete(false);
            setDeleteError(null);
          }
        }}
        dismissible={!remove.isPending}
        title="Delete this campaign?"
        description={`"${c.name}", its rules files and its watermark are removed. This cannot be undone.`}
      >
        {deleteError && (
          <p role="alert" className="text-destructive text-sm">
            {deleteError}
          </p>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" onClick={() => setConfirmDelete(false)} disabled={remove.isPending}>
            Cancel
          </Button>
          {deleteError && c.status !== "ended" && (
            <Button variant="outline" onClick={() => end.mutate()} disabled={end.isPending}>
              {end.isPending ? "Saving..." : "Set status to ended"}
            </Button>
          )}
          <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
            {remove.isPending ? "Deleting..." : "Delete campaign"}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
