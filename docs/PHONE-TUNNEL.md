# Phone access with Cloudflare Tunnel

Leave the desktop client and its brain running on the laptop. You do not need to open a port on the router or bind Drishti to the LAN. Leave the brain on `127.0.0.1`, the default for `drishti serve`. The tunnel sends traffic to a separate, authenticated page, not to the brain's WebSocket, its local control socket, or an existing LAN phone server.

## Quick Tunnel: free, for a short test only

1. Install [cloudflared](https://developers.cloudflare.com/tunnel/downloads/) and put it on `PATH`. Check with `cloudflared --version`. Drishti does not download or bundle it.
2. In a new terminal on the laptop, run `drishti tunnel`. If you run Drishti as a Python module, use `python -m drishti tunnel`. If your brain does not use port 8765, pass `--brain-port YOUR_PORT`.
3. Open the **on this PC** address printed in the terminal. That pairing page shows the same HTTPS address printed for your phone, plus a temporary password. On the phone, open the HTTPS address and sign in as `drishti` with that password. Do not put the password in a link.
4. Type the six digits shown on the phone into the laptop's pairing page. Only that phone's browser gets a pairing cookie. It can now read the screen and use the usual phone controls. Stop the tunnel with `Ctrl+C` when done. This closes the temporary origin and discards all pairings.

[Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) need no Cloudflare account or domain. The URL changes on each run; there is no uptime guarantee. Drishti checks that HTTPS returns its own sign-in challenge before printing the address as usable. If public DNS or the route never comes up, the command fails and closes the tunnel rather than presenting a dead link. Even while a tunnel is up, an anonymous request gets no app page, data, health, logs, or WebSocket. The temporary password only opens the pairing page. Use a phone you control, keep the password private, and do not approve a code you did not request.

Cloudflare terminates HTTPS. It carries the requests and can see their contents, including what you send and what Drishti shows your phone. Use this only when you are comfortable with that. Leave it off if you want all screen and task traffic to stay on the laptop. The raw brain has no internet-facing mode in this setup. Never point a tunnel at it or at the LAN phone server.

## Named Tunnel + Cloudflare Access: for daily use

This route needs a Cloudflare account and an active domain on Cloudflare. It has not been set up for you. If you already have a domain, you do not need to buy another one. Before starting a named connector, [create a self-hosted Access application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) for the full phone hostname. Allow only your identity, no public paths or bypass rules, and enable **Protect with Access** on its tunnel route so the connector checks Access tokens.

Start Drishti's same authenticated origin on a fixed loopback port (pick your own actual hostname):

```sh
drishti tunnel --origin-only https://phone.example.com --origin-port 8790
```

In your [named tunnel](https://developers.cloudflare.com/tunnel/), send only that hostname to `http://127.0.0.1:8790`, preserving the public hostname. Never route to the pairing port or to `drishti serve`. Start the connector separately, check that an anonymous browser reaches Access rather than Drishti, then sign in and pair on the laptop as above. `--origin-only` prints the configured hostname, not a connectivity claim. Stop the Drishti origin when you no longer need remote access.

Ports can also go in your trusted Drishti `config.toml` (or a file you pass with `--config`). A `drishti.toml` from the current working directory cannot choose these ports:

```toml
tunnel_brain_port = 8765
tunnel_consent_port = 8788  # laptop pairing page only; 0 picks an unused port
tunnel_origin_port = 0     # pick an unused port for Quick Tunnel; set a fixed port for --origin-only
```
