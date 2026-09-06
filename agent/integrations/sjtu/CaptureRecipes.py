"""Credential capture recipes - declarative data for the Settings->认证 UI.

Each browser-authenticated site is described by: where the user logs in,
which cookie domain to capture from the embedded browser, and which cookie
keys mark the session as complete. The generic capture machinery (Qt cookie
listener in the desktop shell) consumes these; adding a site is just data.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent.integrations.sjtu.SjtuConfig import ICOURSE_SESSION_COOKIES


@dataclass(frozen=True)
class CaptureRecipe:
    site: str
    label: str
    login_url: str
    capture_domain_suffix: str
    #: Cookie keys whose presence marks the session as captured/complete.
    required_cookies: tuple[str, ...]
    #: Minimum accumulated cookie count before auto-capture (a pre-auth page
    #: sets few cookies; a real SSO session sets several).
    min_cookies: int = 1


CAPTURE_RECIPES: dict[str, CaptureRecipe] = {
    "jwxt": CaptureRecipe(
        site="jwxt",
        label="教务系统 (i.sjtu.edu.cn)",
        login_url="https://i.sjtu.edu.cn/jaccountlogin",
        capture_domain_suffix="i.sjtu.edu.cn",
        required_cookies=(),
        # jAccount SSO sets several i.sjtu.edu.cn cookies (e.g. keepalive +
        # session); a single pre-auth cookie must not trigger a capture.
        min_cookies=3,
    ),
    "icourse": CaptureRecipe(
        site="icourse",
        label="中国大学MOOC (icourse163.org)",
        login_url="https://www.icourse163.org/",
        capture_domain_suffix="icourse163.org",
        required_cookies=ICOURSE_SESSION_COOKIES,
        min_cookies=len(ICOURSE_SESSION_COOKIES),
    ),
}


def recipeForSite(site: str) -> CaptureRecipe | None:
    """Return the capture recipe for a site, or None when unknown."""
    return CAPTURE_RECIPES.get(site)
