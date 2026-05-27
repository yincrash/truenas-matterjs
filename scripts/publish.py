#!/usr/bin/env python3
"""Publish this app into a self-contained TrueNAS custom catalog rooted at
the repo itself.

Produces:
  trains/community/matterjs-server/
      item.yaml
      1.0.0/
          app.yaml, ix_values.yaml, questions.yaml, README.md, templates/
  catalog.json                       (minimal, just our app)
  trains/community/matterjs-server/app_versions.json

To use the published catalog in TrueNAS:
  1. Commit and push this repo to GitHub (default branch is fine).
  2. TrueNAS UI -> Apps -> Discover Apps -> Catalogs -> Add Catalog.
     Repository: https://github.com/<you>/truenas-matterjs
     Branch:     <your branch>
  3. After refresh, the matterjs-server app appears in your Discover tab.

Run this script after editing the app definition:
  python3 scripts/publish.py
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SIBLING = REPO_ROOT.parent / "truenas-apps"
APP_NAME = "matterjs-server"
TRAIN = "community"


def die(msg: str) -> None:
    sys.exit(f"publish: {msg}")


def ensure_sibling() -> None:
    if not SIBLING.is_dir():
        die(f"sibling truenas/apps clone missing at {SIBLING}.\n"
            f"Clone it with: git clone https://github.com/truenas/apps.git {SIBLING}")
    if not (SIBLING / "library").is_dir():
        die(f"{SIBLING} doesn't look like a truenas/apps clone (no library/)")


def ensure_symlink() -> None:
    target = SIBLING / "ix-dev" / TRAIN / APP_NAME
    source = REPO_ROOT / "ix-dev" / TRAIN / APP_NAME
    if target.is_symlink() and target.resolve() == source.resolve():
        return
    if target.exists():
        die(f"{target} already exists and is not our symlink — refusing to overwrite")
    target.symlink_to(source)


def clean_pycache() -> None:
    for root in (SIBLING / "library", REPO_ROOT / "ix-dev"):
        if root.exists():
            for p in root.rglob("__pycache__"):
                shutil.rmtree(p)


def run(cmd: list[str], cwd: Path) -> None:
    print(f"\n$ {' '.join(cmd)}  (cwd={cwd})")
    subprocess.run(cmd, cwd=cwd, check=True)


def generate_item_yaml() -> None:
    app_yaml_path = REPO_ROOT / "ix-dev" / TRAIN / APP_NAME / "app.yaml"
    item_yaml_path = app_yaml_path.with_name("item.yaml")
    app = yaml.safe_load(app_yaml_path.read_text())
    item = {
        "icon_url": app.get("icon", ""),
        "categories": app.get("categories", []),
        "screenshots": app.get("screenshots", []),
        "tags": app.get("keywords", []),
    }
    item_yaml_path.write_text(yaml.safe_dump(item, default_flow_style=False))


def publish_to_repo() -> Path:
    """Run upstream publish into the sibling, then copy the result into this
    repo's trains/ dir."""
    # apps_catalog_update publish wants to write into <sibling>/trains/
    sibling_published = SIBLING / "trains" / TRAIN / APP_NAME
    if sibling_published.exists():
        shutil.rmtree(sibling_published)
    run(["apps_catalog_update", "publish", "--path", "."], cwd=SIBLING)

    # Mirror into our repo's trains/
    our_trains_app = REPO_ROOT / "trains" / TRAIN / APP_NAME
    if our_trains_app.exists():
        shutil.rmtree(our_trains_app)
    our_trains_app.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(sibling_published, our_trains_app, symlinks=False)
    return our_trains_app


def build_catalog_json(version_dir: Path) -> None:
    """Build a minimal catalog.json containing just our one app, by reading
    the published version directly."""
    app = yaml.safe_load((version_dir / "app.yaml").read_text())
    readme = (version_dir / "README.md").read_text() if (version_dir / "README.md").is_file() else ""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # location uses the same relative form as the upstream truenas/apps
    # catalog.json — TrueNAS reconstructs the absolute path from its catalog
    # clone directory.
    rel_app_dir = f"/trains/{TRAIN}/{APP_NAME}"
    entry = {
        "name": app["name"],
        "title": app.get("title", app["name"]),
        "description": app.get("description"),
        "app_readme": _markdown_to_html(readme),
        "categories": app.get("categories", []),
        "tags": app.get("keywords", []),
        "icon_url": app.get("icon"),
        "screenshots": app.get("screenshots", []),
        "healthy": True,
        "healthy_error": None,
        "home": app.get("home"),
        "location": rel_app_dir,
        "latest_version": app["version"],
        "latest_app_version": app["app_version"],
        "latest_human_version": f"{app['app_version']}_{app['version']}",
        "last_update": now,
        "maintainers": app.get("maintainers", []),
        "recommended": False,
        "sources": app.get("sources", []),
        "capabilities": app.get("capabilities", []),
        "run_as_context": app.get("run_as_context", []),
    }
    catalog = {TRAIN: {APP_NAME: entry}}
    (REPO_ROOT / "catalog.json").write_text(json.dumps(catalog, indent=4) + "\n")

    # And app_versions.json
    version_entry = {
        app["version"]: {
            "healthy": True,
            "supported": True,
            "healthy_error": None,
            "location": f"{rel_app_dir}/{app['version']}",
            "last_update": now,
            "required_features": [],
            "human_version": f"{app['app_version']}_{app['version']}",
            "version": app["version"],
            "app_metadata": app,
            "schema": {},
            "readme": _markdown_to_html(readme),
            "changelog": None,
        }
    }
    (REPO_ROOT / "trains" / TRAIN / APP_NAME / "app_versions.json").write_text(
        json.dumps(version_entry, indent=4) + "\n"
    )


def _markdown_to_html(md: str) -> str:
    try:
        import markdown
        return markdown.markdown(md)
    except ImportError:
        return md


def patch_catalog_reader_git() -> None:
    """Upstream `catalog_reader/git.py` mis-derives the git repo root from a
    relative folder path and returns None, which downstream fails schema
    validation. Patch site-packages once so the rest of the flow just works."""
    try:
        import catalog_reader.git as _git
    except ImportError:
        return
    git_py = Path(_git.__file__)
    src = git_py.read_text()
    if "Local-dev shim" in src:
        return
    patched = src.replace(
        "    return None",
        "    # Local-dev shim: upstream returns None outside the CI image,\n"
        "    # which trips the catalog.json schema. Fall back to now.\n"
        "    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')",
        1,
    )
    git_py.write_text(patched)
    print(f"  ✓ patched {git_py}")


def main() -> None:
    ensure_sibling()
    clean_pycache()
    ensure_symlink()
    patch_catalog_reader_git()
    run(
        ["apps_catalog_hash_generate", "--path", ".", "--train", TRAIN, "--app", APP_NAME],
        cwd=SIBLING,
    )
    generate_item_yaml()
    our_published = publish_to_repo()
    version_dir = our_published / "1.0.0"

    # Validate
    from apps_validation.validate_app_version import validate_catalog_item_version
    print(f"\n$ validate_catalog_item_version({version_dir})")
    try:
        validate_catalog_item_version(str(version_dir), f"{APP_NAME}.1.0.0")
        print("  ✓ version validation passed")
    except Exception as e:
        die(f"version validation failed: {e}")

    build_catalog_json(version_dir)
    print(f"  ✓ catalog.json + app_versions.json written")

    print(f"\nDone. Custom catalog is now in this repo:")
    print(f"  catalog.json")
    print(f"  trains/{TRAIN}/{APP_NAME}/...")
    print(f"\nNext: commit + push, then add the repo URL as a Custom Catalog in TrueNAS.")


if __name__ == "__main__":
    main()
