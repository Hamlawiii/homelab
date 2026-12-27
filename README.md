# Homelab

A small home server that reuses my old laptop: 4 GB of RAM, a hard drive and Wi-Fi only.

It blocks ads and trackers for the whole house, streams my music, sends alerts to my phone, and gives me remote access without opening any ports on the router.

This is a snapshot of my setup, not a maintained project. Take whatever is useful.

## Hardware

- Asus VivoBook X540NA: Celeron N3350 (2 cores), 4 GB RAM, 500 GB hard drive
- Ubuntu Server 26.04 LTS
- Runs plugged in with the lid closed and the battery capped at 60%

## What runs on it

| Service | What it does | How it runs |
|---|---|---|
| [AdGuard Home](https://github.com/AdguardTeam/AdGuardHome) | Blocks ads and trackers at the DNS level | Native |
| [Tailscale](https://tailscale.com) | Private remote access, and ad blocking away from home | Native |
| [Uptime Kuma](https://github.com/louislam/uptime-kuma) | Watches the services and reports when one goes down | Docker |
| [iSponsorBlockTV](https://github.com/dmunozv04/iSponsorBlockTV) | Mutes and skips YouTube ads on the TV | Docker |
| [Navidrome](https://www.navidrome.org) | Streams my own music | Docker |
| [ntfy](https://ntfy.sh) | Push alerts to the phone | Docker |
| [Maloja](https://github.com/krateng/maloja) | Private listening history | Docker |

AdGuard Home runs outside Docker so DNS doesn't depend on Docker being up.

## Compose files

Each service has its own folder in [`compose/`](compose/). On the server they live in `/srv/<name>/`, with a `data` folder beside each `compose.yaml`.

```bash
cd /srv/<name>
mkdir -p data        # create it yourself so it belongs to your user, not root
docker compose up -d
```

Before you start them:

- **ntfy and Maloja:** copy `.env.example` to `.env` and set your Tailscale IP.
- **ntfy:** every topic needs a login. Create a user with `docker exec -it ntfy ntfy user add --role=admin <name>`.
- **iSponsorBlockTV:** pair your TV first by running this in its folder:
  ```bash
  docker run --rm -it -v ./data:/app/data ghcr.io/dmunozv04/isponsorblocktv --setup-cli
  ```
- **Navidrome:** it expects music in `/srv/media/music`. `compose.override.yaml` connects it to Maloja, so start Maloja first, or delete that file if you don't want Maloja.
- **User ID:** Navidrome, ntfy and Maloja run as user 1000. Check yours with `id -u`.

### Private listening history

Navidrome can send plays to any ListenBrainz-compatible server. Here it sends them to Maloja on the same machine, so the history never leaves the house.

Maloja sits on a Docker network with outbound internet switched off (`enable_ip_masquerade: "false"`) and is published only on the Tailscale address. Its stats pages open without a login, so don't expose it any wider than that.

## Encrypted DNS

AdGuard Home sends its lookups to Cloudflare over DNS-over-HTTPS (DoH), so my internet provider can't read them. This covers every device that uses AdGuard for DNS, including my phone and laptop away from home over Tailscale.

If you set this up, check **Fallback DNS servers** in AdGuard's DNS settings. Leave it empty or use only encrypted servers (`https://` or `tls://`). A plain IP address there can send lookups out unencrypted.

What it doesn't do:

- **It doesn't hide everything from the provider.** They still see the IP addresses you connect to, and often the site name when a connection starts.
- **It moves trust, it doesn't remove it.** Cloudflare sees the lookups instead.
- **It doesn't protect data a company already holds about you,** such as your account details with a phone or internet provider.

## Music scripts

These run on my main laptop, not the server. The laptop holds the master copy of the music, and the server gets an exact mirror.

| Script | What it does |
|---|---|
| [`music-add.py`](scripts/music-add.py) | Fetches missing lyrics from LRCLIB, warns about duplicates, then syncs to the server |
| [`nd-trash-1star.py`](scripts/nd-trash-1star.py) | Rate a song 1 star in your music app, and this moves it to the laptop's trash |
| [`fix-orphan-lyrics.py`](scripts/fix-orphan-lyrics.py) | Moves lyric files back beside their songs after Picard moves them to another folder |

The first two show what they will do and wait for a `yes`. `music-add.py` also stops if a sync would delete anything, unless you pass `--allow-delete`. `fix-orphan-lyrics.py` only does a dry run unless you pass `--apply`.

They expect a Linux desktop with `rsync`, SSH key access to the server, `gio` for the trash, and `python3-mutagen`. Music goes in `~/Music/library`.

`~/.config/music-add.conf`:

```
HOMELAB_USER=your_ssh_user
HOMELAB_HOSTS=192.168.1.50,100.64.0.10
HOMELAB_MUSIC=/srv/media/music/
```

`~/.config/nd-cleanup.conf` (run `chmod 600` on it, or the script won't start):

```
ND_URL=http://192.168.1.50:4533
ND_USER=your_navidrome_user
ND_PASS=your_navidrome_password
```

## Good to know before you copy this

- **Ports published by Docker bypass UFW.** That is fine behind a router with no port forwarding. It is not fine on a server with a public IP.
- **If AdGuard goes down, so does the internet** for every device that uses it for DNS. Update and reboot when nobody is online.
- **DNS blocking can't remove every ad.** YouTube and Instagram serve ads from the same domains as their content.
- **The server can't report its own death.** Uptime Kuma and ntfy run on the same machine, so if it dies, no alert goes out.

Problems I hit along the way, and the fixes, are in [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
