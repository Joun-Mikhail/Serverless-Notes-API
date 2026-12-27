#!/bin/bash
# Boot script of both instances of campaign C (appended to user data after the settings:
# ROLE=loadgen|server, COMMIT, ENV_LINES). The instance terminates when it shuts down
# (launch setting) and shuts down after 170 minutes at the latest.
exec >> /var/log/notes-cmp.log 2>&1
shutdown -h +170
printf '%s\n' "$ENV_LINES" > /etc/notes-cmp.env
dnf install -y -q docker git
systemctl start docker
git clone -q https://github.com/Joun-Mikhail/Serverless-Notes-API /opt/src
cd /opt/src && git checkout -q "$COMMIT"
docker build -q -t notes-cmp -f scripts/comparison/Dockerfile .
RUN="docker run --network host --log-opt max-size=20m --env-file /etc/notes-cmp.env -v /var/log:/hostlog"
if [ "$ROLE" = loadgen ]; then
  # Backstop: restore the throttle after 120 minutes even if the test hangs.
  systemd-run --on-active=120min $(command -v docker) run --rm --network host --env-file /etc/notes-cmp.env notes-cmp python scripts/comparison/loadgen.py restore
  $RUN --name loadgen notes-cmp python -u scripts/comparison/loadgen.py run
  $RUN --rm notes-cmp python -u scripts/comparison/loadgen.py restore
  docker logs loadgen > /var/log/loadgen.log 2>&1
  cat /var/log/loadgen.log >> /var/log/notes-cmp.log
else
  TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
  IP=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4)
  mkdir -p /etc/notes-tls
  openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$IP" -addext "subjectAltName=IP:$IP" \
    -keyout /etc/notes-tls/key.pem -out /etc/notes-tls/cert.pem 2>/dev/null
  docker run -d --name web --network host --log-opt max-size=50m --env-file /etc/notes-cmp.env -v /etc/notes-tls:/tls:ro notes-cmp \
    gunicorn --chdir scripts/comparison -b 0.0.0.0:8443 -k gthread -w 4 --threads 8 --keep-alive 75 \
    --certfile /tls/cert.pem --keyfile /tls/key.pem server:app
  $RUN --rm -v /etc/notes-tls:/tls:ro -e SERVER_ADDRESS="$IP" -e CERT_FILE=/tls/cert.pem notes-cmp \
    python -u scripts/comparison/server_side.py
  docker logs web 2>&1 | grep -v request_completed | tail -40 >> /var/log/notes-cmp.log
fi
tail -c 200000 /var/log/notes-cmp.log > /var/log/notes-cmp.tail
docker run --rm --network host --env-file /etc/notes-cmp.env -v /var/log:/hostlog -e ROLE="$ROLE" notes-cmp \
  python -c "import os,pathlib,common; common.put('log-'+os.environ['ROLE'], pathlib.Path('/hostlog/notes-cmp.tail').read_bytes())"
shutdown -h now
