#!/usr/bin/env bash
set -euo pipefail

smoke_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${smoke_dir}/.." && pwd)"
compose_file="${smoke_dir}/docker-compose.yml"
compose_project="django-pgpubsub-smoke"
port="${PGPUBSUB_POSTGRES_PORT:-55432}"
database_url="${DATABASE_URL:-postgres://postgres:postgres@127.0.0.1:${port}/django_pgpubsub}"
if [[ -n "${PYTHON:-}" ]]; then
  python="${PYTHON}"
elif [[ -x "${repo_root}/.venv/bin/python" ]]; then
  python="${repo_root}/.venv/bin/python"
else
  python="python3"
fi

cleanup() {
  docker compose --project-name "${compose_project}" -f "${compose_file}" down --volumes
}
trap cleanup EXIT

cd "${repo_root}"
docker compose --project-name "${compose_project}" -f "${compose_file}" up --detach --wait

export DATABASE_URL="${database_url}"
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-settings}"

"${python}" manage.py migrate --noinput
"${python}" "${smoke_dir}/smoke_test.py"
