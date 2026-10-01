"""Allow ``python -m ui_clone`` to dispatch to the default fast workflow."""

from ui_clone.fast.__main__ import main

raise SystemExit(main())
