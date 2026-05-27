#!/usr/bin/env python3
"""Render the matterjs-server Jinja template to a docker-compose.yaml.

This mimics what `apps_render_app render` does inside the official truenas/apps
CI container, so you can iterate locally without Docker. Output is printed to
stdout — pipe it into TrueNAS "Install via YAML" or save with `-o`.

Setup (one-time):
  pip install --user pyyaml jinja2 docker psutil bcrypt pydantic
  git clone https://github.com/truenas/apps.git ~/src/truenas-apps
  export TRUENAS_APPS_DIR=~/src/truenas-apps

Values files are looked up in either:
  examples/                                     (real TrueNAS install templates)
  ix-dev/community/matterjs-server/templates/test_values/   (CI/dev tests)

Usage:
  python3 scripts/render.py                          # basic-values.yaml (CI default)
  python3 scripts/render.py host-network-values.yaml # any CI test file
  python3 scripts/render.py install-values.yaml -o /tmp/matterjs.yaml
  python3 scripts/render.py macvlan-values.yaml --skip-network-check -o /tmp/matterjs.yaml
"""

import argparse
import json
import os
import sys
from pathlib import Path

# Avoid leaving __pycache__ in the library dir we import — it pollutes the
# lib_version_hash computed by apps_catalog_hash_generate.
sys.dont_write_bytecode = True

import yaml
from jinja2 import Environment, FileSystemLoader

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "ix-dev" / "community" / "matterjs-server"
EXAMPLES_DIR = REPO_ROOT / "examples"
TEST_VALUES_DIR = APP_DIR / "templates" / "test_values"


def find_values_file(name: str) -> Path:
    for d in (EXAMPLES_DIR, TEST_VALUES_DIR):
        p = d / name
        if p.is_file():
            return p
    raise FileNotFoundError(
        f"{name!r} not found in examples/ or templates/test_values/"
    )


def find_library() -> Path:
    apps_dir = os.environ.get("TRUENAS_APPS_DIR") or str(REPO_ROOT.parent / "truenas-apps")

    app_yaml = yaml.safe_load((APP_DIR / "app.yaml").read_text())
    lib_version = app_yaml["lib_version"]

    lib_dir = Path(apps_dir).expanduser() / "library" / lib_version
    if not lib_dir.is_dir():
        sys.exit(
            f"Library {lib_version} not found at {lib_dir}\n"
            f"Set TRUENAS_APPS_DIR to your truenas/apps clone, or clone it as a sibling:\n"
            f"  git clone https://github.com/truenas/apps.git {REPO_ROOT.parent / 'truenas-apps'}"
        )
    return lib_dir


def deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("test_file", nargs="?", default="basic-values.yaml")
    p.add_argument("-o", "--output", help="Write to file instead of stdout")
    p.add_argument(
        "--skip-network-check",
        action="store_true",
        help="Pretend any external network referenced by the template exists. "
        "Needed when rendering off-TrueNAS without Docker (e.g. macvlan tests).",
    )
    args = p.parse_args()

    lib_dir = find_library()
    sys.path.insert(0, str(lib_dir))
    import render as ix_render

    if args.skip_network_check:
        import docker_client

        docker_client.DockerClient.network_exists = lambda self, name: True

    ix_values = yaml.safe_load((APP_DIR / "ix_values.yaml").read_text())
    test_values = yaml.safe_load(find_values_file(args.test_file).read_text())

    env = Environment(
        loader=FileSystemLoader(str(APP_DIR / "templates")),
        extensions=["jinja2.ext.do"],
    )

    class _Lib:
        pass

    ix_lib = _Lib()
    ix_lib.base = _Lib()
    ix_lib.base.render = ix_render
    env.globals["ix_lib"] = ix_lib

    tmpl = env.get_template("docker-compose.yaml")
    parsed = json.loads(tmpl.render(values=deep_merge(ix_values, test_values)))
    rendered = yaml.safe_dump(parsed, sort_keys=False, default_flow_style=False)

    if args.output:
        Path(args.output).write_text(rendered)
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(rendered)


if __name__ == "__main__":
    main()
