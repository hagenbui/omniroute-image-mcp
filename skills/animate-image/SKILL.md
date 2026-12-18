---
name: animate-image
description: Generate a Google Flow video from text or animate an explicitly selected image, including an OmniRoute image from this conversation.
---

Use the plugin's Google Flow tools for the video. For an OmniRoute image, fetch its exact ticket. While the job is queued or running, wait 20–30 seconds between fetches. Report any terminal status or fetch error. Pass a readable Mac path from the result (`path` or `output_path`) to Flow. If the selected reference is inaccessible, ask for an accessible copy before submitting the video. Use only images the user supplied or explicitly selected in this conversation.

Pass up to three images in `references`, each with an absolute PNG, JPEG, or WebP path and a `role`. Use `ingredient` for visual guides. Use `start` or `end` when the user explicitly asks for the exact opening or closing frame, with at most one of each. Choose either ingredients or frames for each video. For an image plus a storyboard, pass both as ingredients and say what each does in upload order. Offer a credit-free `dry_run` for a new reference combination.

Before generating, ask in one short message for any of these the user has not already given, then wait for the answer:
- Aspect ratio: 16:9 (landscape) or 9:16 (vertical).
- Model and resolution: Veo 3.1 - Lite (720p only) or Omni 1.2 Flash (360p or 720p). Offer only models `get_credits` confirms.
- Audio: Flow always makes sound; with "no audio", pass `audio: false` to remove the track.

Then call `get_credits` with the chosen `model` and `resolution`. Tell the user their balance, the reset date, and what this video costs. If the balance is below the cost, stop. Otherwise, generate without asking again, unless the user wanted to confirm the cost first.

Call `generate_video` once with a fresh UUID in `request_id`. Pass the chosen model, aspect ratio, `resolution` (for Omni only), `audio`, and `max_credits` set to the quoted cost. If it returns a pending job, call `wait_for_video` with that exact `job_id` until it completes, fails, or needs attention. After a dry run, stop when the preparation is ready. Use `download_video` with the same ID if needed. Send the saved MP4 to the user as a file when the client can (for example SendUserFile), and otherwise link it. An uncertain submission may have used credits. Recover using its original ID.

If Flow asks for authentication, use its `login` tool so the user can sign in themselves. Wait for them to close the login window before generating.
