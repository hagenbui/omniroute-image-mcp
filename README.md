# OmniRoute Image MCP

Generate and edit images from Claude Desktop, Claude Code and OpenCode on macOS. Requests go to an OmniRoute (or compatible) image endpoint that you control, using GPT image models by default and Gemini when you ask for it.

- Ask in plain language: "make a square poster of a teal boat at dusk".
- Say "use Gemini", or "compare GPT and Gemini", to pick or compare models.
- Edit an image by attaching it or by pointing at an earlier result in the same chat.
- Long generations keep running if the chat disconnects; you get a ticket to fetch the result later, and nothing is resubmitted (or billed) twice.

Standard library only; no packages to install for GPT. Gemini needs Pillow (below).

## Requirements

- macOS with `/usr/bin/python3` (installed with the Xcode Command Line Tools: `xcode-select --install`).
- An OmniRoute endpoint (or one that speaks the same image API) plus an API key for it. The connector calls `POST /v1/images/generations` and `/v1/images/edits` with JSON bodies (edits send the reference as a data URL in `images[].image_url`) and expects base64 images back. Checked against OmniRoute v3.8.55. OpenAI's own multipart edit API is not supported.
- For Gemini: Pillow for that Python:

  ```sh
  /usr/bin/python3 -m pip install --user Pillow
  ```

  Gemini often returns JPEG or WebP, which the connector converts to PNG. Without Pillow, Gemini requests are refused before anything is sent to your endpoint.

## 1. Install

```sh
git clone https://github.com/hagenbui/omniroute-image-mcp.git
mkdir -p "$HOME/Library/Application Support/openai-image-mcp"
cd omniroute-image-mcp
cp server.py bridge.py launch.sh "$HOME/Library/Application Support/openai-image-mcp/"
cp image.env.example "$HOME/Library/Application Support/openai-image-mcp/image.env"
chmod 600 "$HOME/Library/Application Support/openai-image-mcp/image.env"
```

## 2. Configure `image.env`

Open `~/Library/Application Support/openai-image-mcp/image.env` and set:

| Setting | What to put |
| --- | --- |
| `OMNIROUTE_IMAGE_BASE_URL` | Your endpoint, ending in `/v1`. Must be HTTPS unless it is `localhost`. |
| `OMNIROUTE_IMAGE_API_KEY` | A key for that endpoint. Use a dedicated key. |
| `OMNIROUTE_IMAGE_MODEL` | The GPT image model name exactly as your endpoint lists it. |
| `OMNIROUTE_IMAGE_GEMINI_MODEL` | Optional. The Gemini image model name on your endpoint. Defaults to `antigravity/gemini-nano-banana-3` (Nano Banana 3); set `antigravity/gemini-3.1-flash-image` for the previous model. |
| `OMNIROUTE_IMAGE_GEMINI_FALLBACK_MODEL` | Optional. Used once when the Gemini model reports no capacity (HTTP 503). Defaults to `antigravity/gemini-3.1-flash-image`; set it empty to turn the fallback off. The result names the model that made the image. |
| `OMNIROUTE_IMAGE_OUTPUT_DIR` | Where images and tickets are stored. The default is fine. |

If your endpoint is only reachable on another machine's localhost, forward it with SSH and use `http://127.0.0.1:20129/v1`:

```sh
ssh -N -T -o ExitOnForwardFailure=yes -L 127.0.0.1:20129:127.0.0.1:20128 your-endpoint-host
```

## 3. Connect your client

Each client passes its own name so tickets from different apps never mix. Replace `YOUR_USER` with your macOS user name (JSON does not expand `~`).

**Claude Code (plugin)** — reads the `image.env` from step 2:

```sh
claude plugin marketplace add hagenbui/omniroute-image-mcp
claude plugin install omniroute-images@hagen-image-tools
```

**Claude Code (manual)**, if you prefer not to use the plugin:

```sh
claude mcp add --scope user openai-images -- /bin/sh "$HOME/Library/Application Support/openai-image-mcp/launch.sh" claude-code
```

**Claude Desktop** — add to `mcpServers` in `~/Library/Application Support/Claude/claude_desktop_config.json`, then quit and reopen Claude:

```json
{
  "mcpServers": {
    "openai-images": {
      "command": "/bin/sh",
      "args": ["/Users/YOUR_USER/Library/Application Support/openai-image-mcp/launch.sh", "claude-desktop"]
    }
  }
}
```

**OpenCode** — add to `~/.config/opencode/opencode.json`:

```json
{
  "mcp": {
    "openai-images": {
      "type": "local",
      "command": ["/bin/sh", "/Users/YOUR_USER/Library/Application Support/openai-image-mcp/launch.sh", "opencode"],
      "timeout": 660000
    }
  }
}
```

## Using it

| Ask | What happens |
| --- | --- |
| "Make a square poster with three lanterns and a teal boat." | One GPT image. |
| "Use Gemini to make …" | One Gemini image. |
| "Compare GPT and Gemini on this poster." | One job per model with the same prompt and settings; both are shown and labelled. |
| "Make the boat red" (after an image in this chat) | An edit of that image. |
| "Put it in Figma: <file link>" or "fill the Hero frame with it" | The image is placed in that Figma file, or set as that frame's fill. |

Tools the client sees: `generate_image`, `edit_reference_image`, `fetch_image`, `upload_image_to_figma`, plus `create_image_session` and `recover_saved_image` for clients that manage IDs themselves. Sizes are `1024x1024`, `1536x1024` and `1024x1536`; quality is `low`, `medium` or `high`.

**Queue.** Two images generate at a time per installation folder; up to 32 more wait in line and start automatically. The Claude Code plugin runs from its own folder, so it has a separate queue from Claude Desktop and OpenCode; use the manual Claude Code setup if you want one shared queue. If a call returns `queued` or `running`, the client waits 20–30 seconds and fetches the same ticket. It never resubmits.

**If a GPT image fails**, the client asks before trying Gemini instead.

**Sending images to Figma.** With Figma's MCP connector also connected, Claude can place results in Figma for you. It asks Figma's `upload_assets` for upload links (passing frame IDs to fill existing frames), then `upload_image_to_figma` sends each saved PNG to its link. Only `https://mcp.figma.com/mcp/upload/…` links are accepted, each link works once, and images can be up to 10 MB. Works in Claude Desktop chat as well as Claude Code. In hosted mode the upload runs from the Mac's copy, so fetch the image first.

## Hosted mode (optional)

Run generation on an always-on machine (Linux or Mac) and keep only a thin bridge on each Mac. Jobs then survive the Mac sleeping, and several Macs share one queue and one API key.

1. On the worker machine, install `server.py` and a complete `image.env` (endpoint, API key, model names including `OMNIROUTE_IMAGE_GEMINI_MODEL`, output folder) in `~/services/image-mcp`, and make sure `python3` is available there, with Pillow if you use Gemini.
2. On each Mac, follow steps 1–2 above but leave out the API key, and set `OMNIROUTE_IMAGE_SSH_HOST` to an SSH alias for the worker that logs in with your key without a password prompt.

`launch.sh` switches to hosted mode whenever `OMNIROUTE_IMAGE_SSH_HOST` is set; client configs stay the same. In hosted mode the Mac also:

- keeps a local copy of each finished image and, on macOS 15 or later, moves copies untouched for 30 days to the Trash (the worker keeps the originals; images you made earlier in local mode are never touched);
- can save a Finder-visible copy of each image: set `OMNIROUTE_IMAGE_EXPORT_DIR`, and ask for a `project_folder` to group images by project.

To restrict the worker to Tailscale peers, put `require_tailnet.py` next to `server.py` on a Linux worker with Tailscale and iproute2, and make this the first line of the worker's `image.env`:

```sh
python3 "$HOME/services/image-mcp/require_tailnet.py" || exit 1
```

## Limits

- macOS only on the client side; the launcher uses `/usr/bin/python3`.
- This is a local stdio connector, not a hosted HTTPS MCP server, so it doesn't work from Claude on the web or phone.
- Reference images must be readable on the Mac (or worker, in hosted mode). Files inside a Cowork VM need copying to the Mac first.
- A job interrupted by a reboot ends with an unknown outcome and is not replayed. A timed-out request may still be billed by your provider.
- Client separation prevents accidental mixing; it is not a security boundary between processes running as the same macOS user.

## Development

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_server test_bridge test_outputs
```

Tests use fake credentials, temporary folders and a localhost fake provider; nothing is billed. `test_hosted_e2e.py` runs against a real worker over SSH: set `OMNIROUTE_IMAGE_SSH_HOST` to a worker you own first. It uses fake credentials and no provider requests.

Editing the repo doesn't change an installed copy. To update, wait until no images are generating, copy the changed files into the install folder (and the worker, in hosted mode), then restart your clients. For plugin releases, bump `version` in `.claude-plugin/plugin.json`.
