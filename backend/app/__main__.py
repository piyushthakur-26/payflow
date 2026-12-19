"""`python -m backend.app`: run the API with uvicorn on $PORT (Cloud Run sets it), default 8000."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "backend.app.main:app", host=os.environ.get("HOST", "0.0.0.0"),  # noqa: S104 - the container's only interface
        port=int(os.environ.get("PORT", "8000")),
        # Off: with every proxy trusted, uvicorn would take the client address from the left of X-Forwarded-For,
        # which the client controls. The rate limiter reads the header itself (TRUSTED_PROXY_HOPS).
        proxy_headers=False,
        timeout_graceful_shutdown=30,
    )  # fmt: skip
