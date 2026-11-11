"""Application settings (environment prefix CLIPFORGE_)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.enums import SourceLanguage


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLIPFORGE_", env_file=".env", extra="ignore")

    env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://clipforge:clipforge@postgres:5432/clipforge"
    redis_url: str = "redis://redis:6379/0"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "gemma4:12b"
    media_dir: str = "/data/media"
    cors_origins: list[str] = ["http://localhost:3000"]

    # Sources (FR-SRC-01/02, NFR-S3)
    max_source_bytes: int = 10 * 1024**3
    upload_chunk_bytes: int = 8 * 1024**2
    max_chunk_bytes: int = 64 * 1024**2
    allow_private_urls: bool = False  # tests only: lets the downloader reach localhost

    # Inbox and output folders (FR-SRC-07..09, FR-REV-09). Inbox must be on the same mount as
    # media_dir (not just the same disk) so import is a rename, not a copy.
    inbox_dir: str = "/data/inbox"
    output_dir: str = "/data/output"
    inbox_poll_s: float = 5.0
    inbox_stable_s: float = 10.0  # size and mtime unchanged for this long before import
    inbox_host_hint: str = "~/ClipForge/inbox"  # shown in the UI only

    # Pipeline (NFR-R2)
    queue_prefix: str = ""  # tests use a unique prefix so they never share queues with workers
    retry_backoff_scale: float = 1.0  # multiplies every retry delay; 0 retries immediately
    download_timeout_s: int = 4 * 3600
    probe_timeout_s: int = 300
    extract_audio_timeout_s: int = 3600
    transcribe_timeout_s: int = 3 * 3600
    analyze_audio_timeout_s: int = 3600
    detect_highlights_timeout_s: int = 3 * 3600
    render_timeout_s: int = 3600
    render_max_attempts: int = 2  # total tries per render job (NFR-R2)
    render_retry_delay_s: int = 30  # multiplied by retry_backoff_scale

    # Transcription (FR-TRN-02/03/06/09). Models are cached under models_dir/whisper so the
    # ~1.6 GB large-v3-turbo download happens once.
    models_dir: str = "/data/models"
    whisper_device: str = "auto"  # auto | cuda | cpu
    whisper_model: str = "large-v3-turbo"
    whisper_cpu_model: str = "small"  # used when auto falls back to CPU
    whisper_compute_type: str = "auto"  # auto: float16 on cuda, int8 on cpu
    whisper_beam_size: int = 5
    whisper_vad: bool = True
    # A punctuated, topic-neutral sentence passed to Whisper as `hotwords` (repeated in every
    # window). With condition_on_previous_text off, Whisper otherwise drops most punctuation
    # and capitals, and clips cannot be snapped to sentence ends. Empty disables it.
    whisper_style_hint: str = (
        "Hello, and welcome back. Today, I'm going to talk about this: what it is, why it "
        "matters, and what to do. Let's get into it!"
    )
    # Language is chosen per source, never auto-detected (FR-TRN-06); used when none is given.
    default_language: SourceLanguage = SourceLanguage.EN

    # Highlight detection (FR-HLT-01..06, FR-HLT-09, FR-HLT-12). See ADR 0007.
    highlight_window_s: float = 600.0
    highlight_overlap_s: float = 60.0
    highlight_max_per_window: int = 5
    clip_min_s: float = 20.0
    clip_max_s: float = 60.0
    # A clip may run this far past clip_max_s so the last sentence can finish (never cut a
    # speaker mid-sentence; owner feedback 2026-11-08).
    clip_overrun_s: float = 10.0
    highlight_top_n: int = 15
    highlight_dedup_threshold: float = 0.5  # overlap / shorter duration above which one is dropped
    highlight_agreement_bonus: float = 10.0  # score points, applied once (FR-HLT-12)
    highlight_weight_llm: float = 0.7  # the three weights are normalized if they do not sum to 1
    highlight_weight_loudness: float = 0.15
    highlight_weight_speech_rate: float = 0.15
    # LLM calls. Keep num_ctx and temperature constant: a changed num_ctx reloads the model
    # (~145 s). Cold model load is ~125 s, hence the generous timeout.
    llm_num_ctx: int = 16384
    llm_temperature: float = 0.2
    llm_max_retries: int = 2  # extra tries after invalid output (FR-HLT-08)
    llm_timeout_s: float = 600.0
    llm_keep_alive: str = "5m"

    # Rendering (FR-RND-01..11). See ADR 0008.
    auto_render: bool = True  # render every kept candidate when detection finishes (FR-RND-01)
    caption_styles_enabled: list[str] = ["bold_yellow", "clean_white", "impact_pink"]  # rotation
    render_default_layout: str = "auto_crop"  # auto_crop | fit_blur | split (FR-RND-03)
    render_preset: str = "veryfast"  # libx264 preset: speed vs size (NFR-P2)
    render_crf: int = 21
    render_audio_bitrate: str = "160k"
    render_threads: int = 0  # 0 = let ffmpeg decide
    render_target_lufs: float = -14.0  # FR-RND-07
    render_true_peak_db: float = -1.5
    hook_seconds: float = 3.0  # FR-RND-06
    thumbnail_default_s: float = 1.0  # FR-RND-10: clip-relative time of the default cover frame
    # Per-platform max durations in seconds (FR-RND-08). Platforms change these limits; adjust here.
    platform_limit_tiktok_s: float = 600.0
    platform_limit_youtube_shorts_s: float = 180.0
    platform_limit_instagram_reels_s: float = 180.0
    # Face tracking (FR-RND-02): samples per second, detector confidence, crop smoothing.
    face_sample_fps: float = 6.0  # also the rate of the mouth-activity signal
    follow_active_speaker: bool = True  # frame who is talking, not just the largest face
    scene_cut_threshold: float = 0.3  # ffmpeg scene score above which a frame is a camera cut
    face_min_confidence: float = 0.6
    face_nms_iou: float = 0.3
    crop_ema_tau_s: float = 0.4  # time constant of the exponential smoothing
    crop_dead_zone: float = 0.10  # fraction of the crop width the face may drift without panning
    crop_max_speed: float = 0.6  # crop widths per second, the fastest allowed pan
    crop_hold_s: float = 1.5  # keep the last position this long when the face is lost

    # Review and Log (Phase 5, ADR 0009).
    review_page_size: int = 50  # default page of the review queue
    review_max_page_size: int = 200
    context_margin_s: float = 15.0  # transcript shown before and after a clip when trimming
    hook_alternatives_timeout_s: int = 30 * 60  # a cold Gemma load alone takes 2-7 minutes
    hook_stale_s: int = 45 * 60  # a queued/running request older than this counts as lost

    # Campaigns (FR-CMP-08): characters of campaign rules (written rules plus TXT and MD file
    # text) that go into a detection prompt. About 4 characters per token.
    campaign_rules_max_chars: int = 6000

    @property
    def platform_limits(self) -> dict[str, float]:
        return {
            "tiktok": self.platform_limit_tiktok_s,
            "youtube_shorts": self.platform_limit_youtube_shorts_s,
            "instagram_reels": self.platform_limit_instagram_reels_s,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
