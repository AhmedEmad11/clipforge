"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { PERMISSION_LABELS } from "@/components/videos/status-badge";
import { ApiRequestError, describeApiError } from "@/lib/api/errors";
import {
  completeUpload,
  createUpload,
  createUrlSource,
  deleteSource,
  sourceKeys,
  type PermissionType,
} from "@/lib/api/sources";
import { formatBytes, formatSpeed } from "@/lib/format";
import { UploadCancelledError, UploadError, uploadFile, type UploadProgress } from "@/lib/upload";
import { ALLOWED_EXTENSIONS, NOTE_MAX_LENGTH, validateAddVideo } from "@/lib/validation";

type Mode = "upload" | "url";

interface UploadSession {
  sourceId: string;
  failure: string | null;
}

export function AddVideoDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [mode, setMode] = useState<Mode>("upload");
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [permissionType, setPermissionType] = useState<PermissionType>("own_content");
  const [note, setNote] = useState("");
  const [touched, setTouched] = useState({ file: false, url: false, note: false });
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [generalError, setGeneralError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [session, setSession] = useState<UploadSession | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const router = useRouter();
  const queryClient = useQueryClient();

  const uploading = submitting && mode === "upload";
  const errors = validateAddVideo({ mode, file, url, note });
  const valid = Object.keys(errors).length === 0;

  // Warn before leaving the page while a transfer is running.
  useEffect(() => {
    if (!uploading) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [uploading]);

  function reset() {
    setFile(null);
    setUrl("");
    setNote("");
    setPermissionType("own_content");
    setTouched({ file: false, url: false, note: false });
    setServerErrors({});
    setGeneralError(null);
    setProgress(null);
    setSession(null);
    setSubmitting(false);
  }

  function close() {
    onOpenChange(false);
    reset();
  }

  function handleServerError(action: string, err: unknown) {
    if (err instanceof ApiRequestError && Object.keys(err.fields).length > 0) {
      setServerErrors(err.fields);
      setTouched({ file: true, url: true, note: true });
    }
    setGeneralError(describeApiError(action, err));
  }

  async function runUpload(sourceId: string) {
    if (!file) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setSubmitting(true);
    setGeneralError(null);
    setSession({ sourceId, failure: null });
    try {
      await uploadFile({ file, sourceId, signal: controller.signal, onProgress: setProgress });
      await completeUpload(sourceId);
      await queryClient.invalidateQueries({ queryKey: sourceKeys.all });
      toast.success("Upload complete. Processing started.");
      close();
      router.push(`/videos/${sourceId}`);
    } catch (err) {
      if (err instanceof UploadCancelledError) {
        // Canceling discards the partial upload so no half-uploaded source is left in the list.
        await deleteSource(sourceId).catch(() => undefined);
        await queryClient.invalidateQueries({ queryKey: sourceKeys.all });
        setSession(null);
        setProgress(null);
        setGeneralError("Upload canceled and the partial file was removed.");
      } else {
        setSession({
          sourceId,
          failure: err instanceof UploadError ? err.message : describeApiError("Finishing the upload", err),
        });
      }
    } finally {
      abortRef.current = null;
      setSubmitting(false);
    }
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setTouched({ file: true, url: true, note: true });
    if (!valid || submitting) return;
    setServerErrors({});
    setGeneralError(null);
    setSubmitting(true);
    try {
      if (mode === "url") {
        const source = await createUrlSource({
          url: url.trim(),
          permission_type: permissionType,
          permission_note: note.trim(),
        });
        await queryClient.invalidateQueries({ queryKey: sourceKeys.all });
        toast.success("Download queued.");
        close();
        router.push(`/videos/${source.id}`);
        return;
      }
      const created = await createUpload({
        filename: file!.name,
        size_bytes: file!.size,
        permission_type: permissionType,
        permission_note: note.trim(),
      });
      await queryClient.invalidateQueries({ queryKey: sourceKeys.all });
      setSubmitting(false);
      await runUpload(created.source_id);
    } catch (err) {
      handleServerError(mode === "url" ? "Adding the URL" : "Starting the upload", err);
      setSubmitting(false);
    }
  }

  async function discardPartial() {
    if (!session) return;
    await deleteSource(session.sourceId).catch(() => undefined);
    await queryClient.invalidateQueries({ queryKey: sourceKeys.all });
    setSession(null);
    setProgress(null);
  }

  const fieldError = (name: "file" | "url" | "note") =>
    serverErrors[name === "file" ? "filename" : name === "note" ? "permission_note" : name] ??
    (touched[name] ? errors[name] : undefined);
  const fileError = fieldError("file");
  const urlError = fieldError("url");
  const noteError = fieldError("note");
  const locked = submitting || !!session;
  const percent = progress && progress.totalBytes > 0 ? (progress.sentBytes / progress.totalBytes) * 100 : 0;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          if (uploading) return;
          close();
        } else onOpenChange(true);
      }}
      dismissible={!uploading}
      title="Add video"
      description="Upload a file or paste a link. Every video needs a permission note."
    >
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <div role="group" aria-label="Source type" className="flex gap-2">
          {(["upload", "url"] as const).map((m) => (
            <Button
              key={m}
              type="button"
              size="sm"
              variant={mode === m ? "default" : "outline"}
              aria-pressed={mode === m}
              disabled={locked}
              onClick={() => setMode(m)}
            >
              {m === "upload" ? "Upload file" : "From URL"}
            </Button>
          ))}
        </div>

        {mode === "upload" ? (
          <div className="space-y-1.5">
            <Label htmlFor="video-file">Video file</Label>
            <Input
              id="video-file"
              type="file"
              accept={ALLOWED_EXTENSIONS.map((x) => `.${x}`).join(",")}
              disabled={locked}
              aria-invalid={!!fileError}
              aria-describedby="video-file-help"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setTouched((t) => ({ ...t, file: true }));
              }}
            />
            <p id="video-file-help" className="text-muted-foreground text-xs">
              {ALLOWED_EXTENSIONS.join(", ")}. Up to 10 GB.
              {file && ` Selected: ${file.name} (${formatBytes(file.size)}).`}
            </p>
            {fileError && (
              <p role="alert" className="text-destructive text-sm">
                {fileError}
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-1.5">
            <Label htmlFor="video-url">Video URL</Label>
            <Input
              id="video-url"
              type="url"
              inputMode="url"
              placeholder="https://example.com/video.mp4"
              value={url}
              disabled={locked}
              aria-invalid={!!urlError}
              onChange={(e) => setUrl(e.target.value)}
              onBlur={() => setTouched((t) => ({ ...t, url: true }))}
            />
            {urlError && (
              <p role="alert" className="text-destructive text-sm">
                {urlError}
              </p>
            )}
          </div>
        )}

        <div className="space-y-1.5">
          <Label htmlFor="permission-type">Permission type</Label>
          <Select
            id="permission-type"
            value={permissionType}
            disabled={locked}
            onChange={(e) => setPermissionType(e.target.value as PermissionType)}
          >
            {(Object.keys(PERMISSION_LABELS) as PermissionType[]).map((k) => (
              <option key={k} value={k}>
                {PERMISSION_LABELS[k]}
              </option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="permission-note">Permission note</Label>
          <Textarea
            id="permission-note"
            value={note}
            maxLength={NOTE_MAX_LENGTH}
            disabled={locked}
            aria-invalid={!!noteError}
            aria-describedby="permission-note-help"
            onChange={(e) => setNote(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, note: true }))}
          />
          <p id="permission-note-help" className="text-muted-foreground flex justify-between text-xs">
            <span>e.g. campaign name or link</span>
            <span>
              {note.length}/{NOTE_MAX_LENGTH}
            </span>
          </p>
          {noteError && (
            <p role="alert" className="text-destructive text-sm">
              {noteError}
            </p>
          )}
        </div>

        {session && (
          <div className="space-y-2" data-testid="upload-progress">
            <Progress value={percent} label="Upload progress" />
            <p className="text-muted-foreground text-sm" aria-live="polite">
              {progress
                ? `${Math.round(percent)}% (${formatBytes(progress.sentBytes)} of ${formatBytes(progress.totalBytes)}) at ${formatSpeed(progress.bytesPerSecond)}`
                : "Starting..."}
            </p>
            {session.failure && (
              <p role="alert" className="text-destructive text-sm">
                {session.failure}
              </p>
            )}
          </div>
        )}

        {generalError && (
          <p role="alert" className="text-destructive text-sm">
            {generalError}
          </p>
        )}

        <div className="flex justify-end gap-2">
          {uploading ? (
            <Button type="button" variant="outline" onClick={() => abortRef.current?.abort()}>
              Cancel upload
            </Button>
          ) : session?.failure ? (
            <>
              <Button type="button" variant="outline" onClick={discardPartial}>
                Discard upload
              </Button>
              <Button type="button" onClick={() => runUpload(session.sourceId)}>
                Resume upload
              </Button>
            </>
          ) : (
            <>
              <Button type="button" variant="outline" onClick={close} disabled={submitting}>
                Close
              </Button>
              <Button type="submit" disabled={!valid || submitting}>
                {submitting ? "Working..." : mode === "upload" ? "Upload" : "Add URL"}
              </Button>
            </>
          )}
        </div>
      </form>
    </Dialog>
  );
}
