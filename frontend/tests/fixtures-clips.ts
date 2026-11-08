import type { ClipDetail, ClipVersion, LogClip, LogSource, QueueClip } from "@/lib/api/clips";

export function version(over: Partial<ClipVersion> = {}): ClipVersion {
  return {
    id: "v1",
    clip_id: "c1",
    version: 1,
    start_s: 10,
    end_s: 30,
    layout: "auto_crop",
    caption_style: "bold_yellow",
    hook_text: "Old hook",
    caption_overrides: null,
    thumbnail_time_s: 1,
    render_status: "done",
    progress: 1,
    attempts: 1,
    error: null,
    width: 1080,
    height: 1920,
    fps: 30,
    duration_s: 20,
    warnings: [],
    render_seconds: 4,
    created_at: "2026-11-08T10:00:00Z",
    finished_at: "2026-11-08T10:01:00Z",
    video_url: "/api/clip-versions/v1/video",
    thumbnail_url: "/api/clip-versions/v1/thumbnail",
    ...over,
  };
}

export function detail(id: string, over: Partial<ClipDetail> = {}): ClipDetail {
  const v = version({ id: `${id}-v1`, clip_id: id });
  return {
    id,
    source_id: "s1",
    candidate_id: null,
    status: "to_review",
    notes: null,
    created_at: "2026-11-08T10:00:00Z",
    origin: "detected",
    title: `Clip ${id}`,
    score: 70,
    rank: 1,
    reject_reason: null,
    output_path: null,
    output_state: "none",
    version_count: 1,
    current_version: v,
    versions: [v],
    post_links: [],
    ...over,
  };
}

export function queueClip(id: string, over: Partial<QueueClip> = {}): QueueClip {
  const d = detail(id);
  return {
    id,
    source_id: d.source_id,
    candidate_id: null,
    status: d.status,
    notes: null,
    created_at: d.created_at,
    origin: "detected",
    title: d.title,
    score: d.score,
    rank: 1,
    reject_reason: null,
    output_path: null,
    output_state: "none",
    version_count: 1,
    current_version: d.current_version,
    source_name: "talk.mp4",
    hook: "A hook",
    reason: "A reason",
    post_link_count: 0,
    ...over,
  };
}

export function logClip(id: string, over: Partial<LogClip> = {}): LogClip {
  return {
    id,
    title: `Clip ${id}`,
    origin: "detected",
    status: "to_review",
    notes: null,
    reject_reason: null,
    score: 70,
    rank: 1,
    duration_s: 20,
    render_status: "done",
    thumbnail_url: null,
    video_url: null,
    output_state: "none",
    created_at: "2026-11-08T10:00:00Z",
    post_links: [],
    ...over,
  };
}

export function logSource(over: Partial<LogSource> = {}): LogSource {
  return {
    id: "s1",
    name: "talk.mp4",
    origin: "upload",
    status: "ready",
    duration_s: 600,
    created_at: "2026-11-08T09:00:00Z",
    status_counts: { to_review: 1 },
    clips: [logClip("c1")],
    ...over,
  };
}
