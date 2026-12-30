#!/usr/bin/env bash
# Run on the Pi:  sudo bash install_agent.sh
# Asks for a pairing code and a hotspot password, so neither lands in shell history.
set -euo pipefail
read -rsp "Pairing code (8+ letters/digits): " token; echo
read -rsp "Hotspot password (8+ letters/digits): " hotspot_password; echo
[[ $token =~ ^[A-Za-z0-9]{8,63}$ && $hotspot_password =~ ^[A-Za-z0-9]{8,63}$ ]] || { echo "8-63 letters/digits"; exit 1; }
user=${SUDO_USER:?run with sudo}
here=$(cd "$(dirname "$0")" && pwd)

install -m 644 "$here/pi_agent.py" /opt/amr_agent.py
(umask 077; echo "AMR_TOKEN=$token" > /etc/amr-agent.env)

cat > /etc/systemd/system/amr-agent.service <<EOF
[Unit]
Description=AMR network setup service
After=NetworkManager.service

[Service]
User=$user
EnvironmentFile=/etc/amr-agent.env
ExecStart=/usr/bin/python3 /opt/amr_agent.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

# Lets this user manage networks only, without sudo.
cat > /etc/polkit-1/rules.d/50-amr-agent.rules <<EOF
polkit.addRule(function(action, subject) {
  if (subject.user == "$user" && action.id.indexOf("org.freedesktop.NetworkManager.") == 0) {
    return polkit.Result.YES;
  }
});
EOF

# Low priority: NetworkManager uses the hotspot only when no saved Wi-Fi is available.
nmcli -g connection.id connection show amr-hotspot >/dev/null 2>&1 ||
  nmcli connection add type wifi ifname wlan0 con-name amr-hotspot autoconnect no ssid "AMR-$(hostname)"
nmcli connection modify amr-hotspot 802-11-wireless.mode ap 802-11-wireless.band bg \
  ipv4.method shared wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$hotspot_password" \
  connection.autoconnect yes connection.autoconnect-priority -10

systemctl daemon-reload
systemctl enable --now amr-agent
systemctl restart amr-agent
echo "Ready. Hotspot: AMR-$(hostname)  Port: 8765"
