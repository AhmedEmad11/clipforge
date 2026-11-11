"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { CampaignPicker } from "@/components/campaigns/campaign-picker";
import { WatermarkModeFields, type WatermarkMode } from "@/components/campaigns/watermark-mode-fields";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { LanguageSelect } from "@/components/videos/language-select";
import { PermissionFields } from "@/components/videos/permission-fields";
import { fetchInbox, inboxKeys } from "@/lib/api/inbox";
import { ApiRequestError, describeApiError } from "@/lib/api/errors";
import {
  completeUpload,
  createUpload,
  createUrlSource,
  deleteSource,
  sourceKeys,
  uploadSourceWatermark,
  type PermissionType,
} from "@/lib/api/sources";
import type { CampaignSummary } from "@/lib/api/campaigns";
import { DEFAULT_WATERMARK, type WatermarkSettings } from "@/lib/campaigns";
import { watermarkSettingsError } from "@/components/campaigns/watermark-settings-fields";
import { formatBytes, formatSpeed } from "@/lib/format";
import { DEFAULT_LANGUAGE, type SourceLanguage } from "@/lib/language";
import { UploadCancelledError, UploadError, uploadFile, type UploadProgress } from "@/lib/upload";
import { ALLOWED_EXTENSIONS, validateAddVideo } from "@/lib/validation";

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
  const [language, setLanguage] = useState<SourceLanguage>(DEFAULT_LANGUAGE);
  const [campaign, setCampaign] = useState<CampaignSummary | null>(null);
  const [wmMode, setWmMode] = useState<WatermarkMode>("campaign");
  const [wmSettings, setWmSettings] = useState<WatermarkSettings>(DEFAULT_WATERMARK);
  const [wmFile, setWmFile] = useState<File | null>(null);
  const [touched, setTouched] = useState({ file: false, url: false, note: false });
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [generalError, setGeneralError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [session, setSession] = useState<UploadSession | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const router = useRouter();
  const inbox = useQuery({ queryKey: inboxKeys.list(), queryFn: fetchInbox, enabled: open });
  const queryClient = useQueryClient();

  const uploading = submitting && mode === "upload";
  const errors = validateAddVideo({ mode, file, url, note, hasCampaign: !!campaign });
  const wmError = campaign && wmMode === "custom" ? watermarkSettingsError(wmSettings) : null;
  const valid = Object.keys(errors).length === 0 && !wmError;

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
    setLanguage(DEFAULT_LANGUAGE);
    setCampaign(null);
    setWmMode("campaign");
    setWmSettings(DEFAULT_WATERMARK);
    setWmFile(null);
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

  /** Fields for the create request. Without a campaign the watermark fields are left out. */
  function campaignFields() {
    if (!campaign) return {};
    return {
      campaign_id: campaign.id,
      watermark_mode: wmMode,
      ...(wmMode === "custom" ? { watermark_settings: wmSettings } : {}),
    };
  }

  /** A custom image is uploaded right after the video is created; a failure is not fatal. */
  async function uploadCustomWatermark(sourceId: string) {
    if (!campaign || wmMode !== "custom" || !wmFile) return;
    try {
      await uploadSourceWatermark(sourceId, wmFile);
    } catch (err) {
      toast.error(
        `${describeApiError("Uploading the video's watermark", err)} The video was added; open it and upload the image again.`,
      );
    }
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
          permission_note: note.trim() || campaign?.name || "",
          language,
          ...campaignFields(),
        });
        await uploadCustomWatermark(source.id);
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
        permission_note: note.trim() || campaign?.name || "",
        language,
        ...campaignFields(),
      });
      await uploadCustomWatermark(created.source_id);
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

        <CampaignPicker
          idPrefix="add-video-campaign"
          value={campaign?.id ?? null}
          disabled={locked}
          onChange={setCampaign}
        />
        {campaign && (
          <WatermarkModeFields
            idPrefix="add-video"
            mode={wmMode}
            onModeChange={setWmMode}
            settings={wmSettings}
            onSettingsChange={setWmSettings}
            file={wmFile}
            onFileChange={setWmFile}
            disabled={locked}
          />
        )}

        <PermissionFields
          type={permissionType}
          note={note}
          disabled={locked}
          error={noteError}
          campaignName={campaign?.name ?? null}
          onTypeChange={setPermissionType}
          onNoteChange={setNote}
          onNoteBlur={() => setTouched((t) => ({ ...t, note: true }))}
        />

        <LanguageSelect
          idPrefix="add-video-language"
          value={language}
          disabled={locked}
          onChange={setLanguage}
        />

        <p className="text-muted-foreground text-xs">
          Tip: you can also drop files into <code>{inbox.data?.inbox_path_hint ?? "~/ClipForge/inbox"}</code>.
        </p>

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
