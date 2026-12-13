"""Unit tests for tests/chairlift/features/steps/help_maintenance_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these check how the image's
configuration is read and compared, not what a booted image shows.
"""
import json
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.help_maintenance_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base

# The help_page block of the configuration common ships for Dakota.
CONFIG = """\
maintenance_page:
  reset_group:
    enabled: false

help_page:
  # ChairLift titles these "Visit project website", "Report a problem", and
  # "Browse documentation"; the third key is named chat for compatibility.
  help_resources_group:
    enabled: true
    website: https://projectbluefin.io/
    issues: 'https://issues.projectbluefin.io/'
    chat: https://docs.projectbluefin.io/  # Ask Bluefin
"""


class Node:
    def __init__(self, role, name="", children=()):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = True
        self.actions = {}
        self.parent = None
        for child in self.children:
            child.parent = self

    def findChildren(self, predicate):
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found


def _install(monkeypatch, rows):
    window = Node("frame", "Control Center", [
        Node("list", "Navigation", [Node("list item", "Help", [Node("label", "Help")])]),
        Node("grouping", "Help", [Node("grouping", "Help & Resources", [
            Node("list item", title, [Node("label", title), Node("label", url)]) for title, url in rows
        ])]),
    ])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))


# image-info.json as Dakota (projectbluefin/dakota include/os-release.yml) and
# Utah (projectbluefin/utah scripts/configure-branding.sh) write it.
DAKOTA_INFO = json.dumps({
    "image-name": "dakota", "image-ref": "ostree-image-signed:docker://ghcr.io/projectbluefin/dakota",
    "image-flavor": "main", "image-vendor": "projectbluefin", "image-tag": "latest",
})
UTAH_INFO = json.dumps({
    "image-name": "utah", "image-flavor": "main", "image-vendor": "projectbluefin",
    "image-ref": "ostree-image-signed:docker://ghcr.io/projectbluefin/utah", "image-tag": "testing",
})


def _ssh(monkeypatch, answer, image_info=(DAKOTA_INFO, 0)):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        return image_info if cmd == m.READ_IMAGE_INFO else answer

    monkeypatch.setattr(base, "run_ssh", fake)
    return calls


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(nav, "CONTENT_TIMEOUT", 0)


DAKOTA_REPORT = "https://github.com/projectbluefin/dakota/issues/new/choose"
SHIPPED = [("Browse Documentation", "https://projectbluefin.io/"),
           ("Report a Problem", DAKOTA_REPORT),
           ("Ask for Help", "https://docs.projectbluefin.io/")]


def test_configured_links_reads_the_three_keys_without_quotes_or_comments():
    assert m.configured_links(CONFIG) == {
        "website": "https://projectbluefin.io/",
        "issues": "https://issues.projectbluefin.io/",
        "chat": "https://docs.projectbluefin.io/",
    }
    assert m.configured_links("website: top-level-is-not-a-link\n") == {}


def test_help_links_match_the_configuration(monkeypatch, capsys):
    _install(monkeypatch, SHIPPED)
    calls = _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0))
    m.help_links_match_the_configuration(SimpleNamespace())
    assert calls[0].startswith("for f in /etc/chairlift/config.yml /usr/share/chairlift/config.yml;")
    assert calls[1] == m.READ_IMAGE_INFO
    out = capsys.readouterr().out
    assert f"expecting 'Report a Problem' at {DAKOTA_REPORT}" in out
    assert "image-name 'dakota'; report repository projectbluefin/dakota" in out
    assert "the ones /usr/share/chairlift/config.yml names" in out


def test_a_link_that_is_not_configured_is_not_expected(monkeypatch):
    _install(monkeypatch, SHIPPED[:2])
    _ssh(monkeypatch, ("file=/etc/chairlift/config.yml\n" + CONFIG.replace("    chat: https://docs.projectbluefin.io/  # Ask Bluefin\n", ""), 0))
    m.help_links_match_the_configuration(SimpleNamespace())


@pytest.mark.parametrize("rows,message", [
    (SHIPPED[:2], "rows .*'Ask for Help'"),
    ([SHIPPED[0], ("Report a Problem", "https://example.org/"), SHIPPED[2]], "row 'Report a Problem' saying"),
    # The configured aggregate link is no longer what ChairLift shows on Dakota.
    ([SHIPPED[0], ("Report a Problem", "https://issues.projectbluefin.io/"), SHIPPED[2]],
     "row 'Report a Problem' saying 'https://github.com/projectbluefin/dakota/issues/new/choose'"),
])
def test_help_links_disagreeing_with_the_configuration_fail(monkeypatch, rows, message):
    _install(monkeypatch, rows)
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0))
    with pytest.raises(AssertionError, match=message):
        m.help_links_match_the_configuration(SimpleNamespace())


@pytest.mark.parametrize("answer,message", [
    (("file=none", 0), "none of"),
    (("", 255), "could not read"),
    (("file=/usr/share/chairlift/config.yml\nhelp_page: {}", 0), "names no help link"),
])
def test_help_links_fail_closed_on_the_configuration(monkeypatch, answer, message):
    _install(monkeypatch, SHIPPED)
    _ssh(monkeypatch, answer)
    with pytest.raises(AssertionError, match=message):
        m.help_links_match_the_configuration(SimpleNamespace())


def _info(name=None, ref=None, tag=None):
    return json.dumps({k: v for k, v in (("image-name", name), ("image-ref", ref), ("image-tag", tag)) if v is not None})


@pytest.mark.parametrize("descriptor,repo", [
    (DAKOTA_INFO, "projectbluefin/dakota"),
    *[(_info(n, f"ostree-image-signed:docker://ghcr.io/projectbluefin/{n}", "latest"), "projectbluefin/dakota")
      for n in ("dakota-nvidia", "dakota-gaming", "dakota-nvidia-gaming")],
    (UTAH_INFO, "projectbluefin/utah"),
    # Every Utah flavor writes image-name "utah"; image-ref names the flavor image.
    *[(_info("utah", f"ostree-image-signed:docker://ghcr.io/projectbluefin/{n}", "testing"), "projectbluefin/utah")
      for n in ("utah-nvidia", "utah-gaming", "utah-nvidia-gaming")],
    (_info(ref="ostree-image-signed:docker://ghcr.io/projectbluefin/utah-nvidia:testing"), "projectbluefin/utah"),
    (_info("bluefin", "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin", "stable"), "ublue-os/bluefin"),
    (_info("bluefin-dx-nvidia-open", "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin-dx-nvidia-open", "latest"),
     "ublue-os/bluefin"),
    # Bluefin LTS shares Bluefin's image names and tells itself apart by its tag.
    (_info("bluefin", "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin", "lts"), "ublue-os/bluefin-lts"),
    (_info("bluefin-dx", "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin-dx", "lts-hwe"), "ublue-os/bluefin-lts"),
    (_info("bluefin-gdx", "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin-gdx", "lts"), "ublue-os/bluefin-lts"),
    (_info(ref="ostree-image-signed:docker://ghcr.io/projectbluefin/bluefin-lts:stable"), "ublue-os/bluefin-lts"),
    (_info("bazzite-deck-gnome", "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite-deck-gnome"), "ublue-os/bazzite"),
    (_info("bazzite", "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite", "stable"), "ublue-os/bazzite"),
    # Exact names only: no substring or prefix match on "bluefin", "dakota" or "bazzite".
    (_info("my-dakota-fork", "ostree-image-signed:docker://ghcr.io/someone/my-dakota-fork"), ""),
    (_info("bluefin-custom", "ostree-image-signed:docker://ghcr.io/someone/bluefin-custom"), ""),
    (_info("bazzite-custom", "ostree-image-signed:docker://ghcr.io/someone/bazzite-custom"), ""),
    (_info(ref="ghcr.io/someone/dakota"), ""),
    (_info("fedora-bootc", "localhost:5000/test/fedora-bootc:latest"), ""),
    (json.dumps({"image-name": 7, "image-ref": "ghcr.io/projectbluefin/dakota"}), "projectbluefin/dakota"),
])
def test_intended_report_repo(descriptor, repo):
    assert m.intended_report_repo(descriptor)[0] == repo


@pytest.mark.parametrize("descriptor,message", [
    # Under ublue-os or projectbluefin but not in the table: the table needs the image.
    (_info("aurora", "ostree-image-signed:docker://ghcr.io/ublue-os/aurora"), "known organisation but an unlisted image"),
    (_info("bazzite-custom", "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite-custom"), "unlisted image"),
    (_info("utah-next", "ostree-image-signed:docker://ghcr.io/projectbluefin/utah-next"), "unlisted image"),
    (_info(ref="ostree-image-signed:docker://ghcr.io/projectbluefin/dakota-next:testing"), "unlisted image"),
    # Not a usable descriptor at all.
    (json.dumps({"image-flavor": "main"}), "names neither image-name nor image-ref"),
    (json.dumps({"image-name": "", "image-ref": None}), "names neither image-name nor image-ref"),
    (json.dumps(["dakota"]), "is not a JSON object"),
    ("{not json", "is not a JSON object"),
    ("", "is not a JSON object"),
])
def test_intended_report_repo_fails_closed(descriptor, message):
    with pytest.raises(AssertionError, match=message):
        m.intended_report_repo(descriptor)


@pytest.mark.parametrize("ref,path", [
    ("ostree-image-signed:docker://ghcr.io/projectbluefin/dakota", "ghcr.io/projectbluefin/dakota"),
    ("ostree-image-signed:ghcr.io/projectbluefin/utah:testing", "ghcr.io/projectbluefin/utah"),
    ("docker://GHCR.io/ublue-os/bluefin@sha256:abc", "ghcr.io/ublue-os/bluefin"),
    ("registry.example:5000/org/img:tag", "registry.example:5000/org/img"),
    ("localhost:5000/org/img:tag", "localhost:5000/org/img"),
    ("localhost:5000/img", "localhost:5000/img"),
    ("docker://localhost:5000/org/img@sha256:abc", "localhost:5000/org/img"),
    ("ostree-unverified-registry:localhost:5000/org/img:testing", "localhost:5000/org/img"),
    ("", ""),
])
def test_image_repository(ref, path):
    assert m.image_repository(ref) == path


@pytest.mark.parametrize("configured,repo,shown", [
    ("https://issues.projectbluefin.io/", "projectbluefin/dakota", DAKOTA_REPORT),
    ("HTTPS://Issues.ProjectBluefin.IO/some/path", "ublue-os/bluefin", "https://github.com/ublue-os/bluefin/issues/new/choose"),
    ("https://issues.projectbluefin.io/", "/ublue-os/bluefin-lts/", "https://github.com/ublue-os/bluefin-lts/issues/new/choose"),
    ("https://issues.projectbluefin.io/", "", "https://issues.projectbluefin.io/"),
    ("https://issues.projectbluefin.io/", "only-one-part", "https://issues.projectbluefin.io/"),
    ("https://issues.projectbluefin.io/", "a/b/c", "https://issues.projectbluefin.io/"),
    ("https://github.com/projectbluefin/dakota/issues", "projectbluefin/dakota", "https://github.com/projectbluefin/dakota/issues"),
    ("https://issues.projectbluefin.io.example.org/", "projectbluefin/dakota", "https://issues.projectbluefin.io.example.org/"),
    ("issues.projectbluefin.io/", "projectbluefin/dakota", "issues.projectbluefin.io/"),
    ("http://[::1", "projectbluefin/dakota", "http://[::1"),
])
def test_report_issue_url(configured, repo, shown):
    assert m.report_issue_url(configured, repo) == shown


def test_utah_expects_the_utah_new_issue_form(monkeypatch):
    utah = "https://github.com/projectbluefin/utah/issues/new/choose"
    _install(monkeypatch, [SHIPPED[0], ("Report a Problem", utah), SHIPPED[2]])
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0), image_info=(UTAH_INFO, 0))
    m.help_links_match_the_configuration(SimpleNamespace())


def test_utah_fails_on_what_chairlift_shows_today(monkeypatch):
    # Current ChairLift (865cfdd0 onwards) classifies Utah as Bluefin, because its
    # image-ref contains "projectbluefin", and sends Utah reports to
    # ublue-os/bluefin (seen on utah:testing, testsuite run 48958103157). That
    # is a ChairLift bug, to be filed there separately; this scenario must
    # fail on it rather than pass.
    shown = "https://github.com/ublue-os/bluefin/issues/new/choose"
    _install(monkeypatch, [SHIPPED[0], ("Report a Problem", shown), SHIPPED[2]])
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0), image_info=(UTAH_INFO, 0))
    with pytest.raises(AssertionError, match="saying 'https://github.com/projectbluefin/utah/issues/new/choose'"):
        m.help_links_match_the_configuration(SimpleNamespace())


@pytest.mark.parametrize("name", ["dakota", "dakota-nvidia", "dakota-gaming", "dakota-nvidia-gaming"])
def test_every_dakota_image_expects_the_dakota_new_issue_form(monkeypatch, name):
    info = _info(name, f"ostree-image-signed:docker://ghcr.io/projectbluefin/{name}", "latest")
    _install(monkeypatch, SHIPPED)
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0), image_info=(info, 0))
    m.help_links_match_the_configuration(SimpleNamespace())


def test_an_image_outside_our_organisations_expects_the_configured_link(monkeypatch):
    _install(monkeypatch, [SHIPPED[0], ("Report a Problem", "https://issues.projectbluefin.io/"), SHIPPED[2]])
    info = _info("fedora-bootc", "ostree-image-signed:docker://quay.io/fedora/fedora-bootc", "43")
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0), image_info=(info, 0))
    m.help_links_match_the_configuration(SimpleNamespace())


@pytest.mark.parametrize("image_info,message", [
    ((m.NO_IMAGE_INFO, 3), "is missing"),
    (("cat: /usr/share/ublue-os/image-info.json: Permission denied", 1), "could not read"),
    (("{not json", 0), "is not a JSON object"),
    ((json.dumps({"image-flavor": "main"}), 0), "names neither image-name nor image-ref"),
    ((_info("aurora", "ostree-image-signed:docker://ghcr.io/ublue-os/aurora"), 0), "unlisted image"),
])
def test_the_aggregate_link_fails_closed_on_the_image_descriptor(monkeypatch, image_info, message):
    _install(monkeypatch, [SHIPPED[0], ("Report a Problem", "https://issues.projectbluefin.io/"), SHIPPED[2]])
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0), image_info=image_info)
    with pytest.raises(AssertionError, match=message):
        m.help_links_match_the_configuration(SimpleNamespace())


def test_read_image_info_marks_a_missing_descriptor():
    assert m.READ_IMAGE_INFO.startswith("if [ -e /usr/share/ublue-os/image-info.json ];")
    assert m.READ_IMAGE_INFO.endswith(f'echo "{m.NO_IMAGE_INFO}"; exit 3; fi')


def test_another_issues_link_is_expected_as_configured_without_reading_the_image(monkeypatch):
    tracker = "https://example.org/issues"
    _install(monkeypatch, [SHIPPED[0], ("Report a Problem", tracker), SHIPPED[2]])
    calls = _ssh(monkeypatch, ("file=/etc/chairlift/config.yml\n" + CONFIG.replace("'https://issues.projectbluefin.io/'", tracker), 0))
    m.help_links_match_the_configuration(SimpleNamespace())
    assert m.READ_IMAGE_INFO not in calls


def test_an_unreadable_image_descriptor_fails(monkeypatch):
    _install(monkeypatch, SHIPPED)
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0), image_info=("", 255))
    with pytest.raises(AssertionError, match="could not read /usr/share/ublue-os/image-info.json"):
        m.help_links_match_the_configuration(SimpleNamespace())


def test_no_previous_version(monkeypatch):
    _ssh(monkeypatch, (json.dumps({"status": {"booted": {}, "rollback": None}}), 0))
    m.no_previous_version(SimpleNamespace())
    _ssh(monkeypatch, (json.dumps({"status": {"booted": {}, "rollback": {"image": {}}}}), 0))
    with pytest.raises(AssertionError, match="has a rollback deployment"):
        m.no_previous_version(SimpleNamespace())
