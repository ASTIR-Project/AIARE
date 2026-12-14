#!/bin/bash
set -eo pipefail
cd "$(dirname "$0")"
base=$(awk '/^FROM / {print $2}' Dockerfile)
image=astir-aiare-regression:dev004b-v1
case "${1:-}" in
  resolve-approved) ;;
  fetch-approved|build) grep -q ' --hash=sha256:' requirements.lock || { echo 'Missing reviewed lock' >&2; exit 1; };;
  *) echo 'Expected resolve-approved, fetch-approved or build' >&2; exit 2;;
esac
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$base")" = linux/arm64
ctx=$(mktemp -d /private/tmp/dev004b-build.XXXXXXXX)
trap 'rm -rf "$ctx"' EXIT
if [[ $1 != build ]]; then
  mkdir "$ctx/wheels"
  args=()
  input=requirements.in
  if [[ $1 == fetch-approved ]]; then
    input=requirements.lock
    args+=(--require-hashes)
  fi
  cp "$input" "$ctx/input"
  docker run --rm --pull never --platform linux/arm64 --read-only --cap-drop ALL \
    --security-opt no-new-privileges:true --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,size=512m \
    --mount "type=bind,src=$ctx/input,dst=/pins,readonly" \
    --mount "type=bind,src=$ctx/wheels,dst=/out" "$base" \
    python -I -B -m pip --isolated download --disable-pip-version-check --no-cache-dir \
    --only-binary=:all: "${args[@]}" -r /pins -d /out
  python3 -I -B lock.py "$ctx/wheels" > "$ctx/candidate"
  if [[ $1 == resolve-approved ]]; then
    cat "$ctx/candidate"
  else
    cmp requirements.lock "$ctx/candidate"
  fi
  cache=$(mktemp -d /private/tmp/dev004b-cache.XXXXXXXX)
  mv "$ctx/wheels" "$cache/"
  cp "$ctx/candidate" "$cache/requirements.lock"
  echo "CACHE=$cache"
  exit
fi
: "${CACHE:?Set CACHE to the printed cache directory}"
mkdir "$ctx/wheels"
python3 -I -B lock.py "$CACHE/wheels" "$ctx/wheels" > "$ctx/candidate"
cmp requirements.lock "$ctx/candidate"
rm "$ctx/candidate"
cp Dockerfile requirements.lock "$ctx/"
docker build --platform linux/arm64 --network none --pull=false \
  --label "dev004b.lock=$(shasum -a 256 requirements.lock | awk '{print $1}')" -t "$image" "$ctx"
docker image inspect --format '{{.Id}}' "$image"
