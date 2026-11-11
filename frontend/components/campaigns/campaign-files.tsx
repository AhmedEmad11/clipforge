"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  campaignFileHref,
  campaignKeys,
  deleteCampaignFile,
  uploadCampaignFile,
  type CampaignFile,
} from "@/lib/api/campaigns";
import { describeApiError } from "@/lib/api/errors";
import { formatBytes } from "@/lib/format";

export const RULES_FILE_ACCEPT = ".pdf,.txt,.md,.png,.jpg,.jpeg,.webp";

export function CampaignFiles({ campaignId, files }: { campaignId: string; files: CampaignFile[] }) {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: campaignKeys.all });

  const upload = useMutation({
    mutationFn: (file: File) => uploadCampaignFile(campaignId, file),
    onSuccess: (f) => {
      setError(null);
      if (input.current) input.current.value = "";
      void refresh();
      toast.success(`Added ${f.filename}.`);
    },
    onError: (err) =>
      setError(
        `${describeApiError("Uploading the file", err)} Use a PDF, TXT, MD, PNG, JPG or WEBP file up to 20 MB.`,
      ),
  });
  const remove = useMutation({
    mutationFn: (f: CampaignFile) => deleteCampaignFile(campaignId, f.id),
    onSuccess: () => {
      setError(null);
      void refresh();
    },
    onError: (err) => setError(describeApiError("Removing the file", err)),
  });

  return (
    <section aria-label="Rules files" className="space-y-3">
      {files.length === 0 ? (
        <p className="text-muted-foreground text-sm">No files yet.</p>
      ) : (
        <ul className="divide-y rounded-md border">
          {files.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center gap-2 p-2 text-sm">
              <span className="min-w-0 flex-1 font-medium break-all">{f.filename}</span>
              <span className="text-muted-foreground text-xs">
                {formatBytes(f.size_bytes)}
                {f.has_text ? ` · text read (${f.text_chars} characters)` : " · reference only"}
              </span>
              <a
                href={campaignFileHref(f, true)}
                target="_blank"
                rel="noreferrer"
                className="text-sm underline"
              >
                Open
              </a>
              <a href={campaignFileHref(f, false)} download className="text-sm underline">
                Download
              </a>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`Delete ${f.filename}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(f)}
              >
                Delete
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="space-y-1">
        <Label htmlFor="campaign-file">Add a file</Label>
        <div className="flex flex-wrap gap-2">
          <Input
            id="campaign-file"
            ref={input}
            type="file"
            accept={RULES_FILE_ACCEPT}
            disabled={upload.isPending}
            className="max-w-sm"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) upload.mutate(file);
            }}
          />
          {upload.isPending && (
            <span className="text-muted-foreground self-center text-sm">Uploading...</span>
          )}
        </div>
        <p className="text-muted-foreground text-xs">
          PDF, TXT, MD, PNG, JPG or WEBP, up to 20 MB. Only TXT and MD text is read for detection and the
          checklist draft; paste important PDF text into the rules field.
        </p>
      </div>
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
    </section>
  );
}
