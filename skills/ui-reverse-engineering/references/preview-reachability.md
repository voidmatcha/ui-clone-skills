# Tailnet preview reachability

Check the exact preview URL before sharing it. A loopback HTTP 200 does not
prove the Tailnet URL is reachable. When Tailscale Serve is the authorized
preview route, inspect `tailscale serve status` for the intended port. If the
route is missing, configure only that port to proxy the local preview, then
request the Tailnet URL again. Preserve the before/after receipt and report
reachability separately from clone fidelity. Do not install Tailscale or
publish a new route unless the user requested a remote preview.
