# Source from the repository root in each guest terminal. Only paths and an
# opaque alias belong here. The agent opt-in is deliberately separate.
umask 077
export OPSPILOT_HOST=lab-01
export OPSPILOT_LAB_DB="$HOME/.opspilot-lab/lab.sqlite3"
export OPSPILOT_SECRET_FILE="$HOME/.opspilot-lab/token"
