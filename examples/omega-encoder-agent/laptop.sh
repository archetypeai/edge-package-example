# Sourced by build.sh and install.sh (laptop side). Run them from the repo folder.
# --env NAME is required and reads .env.NAME only: no default, no fallback, so a build or a
# download can never go to an environment you did not name.
set -eu
[ -f build_edge_image.py ] || { echo "run from the repo folder (where build_edge_image.py is)"; exit 1; }
ENV_NAME=""
ARGS=()
while [ $# -gt 0 ]; do
  case $1 in
    --env) ENV_NAME=${2:?--env needs a name}; shift 2 ;;
    --env=*) ENV_NAME=${1#--env=}; shift ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
[ -n "$ENV_NAME" ] || { echo "say which environment: --env prod (reads .env.prod)"; exit 1; }
[ -f ".env.$ENV_NAME" ] || { echo "no .env.$ENV_NAME: copy .env.example and fill in that environment's endpoint and your key"; exit 1; }
set -a; . "./.env.$ENV_NAME"; set +a
[ -n "${ATAI_API_ENDPOINT:-}" ] && [ -n "${ATAI_API_KEY:-}" ] || { echo ".env.$ENV_NAME needs ATAI_API_ENDPOINT and ATAI_API_KEY"; exit 1; }
echo "environment: $ENV_NAME -> $ATAI_API_ENDPOINT"
PACKAGES="packages.$ENV_NAME.env"            # what build.sh made here: blueprint, package ids, key folders
set -- "${ARGS[@]+"${ARGS[@]}"}"
