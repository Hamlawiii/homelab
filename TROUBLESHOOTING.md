# Troubleshooting

Problems I hit while building this, and what fixed them. In the examples, `192.168.1.50` is the server's home IP and `100.64.0.10` is its Tailscale IP.

## Installing Ubuntu Server

### No Wi-Fi card in the installer, `iwlwifi` error -110

**Cause:** Windows Fast Startup had left the Intel Wi-Fi card half-asleep.

**Fix:** power off, unplug the charger, hold the power button for 30 seconds, then boot the installer again.

### Installer crashes after saving the Wi-Fi details

**Cause:** an installer bug while reading the list of networks (`NetlinkDumpInterrupted`).

**Fix:** choose **Continue without network**, finish the install, then set up Wi-Fi with netplan. Two YAML details matter: `wifis:` must be indented under `network:`, and `dhcp4: true` needs the space.

### Wi-Fi drops now and then on an Intel card

**Fix:** turn off power saving in `/etc/modprobe.d/iwlwifi-powersave.conf`, then reboot:

```
options iwlwifi power_save=0
options iwlmvm power_scheme=1
```

## DNS

### AdGuard Home can't use port 53

**Cause:** `systemd-resolved` is already listening on it.

**Fix:**

```bash
sudo mkdir -p /etc/systemd/resolved.conf.d
printf "[Resolve]\nDNS=127.0.0.1\nDNSStubListener=no\n" | sudo tee /etc/systemd/resolved.conf.d/adguardhome.conf
sudo mv /etc/resolv.conf /etc/resolv.conf.backup
sudo ln -s /run/systemd/resolve/resolv.conf /etc/resolv.conf
sudo systemctl reload-or-restart systemd-resolved
```

The server now uses AdGuard for its own DNS, so it can't look anything up while AdGuard is stopped.

### Containers can't resolve names, but AdGuard works

Uptime Kuma showed `getaddrinfo ENOTFOUND` for a site that was up.

**Cause:** a DNS loop. AdGuard was set as the DNS server for my whole Tailscale network, and the server itself was accepting Tailscale's DNS settings. Its lookups went to Tailscale, which sent them back to the same server and returned `SERVFAIL`. Docker containers copy the host's DNS settings, so they broke too.

**Check:** the first command works and the second fails.

```bash
dig @192.168.1.50 example.com
dig @100.100.100.100 example.com
```

**Fix:** stop the server from accepting Tailscale's DNS, then restart the container so it picks up the change:

```bash
sudo tailscale set --accept-dns=false
docker restart uptime-kuma
```

### Containers time out when they query AdGuard on the same machine

**Cause:** UFW blocks traffic from Docker's internal networks to the host.

**Fix:** allow Docker's address range to reach DNS, and the dashboard if you monitor it. Mine is on port 8080.

```bash
sudo ufw allow from 172.16.0.0/12 to any port 53
sudo ufw allow from 172.16.0.0/12 to any port 8080 proto tcp
```

### An iPhone still shows ads after changing its DNS

1. When you remove the old DNS servers, tap ⊖ **and then the red Delete button**. With ⊖ alone, the change is silently undone.
2. On the same Wi-Fi screen, turn off **Limit IP Address Tracking** and **Use Connectivity Assist**. Both can go around your DNS server.

My ad-block test score went from 5% to 96% after the second step.

### Brave ignores the DNS server

**Fix:** Settings → Privacy & security → Security → turn off **Use secure DNS**.

### DNS drops for a minute or two when AdGuard updates

This is normal, because the updater restarts the service. Back up `AdGuardHome.yaml` first, and update when nobody is online.

## Updates

### "System restart required" keeps showing at login

Automatic updates install new kernels, but on my setup they don't reboot. See what is waiting:

```bash
cat /var/run/reboot-required.pkgs
```

After rebooting, check that everything came back:

```bash
uname -r
systemctl status AdGuardHome --no-pager
docker ps
```

### `Could not get lock /var/lib/apt/lists/lock`

Another update is running, probably the automatic daily one. Wait a few minutes. Don't kill it or delete the lock file.

## Storage

### Stop a full media folder from taking DNS down

Media sits on its own LVM volume, so filling it can't fill the system disk. This assumes free space in a volume group called `ubuntu-vg`:

```bash
sudo lvcreate -L 100G -n media ubuntu-vg
sudo mkfs.ext4 -m 0 -L media /dev/ubuntu-vg/media
```

Mount it with `nofail` in `/etc/fstab`, so the server still boots if the volume has a problem. Start small: ext4 can grow while it is in use, but shrinking it means unmounting first.

## ntfy

### Messages reach the app, but there is no lock-screen alert on iPhone

**Fix:** unsubscribe from the topic, close the app, open it again and resubscribe. Also check that the server address in the app matches `NTFY_BASE_URL` exactly.
