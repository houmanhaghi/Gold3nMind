#!/bin/bash
# One-time setup on an Ubuntu/Debian server. Run it from the project folder:  bash server/setup.sh
set -e
cd "$(dirname "$0")/.."
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
chmod +x server/*.sh runners/*.sh
mkdir -p server/logs reports
echo
echo "Server time zone: $(timedatectl show -p Timezone --value 2>/dev/null || date +%Z)"
echo "If it is not Asia/Tehran:  sudo timedatectl set-timezone Asia/Tehran"
echo "Next: steps 3-6 of server/README.md (GitHub key, Bale bot, first run, crontab)."
