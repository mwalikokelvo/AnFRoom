"""Free Shelf — external free resources, honestly labelled.

Smallest KevoRoom slice beside the own-app shelf (app_shelf.py): a
curated catalogue of official sites for development, tools, privacy
and learning. Seed provenance: entries corroborated by two
independent source lists in the Dec 30, 2026 reconcile (bucket
add-KevoRoom, sources=both; starred entries first), ancillary,
generic, Discord and Reddit entries excluded, every URL HEAD-checked
2026-12-30 (404s dropped; none in the final seed). Blurbs are
original. Licence is "verify-on-site" unless the open-source or
free-tier nature of the project is evident; verify-on-site always
pairs with cost "check". This shelf offers no download of its own:
each card opens the official site, where any download, account and
terms live. Piracy indexes are banned as entries, never linked.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

CHECKED = "2026-12-30"
CATEGORIES = ("dev", "tools", "privacy", "learning")
LICENCES = ("open-source", "free-tier", "freemium", "verify-on-site")
COSTS = ("free", "free-tier", "freemium", "check")

# Piracy / index hosts that must never appear as a shelf entry,
# including subdomains. The reconcile curated official sites such
# indexes point to; the indexes themselves stay out.
BANNED_DOMAINS = (
    "fmhy.net", "fmhy.pages.dev", "thepiratebay.org", "1337x.to",
    "rarbg.to", "yts.mx", "eztv.re", "nyaa.si", "torrentgalaxy.to",
    "limetorrents.lol", "kickasstorrents.to", "magnetdl.com",
    "torrentdownloads.me", "ext.to", "btdig.com", "solidtorrents.to",
    "9anime.to", "aniwatch.to", "fmovies.to", "soap2day.to",
    "libgen.is", "z-lib.io", "annas-archive.org", "sci-hub.se",
    "oceanofpdf.com", "pdfdrive.com", "steamunlocked.net",
    "fitgirl-repacks.site", "dodi-repacks.site", "gog-games.to",
)

# (id, name, url, category, licence, cost, account_needed, blurb)
# account_needed: True / False / None (unknown — check on site).
_RAW = [
    ('alwaysdata', 'alwaysdata', 'https://www.alwaysdata.com/en/', 'dev', 'free-tier', 'free-tier', True, 'Small hosted platform for websites and apps with a free starting tier.'),
    ('cloudflare-pages', 'Cloudflare Pages', 'https://www.cloudflare.com/products/pages/', 'dev', 'free-tier', 'free-tier', True, "Static-site hosting on Cloudflare's network with Git-based deploys."),
    ('cloudflare-workers', 'Cloudflare Workers', 'https://www.cloudflare.com/products/workers/', 'dev', 'free-tier', 'free-tier', True, 'Serverless functions running close to visitors, free tier to start.'),
    ('github-pages', 'GitHub Pages', 'https://docs.github.com/en/pages', 'dev', 'free-tier', 'free-tier', True, 'Publish a static site straight from a GitHub repository.'),
    ('appwrite', 'Appwrite', 'https://appwrite.io/', 'dev', 'open-source', 'free', False, 'Self-hostable backend with auth, databases and storage for apps.'),
    ('coolify', 'Coolify', 'https://coolify.io/', 'dev', 'open-source', 'free', False, 'Self-hosted deploy platform for apps and databases on your server.'),
    ('code-server', 'code-server', 'https://coder.com/', 'dev', 'open-source', 'free', False, 'Run VS Code in the browser from a server you control.'),
    ('hoppscotch', 'Hoppscotch', 'https://hoppscotch.io/', 'dev', 'open-source', 'free', False, 'API client in the browser for testing HTTP and realtime endpoints.'),
    ('firecamp', 'Firecamp', 'https://firecamp.dev/', 'dev', 'verify-on-site', 'check', None, 'API workspace for HTTP, GraphQL, WebSocket and socket testing.'),
    ('strapi', 'Strapi', 'https://strapi.io/', 'dev', 'open-source', 'free', False, 'Headless CMS you host yourself and query over APIs.'),
    ('surge', 'Surge', 'https://surge.sh/', 'dev', 'free-tier', 'free-tier', True, 'Publish static sites from the command line in seconds.'),
    ('vercel', 'Vercel', 'https://vercel.com/', 'dev', 'freemium', 'freemium', True, 'Frontend hosting and deploys; free tier, paid plans beyond it.'),
    ('neocities', 'Neocities', 'https://neocities.org/', 'dev', 'free-tier', 'free-tier', True, 'Simple free static web hosting with a hand-made-site spirit.'),
    ('nekoweb', 'nekoweb', 'https://nekoweb.org/', 'dev', 'free-tier', 'free-tier', True, 'Free static hosting for personal sites and experiments.'),
    ('codeberg-pages', 'Codeberg Pages', 'https://codeberg.page/', 'dev', 'verify-on-site', 'check', None, 'Static pages served from Codeberg repositories.'),
    ('netlify', 'Netlify', 'https://www.netlify.com/', 'dev', 'freemium', 'freemium', True, 'Static and frontend hosting with previews; paid tiers beyond free.'),
    ('render', 'Render', 'https://render.com/', 'dev', 'freemium', 'freemium', True, 'Host web services, workers and databases; free instances to try.'),
    ('fastapi', 'FastAPI', 'https://fastapi.tiangolo.com/', 'dev', 'open-source', 'free', False, 'Python web framework for APIs, with automatic interactive docs.'),
    ('httpie', 'HTTPie', 'https://httpie.io/', 'dev', 'open-source', 'free', False, 'Friendly command-line and desktop client for HTTP APIs.'),
    ('bruno', 'Bruno', 'https://www.usebruno.com/', 'dev', 'open-source', 'free', False, 'Offline-first API client that stores collections as plain files.'),
    ('jsonplaceholder', 'JSONPlaceholder', 'https://jsonplaceholder.typicode.com/', 'dev', 'verify-on-site', 'check', False, 'Fake REST API for prototyping and tests without a backend.'),
    ('apis-guru', 'APIs.guru', 'https://apis.guru/', 'dev', 'verify-on-site', 'check', False, 'Directory of public APIs described in OpenAPI format.'),
    ('public-apis', 'Public APIs', 'https://publicapis.dev/', 'dev', 'verify-on-site', 'check', False, 'Searchable catalogue of free public APIs by category.'),
    ('meilisearch', 'Meilisearch', 'https://www.meilisearch.com/', 'dev', 'open-source', 'free', False, 'Fast self-hostable search engine with typo tolerance.'),
    ('nginx-proxy-manager', 'Nginx Proxy Manager', 'https://nginxproxymanager.com', 'dev', 'open-source', 'free', False, "Web UI for reverse proxies and Let's Encrypt certificates."),
    ('uptime-kuma', 'Uptime Kuma', 'https://uptime.kuma.pet/', 'dev', 'open-source', 'free', False, 'Self-hosted uptime monitor with status pages and alerts.'),
    ('gatus', 'Gatus', 'https://gatus.io/', 'dev', 'open-source', 'free', False, 'Health dashboard that checks endpoints and reports status.'),
    ('cachet', 'Cachet', 'https://cachethq.io/', 'dev', 'open-source', 'free', False, 'Self-hosted status page for communicating incidents.'),
    ('better-stack-uptime', 'Better Stack Uptime', 'https://betterstack.com/uptime', 'dev', 'freemium', 'freemium', True, 'Hosted uptime checks and status pages; paid plans beyond free.'),
    ('check-host', 'Check-Host', 'https://check-host.net/', 'dev', 'verify-on-site', 'check', False, "Check a site's reachability and DNS from many locations."),
    ('cosmos-cloud', 'Cosmos Cloud', 'https://cosmos-cloud.io/', 'dev', 'open-source', 'free', False, 'Self-hosted home-server platform with app store and proxy.'),
    ('cockpit', 'Cockpit', 'https://cockpit-project.org/', 'dev', 'open-source', 'free', False, 'Web console for administering a Linux server.'),
    ('proxmox', 'Proxmox', 'https://www.proxmox.com/', 'dev', 'open-source', 'free', False, 'Virtualisation platform for VMs and containers on your hardware.'),
    ('cryptpad', 'CryptPad', 'https://cryptpad.fr/', 'tools', 'open-source', 'free', False, 'End-to-end encrypted collaborative documents and spreadsheets.'),
    ('etherpad', 'Etherpad', 'https://etherpad.org/', 'tools', 'open-source', 'free', False, 'Real-time collaborative text editor you can self-host.'),
    ('overleaf', 'Overleaf', 'https://www.overleaf.com/', 'tools', 'freemium', 'freemium', True, 'Collaborative LaTeX editor in the browser.'),
    ('mattermost', 'Mattermost', 'https://mattermost.com/', 'tools', 'open-source', 'free', False, 'Self-hostable team chat with channels and integrations.'),
    ('typst', 'Typst', 'https://typst.app/home', 'tools', 'open-source', 'free', False, 'Modern typesetting system for documents, faster than LaTeX loops.'),
    ('silverbullet', 'SilverBullet', 'https://silverbullet.md/', 'tools', 'open-source', 'free', False, 'Self-hosted Markdown notebook with live queries.'),
    ('siyuan', 'SiYuan', 'https://b3log.org/siyuan/en', 'tools', 'open-source', 'free', False, 'Local-first note-taking with block references and graphs.'),
    ('dashy', 'Dashy', 'https://dashy.to/', 'tools', 'open-source', 'free', False, 'Self-hosted start page and dashboard for your services.'),
    ('homepage', 'Homepage', 'https://gethomepage.dev/', 'tools', 'open-source', 'free', False, 'Dashboard that surfaces status from your self-hosted services.'),
    ('homarr', 'Homarr', 'https://homarr.dev/', 'tools', 'open-source', 'free', False, 'Customisable home dashboard for a personal server.'),
    ('homer', 'Homer', 'https://github.com/homer-dashboard/homer', 'tools', 'open-source', 'free', False, 'Simple static dashboard page for links to your services.'),
    ('organizr', 'Organizr', 'https://github.com/causefx/Organizr', 'tools', 'open-source', 'free', False, 'One front door that organises self-hosted web apps.'),
    ('flame', 'Flame', 'https://github.com/pawelmalak/flame', 'tools', 'open-source', 'free', False, 'Minimal start page and bookmarks manager for a home server.'),
    ('mafl', 'mafl', 'https://mafl.hywax.space/', 'tools', 'open-source', 'free', False, 'Small dashboard for grouping links to local services.'),
    ('karakeep', 'Karakeep', 'https://karakeep.app/', 'tools', 'open-source', 'free', False, 'Self-hosted bookmark manager that archives pages you save.'),
    ('linkwarden', 'Linkwarden', 'https://linkwarden.app/', 'tools', 'open-source', 'free', False, 'Bookmark manager that preserves copies of saved pages.'),
    ('shaarli', 'Shaarli', 'https://github.com/shaarli/Shaarli', 'tools', 'open-source', 'free', False, 'Personal, database-free bookmark and link-sharing service.'),
    ('copyparty', 'copyparty', 'https://copyparty.eu/', 'tools', 'open-source', 'free', False, 'Portable file server with uploads, search and media playback.'),
    ('filebrowser-quantum', 'FileBrowser Quantum', 'https://filebrowserquantum.com/', 'tools', 'open-source', 'free', False, 'Web file manager for browsing and sharing server files.'),
    ('cloudreve', 'Cloudreve', 'https://cloudreve.org/', 'tools', 'open-source', 'free', False, 'Self-hosted cloud drive with sharing and multiple storage backends.'),
    ('stalwart', 'Stalwart', 'https://stalw.art/', 'tools', 'open-source', 'free', False, 'All-in-one mail server with modern protocols, self-hosted.'),
    ('mail-in-a-box', 'Mail-in-a-Box', 'https://mailinabox.email/', 'tools', 'open-source', 'free', False, 'Turn a fresh server into a complete mail host.'),
    ('searxng', 'SearXNG', 'https://docs.searxng.org/', 'tools', 'open-source', 'free', False, 'Self-hosted metasearch engine that does not profile you.'),
    ('anythingllm', 'AnythingLLM', 'https://anythingllm.com/', 'tools', 'open-source', 'free', False, 'Local AI workspace that chats with your own documents.'),
    ('cherry-studio', 'Cherry Studio', 'https://cherryai.com/', 'tools', 'open-source', 'free', False, 'Desktop AI client for many model providers, local or cloud.'),
    ('jan', 'Jan', 'https://github.com/menloresearch/jan', 'tools', 'open-source', 'free', False, 'Run open models locally in a desktop chat app.'),
    ('open-webui', 'Open WebUI', 'https://github.com/open-webui/open-webui', 'tools', 'open-source', 'free', False, 'Self-hosted web interface for local and remote models.'),
    ('librechat', 'LibreChat', 'https://librechat.ai/', 'tools', 'open-source', 'free', False, 'Self-hosted chat UI that fronts many AI providers.'),
    ('sillytavern', 'SillyTavern', 'https://docs.sillytavern.app/', 'tools', 'open-source', 'free', False, 'Local front end for chatting with language models.'),
    ('textgen', 'TextGen', 'https://github.com/oobabooga/textgen', 'tools', 'open-source', 'free', False, 'Local web UI for running text-generation models.'),
    ('stability-matrix', 'Stability Matrix', 'https://lykos.ai/', 'tools', 'open-source', 'free', False, 'Package manager for local image-generation tools and models.'),
    ('lemonade', 'Lemonade', 'https://lemonade-server.ai/', 'tools', 'open-source', 'free', False, 'Local AI server for chat, images and speech on your machine.'),
    ('convertx', 'ConvertX', 'https://github.com/C4illin/ConvertX', 'tools', 'open-source', 'free', False, 'Self-hosted file converter covering hundreds of formats.'),
    ('wireguard', 'WireGuard', 'https://www.wireguard.com/', 'privacy', 'open-source', 'free', False, 'Fast, lean VPN protocol built into modern kernels.'),
    ('tailscale', 'Tailscale', 'https://tailscale.com/', 'privacy', 'freemium', 'freemium', True, 'Mesh VPN connecting your devices; free for personal use.'),
    ('netbird', 'NetBird', 'https://netbird.io/', 'privacy', 'open-source', 'freemium', True, 'WireGuard-based overlay network, self-hostable or hosted.'),
    ('zerotier', 'ZeroTier', 'https://www.zerotier.com/', 'privacy', 'freemium', 'freemium', True, 'Virtual networks joining devices as if on one LAN.'),
    ('headscale', 'Headscale', 'https://github.com/juanfont/headscale', 'privacy', 'open-source', 'free', False, 'Self-hosted coordination server compatible with Tailscale clients.'),
    ('amnezia', 'Amnezia', 'https://amnezia.org/', 'privacy', 'open-source', 'free', False, 'Build your own VPN on a server you rent or own.'),
    ('openvpn', 'OpenVPN', 'https://openvpn.net/', 'privacy', 'open-source', 'free', False, 'Long-standing open VPN protocol and server software.'),
    ('algo-vpn', 'Algo VPN', 'https://github.com/trailofbits/algo', 'privacy', 'open-source', 'free', False, 'Scripts that set up a personal WireGuard/IPsec VPN.'),
    ('sshuttle', 'sshuttle', 'https://sshuttle.readthedocs.io/en', 'privacy', 'open-source', 'free', False, 'VPN-like tunnel over SSH without server-side setup.'),
    ('nebula', 'Nebula', 'https://github.com/slackhq/nebula', 'privacy', 'open-source', 'free', False, 'Overlay networking with certificate-based identity.'),
    ('adguard-home', 'AdGuard Home', 'https://github.com/AdguardTeam/AdGuardHome', 'privacy', 'open-source', 'free', False, 'Network-wide ad and tracker blocking via your own DNS server.'),
    ('pihole-android', 'Pi-hole for Android', 'https://github.com/DesktopECHO/Pi-hole-for-Android', 'privacy', 'open-source', 'free', False, 'Run Pi-hole DNS blocking from an Android device.'),
    ('simplex', 'SimpleX Chat', 'https://github.com/simplex-chat', 'privacy', 'open-source', 'free', False, 'Messenger designed to have no user identifiers at all.'),
    ('delta-chat', 'Delta Chat', 'https://delta.chat/', 'privacy', 'open-source', 'free', False, 'Chat app that works over email infrastructure.'),
    ('ooni', 'OONI', 'https://ooni.org/', 'privacy', 'open-source', 'free', False, 'Measure internet censorship and interference worldwide.'),
    ('crowdsec', 'CrowdSec', 'https://crowdsec.net/', 'privacy', 'open-source', 'free', False, 'Collaborative intrusion prevention that shares attack signals.'),
    ('nmap', 'Nmap', 'https://nmap.org/', 'privacy', 'open-source', 'free', False, 'Network discovery and security auditing scanner.'),
    ('osquery', 'osquery', 'https://osquery.io', 'privacy', 'open-source', 'free', False, 'Query operating-system state with SQL for security checks.'),
    ('wazuh', 'Wazuh', 'https://wazuh.com/', 'privacy', 'open-source', 'free', False, 'Security monitoring platform for endpoints and logs.'),
    ('zeek', 'Zeek', 'https://zeek.org/', 'privacy', 'open-source', 'free', False, 'Network security monitor producing rich connection logs.'),
    ('nuclei', 'Nuclei', 'https://docs.projectdiscovery.io/opensource/nuclei/overview', 'privacy', 'open-source', 'free', False, 'Template-based scanner for known security issues.'),
    ('canarytokens', 'Canarytokens', 'https://canarytokens.org/generate', 'privacy', 'open-source', 'free', False, 'Tripwire tokens that alert you when touched.'),
    ('checkfiletype', 'CheckFileType', 'https://www.checkfiletype.com/', 'privacy', 'verify-on-site', 'check', False, "Identify a file's real type from its contents."),
    ('pywhat', 'pyWhat', 'https://github.com/bee-san/pyWhat', 'privacy', 'open-source', 'free', False, 'Identify hashes, encodings and other mystery strings.'),
    ('how-to-secure-linux', 'How to Secure a Linux Server', 'https://github.com/imthenachoman/How-To-Secure-A-Linux-Server', 'learning', 'open-source', 'free', False, 'Step-by-step hardening guide for a fresh Linux server.'),
    ('server-survival', 'Server Survival', 'https://pshenok.github.io/server-survival/', 'learning', 'verify-on-site', 'check', False, 'Practical guide to keeping a small server alive and safe.'),
    ('server-world', 'Server World', 'https://www.server-world.info/en/', 'learning', 'verify-on-site', 'check', False, 'Configuration recipes for common server software.'),
    ('awesome-selfhosted', 'Awesome Selfhosted', 'https://awesome-selfhosted.net/', 'learning', 'open-source', 'free', False, 'Curated directory of software you can host yourself.'),
    ('selfh-st', 'selfh.st', 'https://selfh.st/apps/', 'learning', 'verify-on-site', 'check', False, 'Directory and news for self-hosted applications.'),
    ('blueteam-tools', 'BlueTeam Tools', 'https://github.com/A-poc/BlueTeam-Tools', 'learning', 'open-source', 'free', False, 'Collection of defensive security tools and resources.'),
    ('how-to-mechatronics', 'How To Mechatronics', 'https://howtomechatronics.com/', 'learning', 'verify-on-site', 'check', False, 'Electronics, Arduino and robotics projects explained plainly.'),
    ('online-go-server', 'Online Go Server', 'https://online-go.com/', 'learning', 'freemium', 'freemium', True, 'Play and study Go in the browser against people worldwide.'),
    ('jupyter-server', 'Jupyter Server', 'https://jupyter-server.readthedocs.io', 'learning', 'open-source', 'free', False, 'Docs for the server behind Jupyter notebooks.'),
    ('awesome-homelab', 'Awesome Homelab', 'https://github.com/miantiao-me/awesome-homelab/', 'learning', 'open-source', 'free', False, 'Curated homelab software, guides and ideas.'),
]

ENTRIES = [
    {"id": i, "name": n, "url": u, "category": c, "licence": lic,
     "cost": cost, "account_needed": acct, "download_allowed": False,
     "blurb": b, "checked": CHECKED}
    for (i, n, u, c, lic, cost, acct, b) in _RAW
]


def _host(url):
    return (urlparse(url or "").hostname or "").lower()


def is_banned(url):
    host = _host(url)
    return any(host == d or host.endswith("." + d)
               for d in BANNED_DOMAINS)


def validate_catalogue(entries=None):
    """List of problems; empty means the catalogue passes every gate."""
    entries = ENTRIES if entries is None else entries
    problems = []
    seen_ids, seen_urls = set(), set()
    for e in entries:
        eid = e.get("id") or "<missing id>"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", e.get("id") or ""):
            problems.append(f"{eid}: id is not a slug")
        if eid in seen_ids:
            problems.append(f"{eid}: duplicate id")
        seen_ids.add(eid)
        url = e.get("url") or ""
        if url in seen_urls:
            problems.append(f"{eid}: duplicate url")
        seen_urls.add(url)
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            problems.append(f"{eid}: url must be https with a host")
        if is_banned(url):
            problems.append(f"{eid}: banned host {_host(url)}")
        if _host(url) in ("discord.com", "discord.gg", "reddit.com",
                          "www.reddit.com", "old.reddit.com"):
            problems.append(f"{eid}: community host, not an official site")
        if e.get("category") not in CATEGORIES:
            problems.append(f"{eid}: unknown category")
        licence, cost = e.get("licence"), e.get("cost")
        if licence not in LICENCES:
            problems.append(f"{eid}: unknown licence")
        if cost not in COSTS:
            problems.append(f"{eid}: unknown cost")
        # Honest pairing: unverified licence means unverified cost.
        if (licence == "verify-on-site") != (cost == "check"):
            problems.append(f"{eid}: verify-on-site must pair with check")
        if licence in ("free-tier", "freemium") and cost != licence:
            problems.append(f"{eid}: {licence} licence must pair with "
                            f"{licence} cost")
        if licence == "open-source" and cost not in ("free", "freemium"):
            problems.append(f"{eid}: open-source cost must be free/freemium")
        # No fake download: this shelf never downloads external tools.
        if e.get("download_allowed"):
            problems.append(f"{eid}: download_allowed must stay False; "
                            "open the official site instead")
        if e.get("account_needed") not in (True, False, None):
            problems.append(f"{eid}: account_needed must be True/False/None")
        if not (e.get("name") or "").strip():
            problems.append(f"{eid}: empty name")
        blurb = e.get("blurb") or ""
        if not 20 <= len(blurb) <= 160:
            problems.append(f"{eid}: blurb must be 20-160 chars")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e.get("checked") or ""):
            problems.append(f"{eid}: checked must be an ISO date")
    return problems


def catalog(query="", category=""):
    """Shelf payload for the panel; search/filter run here, for real."""
    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()
    if cat and cat not in CATEGORIES:
        raise ValueError("unknown category")
    out = []
    for e in ENTRIES:
        if cat and e["category"] != cat:
            continue
        if q and q not in (e["name"] + " " + e["blurb"] + " "
                           + e["category"]).lower():
            continue
        out.append(dict(e))
    counts = {c: sum(1 for e in ENTRIES if e["category"] == c)
              for c in CATEGORIES}
    return {"entries": out, "total": len(ENTRIES), "counts": counts,
            "categories": list(CATEGORIES), "checked": CHECKED,
            "rule": "Official sites only. This shelf downloads nothing "
                    "itself — open the official site for any download, "
                    "account or terms. Verify-on-site means the licence "
                    "and cost were not evident and must be checked there."}
