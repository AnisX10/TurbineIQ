#!/usr/bin/env bash
# Claim a one-shot run of the adaptivity protocol: refuse if the branch already holds one of the
# files named after the folder, else push STARTED.txt to the branch. The check reads the branch
# tip, not the commit that triggered the run, so "Re-run all jobs" and a second push both stop
# here. "Re-run failed jobs" still works once the plan job has succeeded, because it is skipped then.
# If the plan job failed after its claim, see "Conduct" in docs/project/ADAPTIVITY_PROTOCOL.md.
#
#     adaptivity-claim.sh check docs/validation/research/<folder> <result file>
#     adaptivity-claim.sh claim docs/validation/research/<folder> <result file>
set -euo pipefail
step=$1 out=$2 result=$3

git fetch -q origin "$GITHUB_REF_NAME"
tip=$(git rev-parse FETCH_HEAD)
for file in STARTED.txt "$result"; do
  if git cat-file -e "$tip:$out/$file" 2>/dev/null; then
    echo "$out/$file is already on $GITHUB_REF_NAME: this run happens once"
    exit 1
  fi
done
[ "$step" = claim ] || exit 0

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout -q --detach "$tip"
mkdir -p "$out"
{
  echo "commit: $GITHUB_SHA"
  echo "run: $GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
  echo "started: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$out/STARTED.txt"
git add "$out/STARTED.txt"
git commit -qm "Adaptivity protocol: $(basename "$out") started"
# No force and no retry: if someone pushed in between, or claimed first, this fails and nothing runs.
git push -q origin "HEAD:$GITHUB_REF_NAME"
