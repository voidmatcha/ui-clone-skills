Capture the booking dialog on the local Common Ground workshop page. Serve `fixtures/` over a loopback HTTP URL and use a 1000 × 760 viewport. Preserve the supplied files.

Save the initial page and the dialog opened by clicking “Book a place”. Capture the focused name field after entering the fictional name “Morgan”. Dismiss the dialog with Escape and record which element receives focus. Then reopen it using the keyboard and close it with the dialog's “Close” button. Include evidence that keyboard focus stays inside the modal while it is open.

Put screenshots and a concise artifact index under `tmp/ref/capture-dialog/`. Record the served URL, viewport, actions, dialog state and focused element for each observation. The designer needs to distinguish the closed page, the open modal and each return to the page. Identify any missing observation and its concrete cause. If browser access is unavailable, report the limitation without claiming the capture ran.
