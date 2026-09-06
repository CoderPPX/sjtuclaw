"""SJTU integrations configuration - config/sjtu.json.

A single credential registry for the SJTU website integrations (course
evaluation community, 教务系统, MOOC). Each site has its own subsection;
a site whose credentials are missing/empty is simply not registered at
runtime (the app starts normally, like Canvas without a token).

Credentials are captured through the Settings->认证 (Authentication)
section of the Desktop app (embedded-browser login); this module is the
storage/load boundary only - it never performs any login itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json

SJTU_CONFIG_PATH = Path("config/sjtu.json")

DEFAULT_JCOURSE_BASE_URL = "https://course.sjtu.plus"
DEFAULT_JWXT_BASE_URL = "https://i.sjtu.edu.cn"

#: Cookie keys whose presence marks an icourse163 login session as captured.
ICOURSE_SESSION_COOKIES = ("NTESSTUDYSI", "STUDY_INFO", "STUDY_SESS", "STUDY_PERSIST")


class SjtuConfigError(Exception):
    """Raised when config/sjtu.json is present but malformed."""


@dataclass
class JCourseCredential:
    base_url: str = DEFAULT_JCOURSE_BASE_URL
    api_key: str = ""

    @property
    def hasKey(self) -> bool:
        return bool(self.api_key.strip()) and not self.api_key.strip().startswith("YOUR_")


@dataclass
class JwxtCredential:
    base_url: str = DEFAULT_JWXT_BASE_URL
    cookies: dict[str, str] = field(default_factory=dict)

    @property
    def hasCookies(self) -> bool:
        return bool(self.cookies)


@dataclass
class IcourseCredential:
    cookies: dict[str, str] = field(default_factory=dict)

    @property
    def hasCookies(self) -> bool:
        return bool(
            self.cookies.get("NTESSTUDYSI")
            and any(k in self.cookies for k in ("STUDY_INFO", "STUDY_SESS", "STUDY_PERSIST"))
        )


@dataclass
class MySjtuSetting:
    enabled: bool = False


@dataclass
class SjtuConfig:
    jcourse: JCourseCredential = field(default_factory=JCourseCredential)
    jwxt: JwxtCredential = field(default_factory=JwxtCredential)
    icourse: IcourseCredential = field(default_factory=IcourseCredential)
    my_sjtu: MySjtuSetting = field(default_factory=MySjtuSetting)

    @property
    def hasJCourse(self) -> bool:
        return self.jcourse.hasKey

    @property
    def hasJwxt(self) -> bool:
        return self.jwxt.hasCookies

    @property
    def hasIcourse(self) -> bool:
        return self.icourse.hasCookies

    @property
    def hasMysjtu(self) -> bool:
        return self.my_sjtu.enabled

    @property
    def hasAny(self) -> bool:
        return self.hasJCourse or self.hasJwxt or self.hasIcourse or self.hasMysjtu


def _requireStringDict(raw: object, section: str, key: str) -> dict[str, str]:
    """Validate a subsection value as a JSON object of strings."""
    if not isinstance(raw, dict):
        raise SjtuConfigError(
            f"{SJTU_CONFIG_PATH}: '{section}.{key}' must be a JSON object"
        )
    result: dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(v, str):
            raise SjtuConfigError(
                f"{SJTU_CONFIG_PATH}: '{section}.{key}' values must be strings"
            )
        result[str(k)] = v
    return result


def loadSjtuConfig() -> SjtuConfig:
    """Load config/sjtu.json. Returns defaults (all sites disabled) if missing."""
    if not SJTU_CONFIG_PATH.is_file():
        return SjtuConfig()
    try:
        raw = json.loads(SJTU_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise SjtuConfigError(f"{SJTU_CONFIG_PATH} is not valid JSON: {e}")
    if not isinstance(raw, dict):
        raise SjtuConfigError(f"{SJTU_CONFIG_PATH} must be a JSON object")

    jcourse_raw = raw.get("jcourse")
    jwxt_raw = raw.get("jwxt")
    icourse_raw = raw.get("icourse")
    mysjtu_raw = raw.get("my_sjtu")

    jcourse = JCourseCredential()
    if jcourse_raw is not None:
        if not isinstance(jcourse_raw, dict):
            raise SjtuConfigError(f"{SJTU_CONFIG_PATH}: 'jcourse' must be a JSON object")
        jcourse = JCourseCredential(
            base_url=str(jcourse_raw.get("base_url", DEFAULT_JCOURSE_BASE_URL)).rstrip("/"),
            api_key=str(jcourse_raw.get("api_key", "")),
        )

    jwxt = JwxtCredential()
    if jwxt_raw is not None:
        if not isinstance(jwxt_raw, dict):
            raise SjtuConfigError(f"{SJTU_CONFIG_PATH}: 'jwxt' must be a JSON object")
        jwxt = JwxtCredential(
            base_url=str(jwxt_raw.get("base_url", DEFAULT_JWXT_BASE_URL)).rstrip("/"),
            cookies=_requireStringDict(jwxt_raw.get("cookies", {}), "jwxt", "cookies"),
        )

    icourse = IcourseCredential()
    if icourse_raw is not None:
        if not isinstance(icourse_raw, dict):
            raise SjtuConfigError(f"{SJTU_CONFIG_PATH}: 'icourse' must be a JSON object")
        icourse = IcourseCredential(
            cookies=_requireStringDict(icourse_raw.get("cookies", {}), "icourse", "cookies"),
        )

    my_sjtu = MySjtuSetting()
    if mysjtu_raw is not None:
        if not isinstance(mysjtu_raw, dict):
            raise SjtuConfigError(f"{SJTU_CONFIG_PATH}: 'my_sjtu' must be a JSON object")
        my_sjtu = MySjtuSetting(enabled=bool(mysjtu_raw.get("enabled", False)))

    return SjtuConfig(jcourse=jcourse, jwxt=jwxt, icourse=icourse, my_sjtu=my_sjtu)


def saveSjtuConfig(config: SjtuConfig) -> None:
    """Save config/sjtu.json."""
    SJTU_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    SJTU_CONFIG_PATH.write_text(
        json.dumps({
            "jcourse": {
                "base_url": config.jcourse.base_url,
                "api_key": config.jcourse.api_key,
            },
            "jwxt": {
                "base_url": config.jwxt.base_url,
                "cookies": config.jwxt.cookies,
            },
            "icourse": {
                "cookies": config.icourse.cookies,
            },
            "my_sjtu": {
                "enabled": config.my_sjtu.enabled,
            },
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
