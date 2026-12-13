"""Steps for chairlift_help_and_maintenance.feature: the Help links against
the image's own Control Center configuration, and Powerwash against bootc
(projectbluefin/testsuite#1326).

The Help page lists one row per link the configuration names
(help_page.help_resources_group: website, issues, chat), titled by ChairLift
(internal/views/pageview HelpResources). The first configuration file that
exists wins (CONFIG.md): /etc/chairlift/config.yml, then
/usr/share/chairlift/config.yml.

Since projectbluefin/chairlift 865cfdd0, Control Center opens an issues link
whose host is issues.projectbluefin.io at the running image's new-issue form
instead of the configured URL. This test does not copy ChairLift's
classification of the image. It encodes where each image's reports should go
(INTENDED_REPORT_REPOS), read from the image's own descriptor, so a wrong
destination in ChairLift fails the scenario instead of passing with it.
"""

import json
import re
from urllib.parse import urlsplit

from behave import step

try:
    from steps import navigation_steps as nav
except ImportError:
    from tests.chairlift.features.steps import navigation_steps as nav

base = nav.base

CONFIG_FILES = ("/etc/chairlift/config.yml", "/usr/share/chairlift/config.yml")
HELP_GROUP = "Help & Resources"
# Configuration key -> row title, in ChairLift's order.
HELP_LINKS = (("website", "Browse Documentation"), ("issues", "Report a Problem"), ("chat", "Ask for Help"))
LINK_LINE = re.compile(r"^\s+(website|issues|chat):\s*(\S+)\s*(?:#.*)?$")
# The image's identity descriptor, the one ChairLift also reads.
IMAGE_INFO = "/usr/share/ublue-os/image-info.json"
# A missing descriptor exits 3 with its own marker; an unreadable one fails cat.
NO_IMAGE_INFO = f"no {IMAGE_INFO}"
READ_IMAGE_INFO = f'if [ -e {IMAGE_INFO} ]; then cat {IMAGE_INFO}; else echo "{NO_IMAGE_INFO}"; exit 3; fi'
# The only configured link ChairLift rewrites (chairlift 865cfdd0).
AGGREGATE_ISSUES_HOST = "issues.projectbluefin.io"
# Where each image's reports should go, by image-name. The names are the ones
# each image writes to image-info.json:
# - Dakota: image-name and the image-ref repository are the published image
#   (projectbluefin/dakota include/os-release.yml, os-release-repo).
# - Utah: image-name is always "utah"; image-ref names the published flavor
#   image (projectbluefin/utah scripts/configure-branding.sh, scripts/flavors.py).
# - Bluefin: image-name is the published image under ghcr.io/ublue-os.
# - Bluefin LTS writes image-name bluefin, bluefin-dx or bluefin-gdx with an
#   image-tag of lts or lts-hwe (ublue-os/bluefin-lts build_scripts/90-image-info.sh);
#   see LTS_TAG_PREFIX.
INTENDED_REPORT_REPOS = {
    **dict.fromkeys(("dakota", "dakota-nvidia", "dakota-gaming", "dakota-nvidia-gaming"), "projectbluefin/dakota"),
    **dict.fromkeys(("utah", "utah-nvidia", "utah-gaming", "utah-nvidia-gaming"), "projectbluefin/utah"),
    **dict.fromkeys((
        "bluefin", "bluefin-dx", "bluefin-nvidia", "bluefin-dx-nvidia", "bluefin-nvidia-open", "bluefin-dx-nvidia-open",
    ), "ublue-os/bluefin"),
    **dict.fromkeys(("bluefin-lts", "bluefin-gdx"), "ublue-os/bluefin-lts"),
    # The images ublue-os/bazzite build.py IMAGES publishes (main c3831a5bee);
    # image-name is the image (build_files/image-info.sh).
    **dict.fromkeys((
        "bazzite", "bazzite-gnome", "bazzite-deck", "bazzite-deck-gnome", "bazzite-deck-nvidia",
        "bazzite-deck-nvidia-gnome", "bazzite-nvidia", "bazzite-gnome-nvidia", "bazzite-nvidia-open",
        "bazzite-gnome-nvidia-open", "bazzite-dx", "bazzite-dx-gnome", "bazzite-dx-nvidia", "bazzite-dx-nvidia-gnome",
    ), "ublue-os/bazzite"),
}
# The image-ref fallback, for a descriptor whose image-name is missing or
# unlisted: each image is published under its report repository's organisation.
# projectbluefin/bluefin-lts is the archived home of the older LTS image.
INTENDED_REPORT_REPOS_BY_REF = {
    f"ghcr.io/{repo.split('/')[0]}/{name}": repo for name, repo in INTENDED_REPORT_REPOS.items()
} | {"ghcr.io/projectbluefin/bluefin-lts": "ublue-os/bluefin-lts"}
# Bluefin LTS shares Bluefin's image names; its image-tag starts with this.
LTS_TAG_PREFIX = "lts"
# An image under these organisations that the table does not list fails the
# step: it is ours, so its destination has to be written down, not guessed.
KNOWN_ORGS = ("ghcr.io/ublue-os/", "ghcr.io/projectbluefin/")
_TRANSPORT = re.compile(r"^[a-z][a-z-]*:(?!\d+(?:/|$))")
READ_CONFIG = (
    "for f in " + " ".join(CONFIG_FILES) + '; do if [ -e "$f" ]; then echo "file=$f"; cat "$f"; exit 0; fi; done; '
    "echo file=none"
)


def configured_links(text: str) -> dict[str, str]:
    """``website``/``issues``/``chat`` -> URL from the configuration text (first of each key)."""
    links: dict[str, str] = {}
    for line in text.splitlines():
        match = LINK_LINE.match(line)
        if match and match.group(1) not in links:
            links[match.group(1)] = match.group(2).strip("'\"")
    return links


def image_repository(ref: str) -> str:
    """The registry path of an image-ref, without transport, tag or digest.

    A registry port stays: "localhost:5000/org/img:tag" is "localhost:5000/org/img".
    """
    ref = ref.strip()
    if "://" in ref:
        ref = ref.split("://", 1)[1]
    else:
        ref = _TRANSPORT.sub("", ref, count=1)  # "ostree-image-signed:ghcr.io/..."
    ref = ref.split("@", 1)[0]
    if "/" in ref:
        path, _, last = ref.rpartition("/")
        ref = f"{path}/{last.split(':', 1)[0]}"
    return ref.lower()


def intended_report_repo(descriptor: str) -> tuple[str, str]:
    """The repository this image's reports should go to, and the identity it was chosen by.

    Matched on the exact image-name, then on the image-ref repository. Returns
    ("", reason) for an image outside our organisations. Fails (AssertionError)
    when the descriptor is not JSON, names neither image-name nor image-ref,
    or names an image under ghcr.io/ublue-os or ghcr.io/projectbluefin that
    the table does not list.
    """
    try:
        info = json.loads(descriptor)
    except ValueError:
        info = None
    assert isinstance(info, dict), f"{IMAGE_INFO} is not a JSON object: {descriptor[:500]!r}"
    name, ref, tag = (info.get(key) if isinstance(info.get(key), str) else "" for key in ("image-name", "image-ref", "image-tag"))
    name, path = name.strip().lower(), image_repository(ref)
    assert name or path, f"{IMAGE_INFO} names neither image-name nor image-ref: {descriptor[:500]!r}"
    if name in INTENDED_REPORT_REPOS:
        repo, how = INTENDED_REPORT_REPOS[name], f"image-name {name!r}"
    elif path in INTENDED_REPORT_REPOS_BY_REF:
        repo, how = INTENDED_REPORT_REPOS_BY_REF[path], f"image-ref {path!r}"
    else:
        assert not path.startswith(KNOWN_ORGS), (
            f"{IMAGE_INFO} names image-name {name!r}, image-ref {path!r}: a known organisation but an unlisted "
            "image; add it to INTENDED_REPORT_REPOS"
        )
        return "", f"image-name {name!r}, image-ref {path!r} is outside ublue-os and projectbluefin"
    if repo == "ublue-os/bluefin" and tag.strip().lower().startswith(LTS_TAG_PREFIX):
        repo, how = "ublue-os/bluefin-lts", f"{how} with image-tag {tag!r}"
    return repo, how


def is_aggregate_issues_link(url: str) -> bool:
    """Whether ChairLift resolves this issues link: its host is issues.projectbluefin.io, any case."""
    try:
        host = urlsplit(url.strip()).hostname or ""
    except ValueError:
        return False
    return host.lower() == AGGREGATE_ISSUES_HOST


def report_issue_url(configured: str, repo: str) -> str:
    """Where the "Report a Problem" row should point for a report repository.

    Only an issues.projectbluefin.io link is resolved, to ``repo``'s new-issue
    form (chairlift 865cfdd0); with no repo, or any other link, the configured
    value is expected as is.
    """
    if not is_aggregate_issues_link(configured):
        return configured
    parts = repo.strip().strip("/").split("/")
    if len(parts) != 2 or not all(parts):
        return configured
    return f"https://github.com/{parts[0]}/{parts[1]}/issues/new/choose"


def expected_issues_url(context, configured: str) -> tuple[str, str]:
    """The issues URL Control Center should show on this image, and why."""
    if not is_aggregate_issues_link(configured):
        return configured, "kept as configured"
    out, rc = base.run_ssh(context, READ_IMAGE_INFO)
    assert not (rc == 3 and out.strip() == NO_IMAGE_INFO), (
        f"{IMAGE_INFO} is missing, so the 'Report a Problem' destination for {configured} cannot be known"
    )
    assert rc == 0, f"could not read {IMAGE_INFO} (rc={rc}): {out[-500:]}"
    repo, how = intended_report_repo(out)
    return report_issue_url(configured, repo), f"{IMAGE_INFO}: {how}; report repository {repo or 'none'}"


def read_configuration(context) -> tuple[str, str]:
    out, rc = base.run_ssh(context, READ_CONFIG)
    first, _, text = out.partition("\n")
    assert rc == 0 and first.startswith("file="), f"could not read Control Center's configuration (rc={rc}): {out[-500:]}"
    path = first.removeprefix("file=")
    assert path != "none", f"none of {CONFIG_FILES} exists, so Control Center shows no help links"
    return path, text


@step("The help links are the ones this image's Control Center configuration names")
def help_links_match_the_configuration(context) -> None:
    path, text = read_configuration(context)
    links = configured_links(text)
    if links.get("issues"):
        links["issues"], why = expected_issues_url(context, links["issues"])
        print(f"CHAIRLIFT help: expecting 'Report a Problem' at {links['issues']} ({why})", flush=True)
    expected = [(title, links[key]) for key, title in HELP_LINKS if links.get(key)]
    assert expected, f"{path} names no help link (website, issues or chat)"
    nav.group_lists_the_rows(context, HELP_GROUP, ", ".join(title for title, _ in expected))
    for title, url in expected:
        nav.row_says(context, title, url)
    print(f"CHAIRLIFT help: the links are the ones {path} names: {expected}", flush=True)


@step("This system has no previous version to roll back to")
def no_previous_version(context) -> None:
    status = nav.bootc_status(context)
    assert status.get("rollback") is None, (
        f"bootc has a rollback deployment, so this scenario's freshly installed system is not what it expects: "
        f"{status.get('rollback')}"
    )
    print("[chairlift] bootc status: no rollback deployment", flush=True)
