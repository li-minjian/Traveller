"""Cloud Run service identity for Django's private service calls."""

import urllib.request
from urllib.parse import urlencode, urlsplit

from config.request_budget import remaining_timeout


def authorize(request: urllib.request.Request) -> None:
    target = urlsplit(request.full_url)
    if (target.scheme != "https" or target.netloc != target.hostname or
            not (target.hostname or "").endswith(".run.app")):
        raise ValueError("Cloud Run identity requires a Run HTTPS URL.")
    query = urlencode({"audience": f"https://{target.netloc}"})
    identity = urllib.request.Request(
        "http://metadata.google.internal/computeMetadata/v1/"
        f"instance/service-accounts/default/identity?{query}",
        headers={"Metadata-Flavor": "Google"},
    )
    with urllib.request.urlopen(identity, timeout=remaining_timeout(3)) as response:
        token = response.read().decode("ascii").strip()
    if not token:
        raise OSError("Cloud Run identity response was empty.")
    request.add_unredirected_header("Authorization", f"Bearer {token}")
