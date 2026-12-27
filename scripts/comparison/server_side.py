"""Runs beside gunicorn on the server instance: waits until it answers, publishes its address
and certificate, samples CPU, and stores the samples when the load generator has finished."""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

from common import CpuSampler, get, put


def main() -> None:
    address = os.environ["SERVER_ADDRESS"]
    certificate = Path(os.environ["CERT_FILE"]).read_text()
    context = ssl.create_default_context(cadata=certificate)
    for _ in range(120):
        try:
            urllib.request.urlopen(f"https://{address}:8443/notes", context=context, timeout=5)  # noqa: S310
        except urllib.error.HTTPError as error:
            if error.code == 401:  # the application answers and refuses a request without token
                break
        except OSError:
            pass
        time.sleep(2)
    sampler = CpuSampler()
    sampler.start()
    put("server-ready", json.dumps({"address": address, "certificate": certificate}).encode())
    while get("done") is None:
        time.sleep(15)
    put("server-cpu", json.dumps(sampler.samples).encode())


if __name__ == "__main__":
    main()
