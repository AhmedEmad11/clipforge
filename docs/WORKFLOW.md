# Daily workflow

A short guide for the owner. Details of each feature are in `SRS.md`; setup is in the `README.md`.

## 1. Start the stack
```bash
make up        # starts everything (after pulling new code: make build)
```
Open the app at http://localhost:3000. The System page (or `curl localhost:8000/api/system/status`) tells you if a worker, Redis, Ollama or the disk needs attention.

## 2. Put a video in the inbox
Copy the file into `~/ClipForge/inbox/` (from Windows: `\\wsl$\<distro>\home\<user>\ClipForge\inbox`). The folder sets permission and language:

| Folder | Meaning |
|---|---|
| `inbox/own/en/` | Your own content, English (the usual case) |
| `inbox/campaign/<name>/en/` | Campaign or creator permission, note = `<name>` |
| `inbox/other/<note>/en/` | Other, note = `<note>` |

Files anywhere else wait on the Videos page as "Needs permission". You can also upload a file or paste a URL on the Videos page. Arabic (`ar/`) is built but deferred: transcripts are not good enough yet, so use English sources.

The file is imported once it stops changing (about 10 seconds), then moved into `~/ClipForge/media/`.

## 3. Wait for the pipeline
Progress shows on the video's page. Typical times for a 60-minute English video on the RTX 3060:

| Step | Typical time |
|---|---|
| Extract audio, analyze audio | under a minute each |
| Transcribe (Whisper) | about 3 to 4 minutes (first run downloads a 1.6 GB model once) |
| Detect highlights (Gemma) | about 3 minutes plus a cold model load of 2 to 7 minutes |
| Renders | about 15 to 20 seconds per 60 s clip, one at a time |

Expect roughly 15 minutes until candidates exist and 5 more for the renders of 15 clips. A failed step says what failed and what to do; use Retry on that step. See `PERFORMANCE.md` for the numbers.

## 4. Review
Open **Review**. Clips come best-first. For each: watch it, then Keep or Reject (optionally with a reason). Keyboard shortcuts cover keep, reject, next and previous (the keys are listed on the page). You can also:
- edit the hook text or the captions, change layout or caption style, then **Re-cut** (this makes a new version; older versions stay until you delete them);
- trim the start or end word by word on the video's transcript;
- ask for 3 new hook ideas (uses Gemma, so it can wait behind other GPU jobs; pick one and Re-cut);
- cut a clip yourself by selecting words in the transcript.

## 5. Find your files
Kept (and posted) clips are copied to `~/ClipForge/output/<video name>/<NN>-<title>.mp4`. Rejected clips are not. You can also download one clip or a ZIP of kept clips from the Review or Log page.

## 6. Post manually
Upload the files to the platforms yourself, in each platform's own app or website. ClipForge never posts, likes, comments or follows for you.

## 7. Log the links
Open **Log**, find the clip and add the platform, link and date. The first link marks the clip `posted`. Add notes for campaigns (what was posted where, rules to remember).

## Ask Claude (second opinion)
On a video's page choose **Ask Claude**: download the prompt bundle, give it to Claude in your subscription (Claude Code or the Claude app), save the JSON it returns and upload it. The picks are validated, merged with Gemma's (a +10 bonus when both pick the same moment) and new clips render automatically. ClipForge never calls Claude by itself.

## Settings and disk
- **Settings** change the models, clip length, number of candidates, scoring weights, caption styles and auto-render. A change applies to the next job. A Whisper model that is not downloaded yet downloads on the next transcription (the page warns you).
- **Disk usage** shows each video's size by kind. **Clean up** removes the extracted audio (it is recreated when needed) and, if you tick it, old render versions. It never touches the original, current renders or `output/`, and it refuses while the video is processing.

## Backup
```bash
make backup                              # database + media into ~/ClipForge/backups/
make backup BACKUP_ARGS="--no-media"     # database only (small, takes seconds)
make backup BACKUP_ARGS="--exclude-renders"
make restore DUMP=~/ClipForge/backups/clipforge-<stamp>.dump
```
Run it before you upgrade or rebuild images. Restore stops being a good idea while the app is running: `make down`, start only Postgres, restore, then `make up`.

## Troubleshooting
- **Nothing happens after `make up`, or Docker crashed:** the Docker data disk (a `.vhdx` on drive H:) was once 100 percent full. Check free space on H: before big image builds, and use Disk usage to clean up. Never run `docker compose down -v` (it deletes the database).
- **Detection is slow at the start:** Gemma is loading from disk. A cold load takes 2 to 7 minutes in WSL; later windows take about 20 seconds each. It is not stuck if the stage shows progress after a few minutes.
- **"Ollama is not reachable" / model missing:** start Ollama in WSL (`systemctl --user start ollama`) and run `ollama pull gemma4:12b`. Check the URL in Settings.
- **Renders stay queued:** the `worker-render` container is not running (`make logs`).
- **A video has no clips after detection:** auto-render may be off in Settings, or no window produced a candidate; try Ask Claude, or cut a clip by hand.
- **Arabic:** deferred (SRS section 8). The language folders exist, but do not expect usable transcripts from the current model.
