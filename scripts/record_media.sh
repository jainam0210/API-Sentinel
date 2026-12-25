#!/usr/bin/env bash
# Records docs/media with Playwright against the demo bookstore. Needs ffmpeg.
set -euo pipefail
cd "$(dirname "$0")/.."
pnpm -C web exec playwright test -c playwright.media.config.ts
video=$(find web/test-results/media -path '*workflow*' -name video.webm)
palette='palettegen=max_colors=80:stats_mode=diff'
ffmpeg -v error -y -i "$video" -vf "setpts=PTS/1.2,fps=6,scale=960:-1:flags=lanczos,split[a][b];[a]${palette}[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" docs/media/demo.gif
ls -l docs/media
