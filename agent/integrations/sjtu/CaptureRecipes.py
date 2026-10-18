"""Credential capture recipes - declarative data for the Settings->认证 UI.

Each browser-authenticated site is described by: where the user logs in,
which cookie domain to capture from the embedded browser, and which cookie
keys mark the session as complete. The generic capture machinery (Qt cookie
listener in the desktop shell) consumes these; adding a site is just data.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from agent.integrations.sjtu.JwxtClient import probeJwxtSession
from agent.integrations.sjtu.IcourseClient import probeIcourseSession
from agent.integrations.sjtu.SjtuConfig import ICOURSE_SESSION_COOKIES


@dataclass(frozen=True)
class CaptureRecipe:
    site: str
    label: str
    login_url: str
    capture_domain_suffix: str
    #: Cookie keys whose presence marks the session as captured/complete.
    required_cookies: tuple[str, ...]
    #: Minimum accumulated cookie count before a capture attempt (the domain
    #: always carries at least its pre-auth cookies).
    min_cookies: int = 1
    #: Optional server-side liveness check run before a snapshot is saved.
    #: Cookie shape alone cannot distinguish "pre-auth" from "logged in" for
    #: every site (jwxt always has keepalive + JSESSIONID), so the recipe may
    #: require the session to pass a real request.
    probe: Callable[[dict[str, str]], bool] | None = None


CAPTURE_RECIPES: dict[str, CaptureRecipe] = {
    "jwxt": CaptureRecipe(
        site="jwxt",
        label="教务系统 (i.sjtu.edu.cn)",
        login_url="https://i.sjtu.edu.cn/jaccountlogin",
        capture_domain_suffix="i.sjtu.edu.cn",
        required_cookies=(),
        # i.sjtu.edu.cn only ever sets keepalive + JSESSIONID (jAccount SSO
        # cookies live on jaccount.sjtu.edu.cn) - the same two names pre- and
        # post-login, so count alone cannot prove a login. The threshold just
        # gates the attempt; probeJwxtSession makes the final call.
        min_cookies=2,
        probe=probeJwxtSession,
    ),
    "icourse": CaptureRecipe(
        site="icourse",
        label="中国大学MOOC (icourse163.org)",
        login_url="https://www.icourse163.org/",
        capture_domain_suffix="icourse163.org",
        required_cookies=ICOURSE_SESSION_COOKIES,
        min_cookies=len(ICOURSE_SESSION_COOKIES),
        probe=probeIcourseSession,
    ),
}


def recipeForSite(site: str) -> CaptureRecipe | None:
    """Return the capture recipe for a site, or None when unknown."""
    return CAPTURE_RECIPES.get(site)
