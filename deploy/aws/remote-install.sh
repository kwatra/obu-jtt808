#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 10 ]]; then
    echo "usage: remote-install.sh COMMIT SOURCE_CIDR TERMINAL_ID ARCHIVE ENABLE_TEST_TLS STATIC_IP ENABLE_DASHBOARD DASHBOARD_DOMAIN DASHBOARD_USERNAME DASHBOARD_PASSWORD_HASH_FILE" >&2
    exit 2
fi

commit="$1"
source_cidr="$2"
terminal_id="$3"
archive="$4"
enable_test_tls="$5"
static_ip="$6"
enable_dashboard="$7"
dashboard_domain="$8"
dashboard_username="$9"
dashboard_password_hash_file="${10}"

cleanup_dashboard_hash() {
    if [[ "$dashboard_password_hash_file" == /tmp/obu-jtt808-dashboard-password.hash ]]; then
        rm -f -- "$dashboard_password_hash_file"
    fi
}
trap cleanup_dashboard_hash EXIT

if [[ ! "$commit" =~ ^[0-9a-fA-F]{7,40}$ ]]; then
    echo "invalid commit identifier" >&2
    exit 2
fi
if [[ ! "$terminal_id" =~ ^[0-9]{12}$ ]]; then
    echo "the automated simulator deployment requires a 12-digit legacy terminal identity" >&2
    exit 2
fi
if [[ "$enable_test_tls" != "true" && "$enable_test_tls" != "false" ]]; then
    echo "ENABLE_TEST_TLS must be true or false" >&2
    exit 2
fi
if [[ "$enable_dashboard" != "true" && "$enable_dashboard" != "false" ]]; then
    echo "ENABLE_DASHBOARD must be true or false" >&2
    exit 2
fi
if [[ ! -f "$archive" ]]; then
    echo "application archive does not exist: $archive" >&2
    exit 2
fi

dashboard_password_hash=""
if [[ "$enable_dashboard" == "true" ]]; then
    if [[ "$dashboard_domain" != "$static_ip" &&
          ! "$dashboard_domain" =~ ^([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$ ]]; then
        echo "DASHBOARD_DOMAIN must be the static IP or a fully qualified DNS name" >&2
        exit 2
    fi
    if [[ ! "$dashboard_username" =~ ^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$ ]]; then
        echo "DASHBOARD_USERNAME contains unsupported characters" >&2
        exit 2
    fi
    if [[ ! -f "$dashboard_password_hash_file" ]]; then
        echo "dashboard password hash file does not exist" >&2
        exit 2
    fi
    dashboard_password_hash="$(tr -d '\r\n' <"$dashboard_password_hash_file")"
    if [[ ! "$dashboard_password_hash" =~ ^\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}$ ]]; then
        echo "dashboard password file must contain one Caddy bcrypt hash" >&2
        exit 2
    fi
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl openssl python3 sqlite3 tar

if ! getent group obu-jtt808 >/dev/null 2>&1; then
    groupadd --system obu-jtt808
fi
if ! id obu-jtt808 >/dev/null 2>&1; then
    useradd --system --gid obu-jtt808 \
        --home-dir /nonexistent --shell /usr/sbin/nologin obu-jtt808
fi

install -d -m 0755 -o root -g root /opt/obu-jtt808 /opt/obu-jtt808/releases
install -d -m 0750 -o root -g obu-jtt808 /etc/obu-jtt808 /etc/obu-jtt808/secrets
install -d -m 0750 -o obu-jtt808 -g obu-jtt808 /var/lib/obu-jtt808

release_dir="/opt/obu-jtt808/releases/$commit"
if [[ ! -f "$release_dir/.obu-release-ready" ]]; then
    if [[ -e "$release_dir" ]]; then
        echo "incomplete release directory already exists: $release_dir" >&2
        exit 1
    fi
    release_tmp="$(mktemp -d "/opt/obu-jtt808/releases/${commit}.tmp.XXXXXX")"
    tar -xzf "$archive" -C "$release_tmp"
    chown -R root:root "$release_tmp"
    chmod -R a+rX,go-w "$release_tmp"
    touch "$release_tmp/.obu-release-ready"
    mv "$release_tmp" "$release_dir"
fi
ln -sfn "$release_dir" /opt/obu-jtt808/current

secret_file="/etc/obu-jtt808/secrets/${terminal_id}.auth"
if [[ ! -f "$secret_file" ]]; then
    secret_tmp="$(mktemp)"
    openssl rand -hex 32 >"$secret_tmp"
    install -m 0640 -o root -g obu-jtt808 "$secret_tmp" "$secret_file"
    rm -f "$secret_tmp"
fi

if [[ ! -f /etc/obu-jtt808/devices.json ]]; then
    cat >/etc/obu-jtt808/devices.json <<EOF
{
  "devices": {
    "$terminal_id": {
      "enabled": true,
      "description": "AWS Lightsail pilot simulator",
      "auth_code_file": "$secret_file",
      "source_cidrs": ["$source_cidr"]
    }
  }
}
EOF
    chown root:obu-jtt808 /etc/obu-jtt808/devices.json
    chmod 0640 /etc/obu-jtt808/devices.json
fi

cat >/etc/obu-jtt808/server.env <<'EOF'
JTT808_PLAIN_ENABLED=true
JTT808_PLAIN_HOST=0.0.0.0
JTT808_PLAIN_PORT=6807
JTT808_TLS_ENABLED=false
JTT808_TLS_HOST=0.0.0.0
JTT808_TLS_PORT=6808
JTT808_TLS_MIN_VERSION=TLSv1.2
JTT808_TLS_CLIENT_AUTH=none
JTT808_METRICS_ENABLED=true
JTT808_METRICS_HOST=127.0.0.1
JTT808_METRICS_PORT=9108
JTT808_DASHBOARD_ENABLED=false
JTT808_DASHBOARD_HOST=127.0.0.1
JTT808_DASHBOARD_PORT=9110
JTT808_DEVICE_REGISTRY=/etc/obu-jtt808/devices.json
JTT808_DATABASE_PATH=/var/lib/obu-jtt808/jtt808.sqlite3
JTT808_REQUIRE_AUTH=true
JTT808_MAX_CONNECTIONS=100
JTT808_READ_TIMEOUT=180
JTT808_SHUTDOWN_GRACE=15
JTT808_MAX_FRAME_BYTES=4096
JTT808_MAX_JUNK_BYTES=8192
JTT808_MAX_FRAMES_PER_MINUTE=600
JTT808_LOG_LEVEL=INFO
EOF

if [[ "$enable_dashboard" == "true" ]]; then
    sed -i 's/^JTT808_DASHBOARD_ENABLED=false$/JTT808_DASHBOARD_ENABLED=true/' \
        /etc/obu-jtt808/server.env
    cat >>/etc/obu-jtt808/server.env <<'EOF'
JTT808_DASHBOARD_TILE_URL=https://tile.openstreetmap.org/{z}/{x}/{y}.png
JTT808_DASHBOARD_TILE_ATTRIBUTION='© OpenStreetMap contributors'
JTT808_DASHBOARD_TILE_ATTRIBUTION_URL=https://www.openstreetmap.org/copyright
EOF
fi

if [[ "$enable_test_tls" == "true" ]]; then
    install -d -m 0750 -o root -g obu-jtt808 /etc/obu-jtt808/tls
    if [[ ! -f /etc/obu-jtt808/tls/server.key || \
          ! -f /etc/obu-jtt808/tls/server.crt ]] || \
       ! openssl x509 -in /etc/obu-jtt808/tls/server.crt \
          -noout -checkip "$static_ip" >/dev/null 2>&1; then
        rm -f /etc/obu-jtt808/tls/server.key /etc/obu-jtt808/tls/server.crt
        openssl req \
            -x509 \
            -newkey rsa:3072 \
            -nodes \
            -days 30 \
            -keyout /etc/obu-jtt808/tls/server.key \
            -out /etc/obu-jtt808/tls/server.crt \
            -subj "/CN=$static_ip" \
            -addext "subjectAltName=IP:$static_ip" \
            -addext "basicConstraints=critical,CA:TRUE" \
            -addext "keyUsage=critical,keyCertSign,digitalSignature,keyEncipherment" \
            -addext "extendedKeyUsage=serverAuth" >/dev/null 2>&1
    fi
    chown root:obu-jtt808 /etc/obu-jtt808/tls/server.key /etc/obu-jtt808/tls/server.crt
    chmod 0640 /etc/obu-jtt808/tls/server.key /etc/obu-jtt808/tls/server.crt
    cat >>/etc/obu-jtt808/server.env <<'EOF'
JTT808_TLS_ENABLED=true
JTT808_TLS_CERT_FILE=/etc/obu-jtt808/tls/server.crt
JTT808_TLS_KEY_FILE=/etc/obu-jtt808/tls/server.key
EOF
    install -m 0644 -o ubuntu -g ubuntu \
        /etc/obu-jtt808/tls/server.crt /home/ubuntu/aws-test-server.crt
fi

chown root:obu-jtt808 /etc/obu-jtt808/server.env
chmod 0640 /etc/obu-jtt808/server.env
printf '%s\n' "$commit" >/etc/obu-jtt808/deployed-commit
chmod 0644 /etc/obu-jtt808/deployed-commit

cat >/etc/systemd/system/obu-jtt808.service <<'EOF'
[Unit]
Description=OBU JT/T 808 pilot server
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=obu-jtt808
Group=obu-jtt808
WorkingDirectory=/opt/obu-jtt808/current
EnvironmentFile=/etc/obu-jtt808/server.env
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 -m jtt808_server
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=5
TimeoutStopSec=30
UMask=0027
LimitNOFILE=8192
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ProtectKernelTunables=true
ProtectControlGroups=true
RestrictSUIDSGID=true
ReadWritePaths=/var/lib/obu-jtt808

[Install]
WantedBy=multi-user.target
EOF

runuser -u obu-jtt808 -- /bin/bash -c '
set -a
source /etc/obu-jtt808/server.env
set +a
cd /opt/obu-jtt808/current
/usr/bin/python3 -m jtt808_server --check-config
/usr/bin/python3 -m jtt808_server --migrate-only
'

systemctl daemon-reload
systemctl enable obu-jtt808 >/dev/null
systemctl restart obu-jtt808

ready=false
for _attempt in $(seq 1 30); do
    if curl --fail --silent --show-error http://127.0.0.1:9108/readyz >/dev/null; then
        ready=true
        break
    fi
    sleep 1
done

if [[ "$ready" != "true" ]]; then
    systemctl status obu-jtt808 --no-pager >&2 || true
    journalctl -u obu-jtt808 -n 100 --no-pager >&2 || true
    exit 1
fi

systemctl is-active --quiet obu-jtt808

if [[ "$enable_dashboard" == "true" ]]; then
    dashboard_ready=false
    for _attempt in $(seq 1 30); do
        if curl --fail --silent --show-error http://127.0.0.1:9110/ >/dev/null; then
            dashboard_ready=true
            break
        fi
        sleep 1
    done
    if [[ "$dashboard_ready" != "true" ]]; then
        echo "loopback dashboard did not become ready" >&2
        journalctl -u obu-jtt808 -n 100 --no-pager >&2 || true
        exit 1
    fi

    apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https gnupg
    caddy_key_tmp="$(mktemp)"
    curl --fail --silent --show-error --location \
        https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
        --output "$caddy_key_tmp"
    gpg --batch --yes --dearmor \
        --output /usr/share/keyrings/caddy-stable-archive-keyring.gpg \
        "$caddy_key_tmp"
    rm -f "$caddy_key_tmp"
    curl --fail --silent --show-error --location \
        https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt \
        --output /etc/apt/sources.list.d/caddy-stable.list
    chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg \
        /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -qq
    apt-get install -y -qq caddy

    caddy_version="$(caddy version | sed -E 's/^v?([0-9]+\.[0-9]+\.[0-9]+).*/\1/')"
    if ! dpkg --compare-versions "$caddy_version" ge "2.11.4"; then
        echo "Caddy 2.11.4 or newer is required; installed $caddy_version" >&2
        exit 1
    fi

    dashboard_tls_block=""
    if [[ "$dashboard_domain" == "$static_ip" ]]; then
        dashboard_tls_block=$'    tls {\n        issuer acme https://acme-v02.api.letsencrypt.org/directory {\n            profile shortlived\n        }\n    }'
    fi

    cat >/etc/caddy/Caddyfile <<EOF
{
    auto_https disable_redirects
    admin 127.0.0.1:2019
    default_sni $dashboard_domain
}

$dashboard_domain {
$dashboard_tls_block

    basic_auth {
        $dashboard_username $dashboard_password_hash
    }

    reverse_proxy 127.0.0.1:9110 {
        header_up Host 127.0.0.1:9110
        header_up -Authorization
    }

    header {
        Strict-Transport-Security "max-age=31536000"
        X-Robots-Tag "noindex, nofollow"
        -Server
    }
}
EOF
    chown root:caddy /etc/caddy/Caddyfile
    chmod 0640 /etc/caddy/Caddyfile
    caddy fmt --overwrite /etc/caddy/Caddyfile
    caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
    systemctl enable caddy >/dev/null
    systemctl restart caddy

    dashboard_https_ready=false
    for _attempt in $(seq 1 60); do
        dashboard_status="$(curl --silent --output /dev/null --write-out '%{http_code}' \
            --resolve "$dashboard_domain:443:127.0.0.1" \
            "https://$dashboard_domain/" || true)"
        if [[ "$dashboard_status" == "401" ]]; then
            dashboard_https_ready=true
            break
        fi
        sleep 2
    done
    if [[ "$dashboard_https_ready" != "true" ]]; then
        echo "Caddy HTTPS endpoint did not become ready with an authentication challenge" >&2
        journalctl -u caddy -n 100 --no-pager >&2 || true
        exit 1
    fi
else
    if systemctl list-unit-files caddy.service >/dev/null 2>&1; then
        systemctl disable --now caddy >/dev/null || true
    fi
fi

echo "OBU JT/T 808 server ready; commit=$commit; plain=6807; tls=$enable_test_tls; dashboard=$enable_dashboard"
