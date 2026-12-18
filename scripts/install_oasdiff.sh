#!/usr/bin/env bash
set -euo pipefail
version=1.46.0
if [[ $(uname -sm) != 'Linux x86_64' ]]; then
  echo 'Only Linux amd64 has a verified digest' >&2
  exit 1
fi
dest=${1:-.bin}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl --proto '=https' --proto-redir '=https' -fsSL "https://github.com/oasdiff/oasdiff/releases/download/v$version/oasdiff_${version}_linux_amd64.tar.gz" -o "$tmp/archive"
echo "f426537c8798109d096d2b72e63b02bfcc1de03f3b732c215032b872f76b39c9  $tmp/archive" | sha256sum -c -
tar -xzf "$tmp/archive" -C "$tmp" oasdiff
install -Dm755 "$tmp/oasdiff" "$dest/oasdiff"
"$dest/oasdiff" --version
