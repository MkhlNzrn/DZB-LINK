import os
import sys
import time
from pathlib import Path

import paramiko

HOST = "147.45.149.248"
ROOT = Path(__file__).resolve().parent.parent
BOT = ROOT / "bot"
SKIP_DIRS = {"bot", "__pycache__", ".git"}
SKIP_FILES = {"serve.py"}


def connect():
    wait = os.environ.get("DZB_WAIT") == "1"
    deadline = time.time() + (45 * 60 if wait else 0)
    last = "timeout"
    while True:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                HOST,
                username="root",
                password=os.environ["DZB_SSH_PW"],
                timeout=12,
                banner_timeout=25,
                auth_timeout=25,
            )
            return client
        except Exception as exc:
            last = type(exc).__name__
            try:
                client.close()
            except Exception:
                pass
            if time.time() >= deadline:
                print("ssh unavailable", last, flush=True)
                sys.exit(1)
            print("waiting for ssh", flush=True)
            time.sleep(20)


def run(client, command, timeout=300):
    print("RUN", command.splitlines()[0][:120], flush=True)
    _, stdout, stderr = client.exec_command(command, timeout=timeout)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    code = stdout.channel.recv_exit_status()
    if out.strip():
        print(out[-4000:], flush=True)
    if err.strip():
        print(err[-4000:], flush=True)
    print("EXIT", code, flush=True)
    return code


def mkdir_p(sftp, path):
    parts = path.strip("/").split("/")
    cur = ""
    for part in parts:
        cur += "/" + part
        try:
            sftp.stat(cur)
        except IOError:
            sftp.mkdir(cur)


def upload_site(sftp):
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, ROOT)
        remote = "/var/www/dzb" if rel == "." else "/var/www/dzb/" + rel.replace("\\", "/")
        mkdir_p(sftp, remote)
        for name in filenames:
            if name in SKIP_FILES:
                continue
            sftp.put(os.path.join(dirpath, name), remote + "/" + name)


def main():
    client = connect()
    print("connected", flush=True)
    run(client, "mkdir -p /var/www/dzb /opt/dzb-bot")
    sftp = client.open_sftp()
    upload_site(sftp)
    sftp.put(str(BOT / "bot.py"), "/opt/dzb-bot/bot.py")
    sftp.put(str(BOT / "nginx.conf"), "/opt/dzb-bot/nginx.conf")
    sftp.put(str(BOT / "dzb-bot.service"), "/opt/dzb-bot/dzb-bot.service")
    with sftp.file("/opt/dzb-bot/env", "w") as env:
        env.write(
            "BOT_TOKEN=" + os.environ["DZB_BOT_TOKEN"] + "\n"
            "TAPLINK_DATA=/var/www/dzb/data/taplink.js\n"
            "ADMIN_FILE=/opt/dzb-bot/admin_id\n"
            "TAPLINK_BACKUP=/opt/dzb-bot/taplink.js.bak\n"
            "SITE_URL=https://dzhambuev.ru/\n"
        )
    sftp.close()
    print("uploaded", flush=True)
    setup = r"""
set -e
if command -v apt-get >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y nginx python3
elif command -v dnf >/dev/null 2>&1; then
  dnf install -y nginx python3
elif command -v yum >/dev/null 2>&1; then
  yum install -y nginx python3
else
  echo "no package manager"
  exit 1
fi
install -d -m 755 /var/www/dzb /opt/dzb-bot
find /var/www/dzb -type d -exec chmod 755 {} \;
find /var/www/dzb -type f -exec chmod 644 {} \;
chmod 755 /opt/dzb-bot
chmod 644 /opt/dzb-bot/bot.py /opt/dzb-bot/nginx.conf /opt/dzb-bot/dzb-bot.service
chmod 600 /opt/dzb-bot/env
cp /opt/dzb-bot/dzb-bot.service /etc/systemd/system/dzb-bot.service
mkdir -p /etc/nginx/conf.d
rm -f /etc/nginx/sites-enabled/default /etc/nginx/conf.d/default.conf
python3 -m py_compile /opt/dzb-bot/bot.py
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 80/tcp
  ufw allow 443/tcp
fi
if systemctl is-active firewalld >/dev/null 2>&1; then
  firewall-cmd --permanent --add-service=http
  firewall-cmd --permanent --add-service=https
  firewall-cmd --reload
fi
if [ -f /etc/letsencrypt/live/dzhambuev.ru/fullchain.pem ] && [ -f /etc/letsencrypt/live/dzhambuev.ru/privkey.pem ]; then
  cp /opt/dzb-bot/nginx.conf /etc/nginx/conf.d/dzb.conf
else
  cat >/etc/nginx/conf.d/dzb.conf <<'EOF'
server {
    listen 80 default_server;
    server_name dzhambuev.ru www.dzhambuev.ru _;
    root /var/www/dzb;
    index index.html;
    charset utf-8;
    location = / {
        add_header Cache-Control "no-store";
        try_files /index.html =404;
    }
    location = /index.html {
        add_header Cache-Control "no-store";
    }
    location = /data/taplink.js {
        add_header Cache-Control "no-store";
    }
    location / {
        try_files $uri $uri/ =404;
    }
}
EOF
fi
nginx -t
systemctl daemon-reload
systemctl enable nginx
systemctl restart nginx
systemctl enable dzb-bot
systemctl restart dzb-bot
sleep 1
systemctl is-active nginx
systemctl is-active dzb-bot
ss -lntup | grep -E ':80|:443' || true
curl -fsS -o /dev/null -w "HTTP %{http_code}\n" -H "Host: dzhambuev.ru" http://127.0.0.1/ || true
curl -kfsS -o /dev/null -w "HTTPS %{http_code}\n" -H "Host: dzhambuev.ru" https://127.0.0.1/ || true
curl -fsS -o /dev/null -D - -H "Host: dzhambuev.ru" http://127.0.0.1/data/taplink.js | head -n 12 || true
"""
    code = run(client, setup, timeout=600)
    if code != 0:
        run(client, "systemctl status dzb-bot --no-pager -l | head -n 40 || true")
        run(client, "journalctl -u dzb-bot -n 40 --no-pager || true")
        print("DEPLOY_FAIL", flush=True)
        sys.exit(code)
    run(client, "journalctl -u dzb-bot -n 15 --no-pager || true")
    print("SITE_OK https://dzhambuev.ru/", flush=True)
    client.close()


if __name__ == "__main__":
    main()
