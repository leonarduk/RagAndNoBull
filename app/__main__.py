import sys

from app.cli import main

# Model text can hold characters a redirected Windows console cannot encode: show "?" instead of crashing.
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(errors="replace")
sys.exit(main())
