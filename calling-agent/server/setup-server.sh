#!/bin/bash
# Calling-agent server setup: WireGuard tunnel + Asterisk PJSIP (WG-only SIP)
# + Python AudioSocket agent (localhost). Idempotent-ish; secrets generated
# on-server, never printed. Run as root on the Hostinger box.
set -euo pipefail
DIR=/root/calling-agent
mkdir -p "$DIR" /etc/wireguard
umask 077

# --- WireGuard: server 10.66.0.1, phone 10.66.0.2 ---
if [ ! -f /etc/wireguard/server.key ]; then
  wg genkey > /etc/wireguard/server.key
  wg genkey > /etc/wireguard/phone.key
fi
SRV_PUB=$(wg pubkey < /etc/wireguard/server.key)
PHONE_PUB=$(wg pubkey < /etc/wireguard/phone.key)
PHONE_KEY=$(cat /etc/wireguard/phone.key)
SRV_KEY=$(cat /etc/wireguard/server.key)
SERVER_IP=$(curl -s4 ifconfig.me || hostname -I | awk '{print $1}')
cat > /etc/wireguard/wg0.conf <<EOF
[Interface]
Address = 10.66.0.1/24
ListenPort = 51820
PrivateKey = REDACTED
[Peer]
PublicKey = $PHONE_PUB
AllowedIPs = 10.66.0.2/32
EOF
cat > "$DIR/phone-wg.conf" <<EOF
[Interface]
PrivateKey = REDACTED
Address = 10.66.0.2/32
DNS = SERVER_IP
[Peer]
PublicKey = $SRV_PUB
Endpoint = $SERVER_IP:51820
AllowedIPs = 10.66.0.1/32
PersistentKeepalive = 25
EOF
chmod 600 /etc/wireguard/wg0.conf "$DIR/phone-wg.conf"
systemctl enable --now wg-quick@wg0

# --- SIP secret ---
if [ ! -f "$DIR/sip-password.txt" ]; then
  head -c 24 /dev/urandom | base64 | tr -d '/+=' > "$DIR/sip-password.txt"
fi
SIP_PW=$(cat "$DIR/sip-password.txt")

# --- Asterisk PJSIP: transport bound to WG interface only ---
cat > /etc/asterisk/pjsip.conf <<EOF
[transport-udp]
type=transport
protocol=udp
bind=10.66.0.1:5060
local_net=10.66.0.0/24

[gateway]
type=endpoint
transport=transport-udp
context=gateway-incoming
disallow=all
allow=g722,alaw,ulaw
auth=gateway-auth
aors=gateway
dtmf_mode=rfc4733
direct_media=no
rtp_symmetric=yes
force_rport=yes
rewrite_contact=yes
media_address=10.66.0.1

[gateway-auth]
type=auth
auth_type=userpass
username=gateway
password=REDACTED

[gateway]
type=aor
max_contacts=1
remove_existing=yes
qualify_frequency=30

[gateway-identify]
type=identify
endpoint=gateway
match=10.66.0.2/32
EOF

cat > /etc/asterisk/extensions.conf <<'EOF'
[agent-bridge]
; Answered outbound leg lands here -> Python agent talks
exten => 700,1,NoOp(Agent bridge ${UNIQUEID})
 same => n,Answer()
 same => n,Wait(1)
 same => n,AudioSocket(${UUID()},127.0.0.1:9092)
 same => n,Hangup()

[gateway-incoming]
; Inbound SIM calls: agent does NOT answer yet (personal number).
; Gateway only answers GSM leg on 200 OK, so Congestion = caller hears busy.
exten => _+X.,1,NoOp(Inbound SIM call from ${CALLERID(num)} to ${EXTEN} - not answered)
 same => n,Congestion(5)
 same => n,Hangup()
exten => _X.,1,NoOp(Inbound SIM call from ${CALLERID(num)} to ${EXTEN} - not answered)
 same => n,Congestion(5)
 same => n,Hangup()
EOF

cat > /etc/asterisk/rtp.conf <<'EOF'
[general]
rtpstart=10000
rtpend=10100
EOF

# --- Agent systemd service ---
cat > /etc/systemd/system/calling-agent.service <<EOF
[Unit]
Description=Calling agent (AudioSocket, Hindi script)
After=network.target asterisk.service
[Service]
WorkingDirectory=$DIR
ExecStart=/root/code-agent-model/venv/bin/python $DIR/agent.py
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF

# --- Firewall: SSH + WireGuard only; SIP/RTP reachable only inside tunnel ---
ufw allow 22/tcp >/dev/null
ufw allow 51820/udp >/dev/null
ufw --force enable >/dev/null

systemctl enable asterisk >/dev/null 2>&1 || true
systemctl restart asterisk
systemctl daemon-reload
systemctl enable --now calling-agent
sleep 2
echo "wg: $(wg show wg0 | head -3 | tr '\n' ' ')"
asterisk -rx "pjsip show endpoints" | head -8
asterisk -rx "dialplan show agent-bridge" | head -8
ss -tulnp | grep -E '5060|9092|51820' || true
systemctl is-active asterisk calling-agent wg-quick@wg0
