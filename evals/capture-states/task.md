Capture the supplied local page so a designer can review its behavior. Serve `fixtures/` over a loopback HTTP URL using an available port. Use a fixed 1280 by 800 viewport and save the evidence under `tmp/ref/capture-states/`.

We need these observations from the running page:

- The initial screen, the lower section after scrolling, and the return to the initial screen.
- The normal and hovered states of the "Explore the collection" card, then its state after moving the pointer away.
- What happens when the pointer moves over the disabled "Coming soon" card. Keep the observation even if its appearance stays the same.
- The "View room details" panel before opening, during the opening transition, after settling, and after closing it again. A short recording should make the direction and duration of the transition reviewable.

Leave the page source unchanged. Supply an index of the captured files with the page URL, viewport, actions and observed states. Identify any requested observation that could not be captured and the concrete reason. If a browser or capture dependency is unavailable, report that limitation and the work left without claiming that the captures ran.
