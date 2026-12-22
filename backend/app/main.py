"""Start the API: ``python -m app.main``."""

import uvicorn

from app.api.app import create_app
from app.core.logs import configure_logging
from app.core.settings import load_settings

if __name__ == "__main__":
    configure_logging()
    uvicorn.run(
        create_app(load_settings()),
        host="0.0.0.0",
        port=8000,
        log_config=None,  # our own formatter stays in place
        access_log=False,
        server_header=False,
    )
