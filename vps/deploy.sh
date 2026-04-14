#!/bin/bash
# One-shot deploy script for the HotelDO VPS service.
# Run on a fresh Ubuntu 22.04 VPS: bash deploy.sh
set -e

REPO_URL="https://github.com/Edy182/vb-travel-assistant.git"
SERVICE_DIR="/opt/hoteldo-vps"
PORT="8081"

echo "=== Installing system deps ==="
apt-get update
apt-get install -y python3 python3-pip python3-venv git nginx curl

echo "=== Cloning repo ==="
rm -rf "$SERVICE_DIR"
git clone "$REPO_URL" "$SERVICE_DIR"
cd "$SERVICE_DIR"

echo "=== Python venv + deps ==="
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install flask playwright python-dotenv anthropic psycopg2-binary gunicorn requests

echo "=== Playwright Chromium ==="
playwright install --with-deps chromium

echo "=== .env template ==="
cat > "$SERVICE_DIR/.env" <<EOF
VPS_AUTH_TOKEN=CHANGEME_random_long_string
HOTELDO_USER=
HOTELDO_PASS=
ANTHROPIC_API_KEY=
EOF
echo "!!! Edit $SERVICE_DIR/.env with your real credentials before starting."

echo "=== systemd service ==="
cat > /etc/systemd/system/hoteldo-vps.service <<EOF
[Unit]
Description=HotelDO VPS scraper service
After=network.target

[Service]
User=root
WorkingDirectory=$SERVICE_DIR
Environment="PYTHONUNBUFFERED=1"
EnvironmentFile=$SERVICE_DIR/.env
ExecStart=$SERVICE_DIR/venv/bin/gunicorn vps.hoteldo_service:app --bind 0.0.0.0:$PORT --timeout 600 --workers 2
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable hoteldo-vps
echo "!!! After editing .env, run: systemctl start hoteldo-vps"

echo "=== nginx reverse proxy (optional, for HTTPS later) ==="
cat > /etc/nginx/sites-available/hoteldo <<EOF
server {
    listen 80 default_server;
    server_name _;

    location / {
        proxy_pass http://127.0.0.1:$PORT;
        proxy_set_header Host \$host;
        proxy_read_timeout 600;
    }
}
EOF
ln -sf /etc/nginx/sites-available/hoteldo /etc/nginx/sites-enabled/hoteldo
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

echo ""
echo "=== DONE ==="
echo "Next steps:"
echo "  1. nano $SERVICE_DIR/.env  (add real credentials)"
echo "  2. systemctl start hoteldo-vps"
echo "  3. Test: curl http://localhost:$PORT/health"
echo "  4. From outside: curl http://YOUR_VPS_IP/health"
