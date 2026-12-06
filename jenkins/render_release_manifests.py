"""Replace local Kubernetes image references with this Jenkins release."""

import os
import sys
from pathlib import Path

SERVICES = (
    "agentops",
    "verdict",
    "scorer",
    "validators",
    "critic",
    "tools",
    "kb",
    "analyst",
    "orchestrator",
    "gateway",
    "ui",
)


def render(path: Path) -> None:
    host = os.environ["REGISTRY_HOST"].strip("/")
    namespace = os.environ["REGISTRY_NAMESPACE"].strip("/")
    tag = os.environ["RELEASE_TAG"]
    if not host or not namespace or not tag:
        raise ValueError("REGISTRY_HOST, REGISTRY_NAMESPACE and RELEASE_TAG are required")

    content = path.read_text(encoding="utf-8")
    for service in SERVICES:
        old = f"idea-validator/{service}:local"
        new = f"{host}/{namespace}/{service}:{tag}"
        if old not in content:
            raise ValueError(f"Expected image reference missing: {old}")
        content = content.replace(old, new)
    path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: render_release_manifests.py <kustomize-output.yaml>")
    render(Path(sys.argv[1]))
