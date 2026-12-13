#!/usr/bin/env bash
# Publish the website in site/ to GitHub Pages.
#
# The site lives in its own public repository, quantum-rust/focusflow-site,
# which GitHub Pages serves from its main branch at
#   https://quantum-rust.github.io/focusflow-site/
# The FocusFlow code stays in its own (private) repository; only site/ is
# published. This copies the committed site/ folder there and pushes it.
#
#   ./scripts/publish-site.sh                 # the default repository
#   SITE_REPO=https://github.com/me/other.git ./scripts/publish-site.sh
#
# It pushes over HTTPS with the GitHub CLI's login (gh auth login), for this
# command only, and commits as the account's GitHub "noreply" address so no
# personal email appears in the public repository.
set -euo pipefail
cd "$(dirname "$0")/.."
SITE_REPO=${SITE_REPO:-https://github.com/quantum-rust/focusflow-site.git}
SITE_AUTHOR=${SITE_AUTHOR:-$(git config user.name)}
SITE_EMAIL=${SITE_EMAIL:-1266669+quantum-rust@users.noreply.github.com}
BRANCH=main
# Use gh's login for this command's HTTPS pushes, without changing git config.
git() { command git -c credential.helper= -c credential.helper='!gh auth git-credential' "$@"; }

if [ -n "$(git status --porcelain -- site)" ]; then
  echo "site/ has uncommitted changes: commit them first, so the published site matches a commit." >&2
  exit 1
fi
SRC=$(git rev-parse --short HEAD)

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
if git ls-remote --exit-code --heads "$SITE_REPO" "$BRANCH" >/dev/null 2>&1; then
  git clone -q --depth 1 --branch "$BRANCH" "$SITE_REPO" "$WORK"
else
  echo "First publish: starting the $BRANCH branch."
  git init -q -b "$BRANCH" "$WORK"
  git -C "$WORK" remote add origin "$SITE_REPO"
fi

# Replace the published files with site/ exactly as committed.
git -C "$WORK" rm -rqf --ignore-unmatch . >/dev/null
git archive HEAD site | tar -x -C "$WORK" --strip-components=1
touch "$WORK/.nojekyll"   # serve the files as they are (no Jekyll processing)
git -C "$WORK" add -A
if git -C "$WORK" diff --cached --quiet; then
  echo "The published site is already up to date."
  exit 0
fi
git -C "$WORK" -c user.name="$SITE_AUTHOR" -c user.email="$SITE_EMAIL" \
  commit -q -m "Publish site from FocusFlow $SRC"
git -C "$WORK" push -q origin "HEAD:refs/heads/$BRANCH"
echo "Published site from $SRC: https://quantum-rust.github.io/focusflow-site/ (allow a minute)"
