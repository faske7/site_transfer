"""No network or browser required for social registry checks."""
from dataclasses import FrozenInstanceError
from hashlib import sha256
from importlib.resources import files
import json
from pathlib import Path
from shutil import copytree
from zipfile import ZipFile, Path as ZipPath

import pytest

from site_transfer.social_models import IconSource
from site_transfer.social_registry import get_registry, load_registry


PLATFORMS = set("facebook instagram telegram whatsapp messenger youtube tiktok linkedin x twitter threads pinterest line viber snapchat reddit discord wechat vk ok email phone skype".split())


def test_bundled_platforms_and_integrity():
    registry = get_registry()
    assert {icon.platform for icon in registry.icons} == PLATFORMS
    assert len(registry.icons) == 41
    assert len({icon.id for icon in registry.icons}) == 41
    assert tuple(icon.id for icon in registry.icons) == tuple(sorted(icon.id for icon in registry.icons))
    assert sha256(registry.license_text).hexdigest() == registry.license_sha256
    assert registry.license == "CC-BY-4.0"
    assert registry.version == "6.7.2"
    for icon in registry.icons:
        assert sha256(icon.svg).hexdigest() == icon.sha256
        assert icon.license == registry.license
        assert icon.version == registry.version
        assert icon.width > 0 and icon.height > 0
        assert icon.evidence_source == IconSource.REGISTRY_APPROXIMATION
        assert icon.source.startswith("https://github.com/FortAwesome/Font-Awesome/blob/6.7.2/")
        assert icon.source_symbol and icon.modification
    for platform in PLATFORMS:
        assert registry.lookup(platform) is not None


def test_lookup_variants_cache_and_no_silent_substitution():
    registry = get_registry()
    assert registry is get_registry()
    assert registry.lookup("instagram", "square") != registry.lookup("instagram")
    assert registry.lookup("email", "outline").variant == "outline"
    assert registry.lookup("telegram", "square") is None
    assert registry.lookup("unknown") is None
    assert registry.lookup("../facebook") is None
    assert registry.lookup("x").sha256 != registry.lookup("twitter").sha256
    assert registry.variants("facebook") == ("glyph", "monochrome", "square")
    with pytest.raises(FrozenInstanceError):
        registry.lookup("facebook").variant = "square"


@pytest.fixture
def local_registry(tmp_path):
    root = Path(__file__).resolve().parents[1] / "src/site_transfer/resources/social_icons"
    return copytree(root, tmp_path / "social_icons")


def mutate(root, change):
    manifest = root / "registry.json"
    doc = json.loads(manifest.read_text())
    change(doc)
    manifest.write_text(json.dumps(doc))


def test_corrupt_resource_rejected(local_registry):
    path = local_registry / "facebook/monochrome.svg"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="checksum"):
        load_registry(local_registry)


def test_license_integrity_rejected(local_registry):
    (local_registry / "LICENSE.txt").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        load_registry(local_registry)


@pytest.mark.parametrize("path", ["../secret.svg", "/tmp/icon.svg", "facebook/../monochrome.svg", "other/monochrome.svg"])
def test_path_traversal_and_alias_rejected(local_registry, path):
    mutate(local_registry, lambda d: d["icons"][0].update(path=path))
    with pytest.raises(ValueError, match="path"):
        load_registry(local_registry)


def test_duplicate_rejected(local_registry):
    mutate(local_registry, lambda d: d["icons"].append(d["icons"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        load_registry(local_registry)


def test_unsupported_schema_rejected(local_registry):
    mutate(local_registry, lambda d: d.update(schema_version=2))
    with pytest.raises(ValueError, match="schema"):
        load_registry(local_registry)


@pytest.mark.parametrize("payload", [
    b'<script>alert(1)</script>',
    b'<path d="M0 0" onclick="alert(1)"/>',
    b'<image href="https://example.invalid/icon.png"/>',
    b'<foreignObject/>',
])
def test_active_content_rejected_even_with_matching_digest(local_registry, payload):
    doc = json.loads((local_registry / "registry.json").read_text())
    first = doc["icons"][0]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {first["width"]} {first["height"]}">'.encode()
           + payload + b'</svg>')
    (local_registry / first["path"]).write_bytes(svg)
    mutate(local_registry, lambda d: d["icons"][0].update(sha256=sha256(svg).hexdigest()))
    with pytest.raises(ValueError, match="SVG"):
        load_registry(local_registry)


def test_zip_traversable_offline_loading(local_registry, tmp_path):
    archive = tmp_path / "resources.zip"
    with ZipFile(archive, "w") as zip_file:
        for path in local_registry.rglob("*"):
            if path.is_file():
                zip_file.write(path, path.relative_to(local_registry).as_posix())
    with ZipFile(archive) as zip_file:
        loaded = load_registry(ZipPath(zip_file))
    assert loaded == get_registry()


def test_package_data_patterns():
    import tomllib
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as f:
        data = tomllib.load(f)
    patterns = data["tool"]["setuptools"]["package-data"]["site_transfer"]
    assert {"resources/social_icons/*.json", "resources/social_icons/*.txt", "resources/social_icons/*/*.svg"} <= set(patterns)
