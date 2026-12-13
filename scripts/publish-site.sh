#!/usr/bin/env bash
# Publish the website in site/ to Codeberg Pages.
#
# Codeberg serves a repository's "pages" branch at
#   https://denisotoole.codeberg.page/focusflow/
# This copies the committed site/ folder onto that branch (creating it the
# first time) and pushes it. The site's source stays in site/ on devel.
#
#   ./scripts/publish-site.sh            # remote "focusflow"
#   ./scripts/publish-site.sh origin     # another remote
set -euo pipefail
cd "$(dirname "$0")/.."
REMOTE=${1:-focusflow}

if [ -n "$(git status --porcelain -- site)" ]; then
  echo "site/ has uncommitted changes: commit them first, so the published site matches a commit." >&2
  exit 1
fi
SRC=$(git rev-parse --short HEAD)

WORK=$(mktemp -d)
cleanup() { git worktree remove --force "$WORK" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT

if git ls-remote --exit-code --heads "$REMOTE" pages >/dev/null 2>&1; then
  git fetch -q "$REMOTE" pages
  git worktree add -q --detach "$WORK" "$REMOTE/pages"
else
  echo "Creating the pages branch."
  git worktree add -q --detach "$WORK"
  git -C "$WORK" checkout -q --orphan pages-new
fi

# Replace the branch's files with site/ exactly as committed.
git -C "$WORK" rm -rqf --ignore-unmatch . >/dev/null
git archive HEAD site | tar -x -C "$WORK" --strip-components=1
git -C "$WORK" add -A
if git -C "$WORK" diff --cached --quiet; then
  echo "The published site is already up to date."
  exit 0
fi
git -C "$WORK" commit -q -m "Publish site from $SRC"
git -C "$WORK" push -q "$REMOTE" HEAD:refs/heads/pages
echo "Published site from $SRC: https://denisotoole.codeberg.page/focusflow/ (allow a minute)"
