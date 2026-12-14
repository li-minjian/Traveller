"""Cloud Run request identity for the Planner's private service calls."""

import urllib.request
from urllib.parse import urlencode, urlsplit

from django.core.exceptions import ImproperlyConfigured


def run_origin(base_url: str) -> str:
    origin = base_url.rstrip("/")
    target = urlsplit(origin)
    if (target.scheme != "https" or target.netloc != target.hostname or
            not (target.hostname or "").endswith(".run.app") or target.path or target.query or target.fragment):
        raise ImproperlyConfigured("Cloud Run service URL must be a Run HTTPS origin.")
    return origin


def authorize(request: urllib.request.Request, audience: str) -> None:
    identity = urllib.request.Request(
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity?"
        + urlencode({"audience": audience}),
        headers={"Metadata-Flavor": "Google"},
    )
    with urllib.request.urlopen(identity, timeout=2) as response:
        token = response.read().decode("ascii").strip()
    if not token:
        raise OSError("Cloud Run identity response was empty.")
    request.add_unredirected_header("Authorization", f"Bearer {token}")
