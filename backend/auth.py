"""Sign in with Atlassian (OAuth 2.0 3LO), login tokens, roles and Jira access.

Layers, from outside in:
  * ``router`` / ``users_router``  - HTTP endpoints only.
  * ``AuthService``                - login use case (create/update the user).
  * ``JiraAccessService``          - valid Atlassian token + Jira site per user.
  * ``AtlassianClient``            - the only code that talks to Atlassian;
                                     a Protocol, so tests inject a fake.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Protocol
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.database import Database

from backend.db import get_database
from backend.domain import AtlassianTokens, JiraSite, Role, RoleUpdate, TokenResponse, User
from backend.repositories import NotFoundError, UserRepository
from backend.security import FernetTokenCipher, InvalidTokenError, JwtCodec, TokenCipher
from backend.settings import ConfigurationError, Settings, get_settings, normalize_site_url

AUTHORIZE_URL = "https://auth.atlassian.com/authorize"
TOKEN_URL = "https://auth.atlassian.com/oauth/token"
ME_URL = "https://api.atlassian.com/me"
RESOURCES_URL = "https://api.atlassian.com/oauth/token/accessible-resources"

STATE_COOKIE = "atlassian_oauth_state"
SESSION_COOKIE = "qa_session"
STATE_TTL = timedelta(minutes=10)
# Refresh a little before the real expiry so a token never dies mid-request.
EXPIRY_MARGIN = timedelta(seconds=60)


# --------------------------------------------------------------------------- #
# Atlassian client
# --------------------------------------------------------------------------- #
class AtlassianError(Exception):
    """Atlassian refused a request (bad code, revoked refresh token, ...)."""


@dataclass(frozen=True)
class TokenGrant:
    access_token: str
    refresh_token: str | None
    expires_in: int

    def to_tokens(self, now: datetime) -> AtlassianTokens:
        return AtlassianTokens(
            access_token=self.access_token,
            refresh_token=self.refresh_token,
            expires_at=now + timedelta(seconds=self.expires_in),
        )


class AtlassianClient(Protocol):
    def authorization_url(self, state: str) -> str: ...

    def exchange_code(self, code: str) -> TokenGrant: ...

    def refresh(self, refresh_token: str) -> TokenGrant: ...

    def get_me(self, access_token: str) -> dict[str, Any]: ...

    def get_accessible_resources(self, access_token: str) -> list[dict[str, Any]]: ...


class HttpAtlassianClient:
    """Real Atlassian OAuth 2.0 client over HTTPS."""

    def __init__(self, settings: Settings, http: httpx.Client | None = None) -> None:
        if not (settings.atlassian_client_id and settings.atlassian_client_secret):
            raise ConfigurationError(
                "ATLASSIAN_CLIENT_ID and ATLASSIAN_CLIENT_SECRET must be set."
            )
        self._settings = settings
        self._http = http or httpx.Client(timeout=30)

    def authorization_url(self, state: str) -> str:
        query = {
            "audience": "api.atlassian.com",
            "client_id": self._settings.atlassian_client_id,
            "scope": " ".join(self._settings.atlassian_scopes),
            "redirect_uri": self._settings.atlassian_redirect_uri,
            "state": state,
            "response_type": "code",
            "prompt": "consent",
        }
        return f"{AUTHORIZE_URL}?{urlencode(query)}"

    def _token_request(self, body: dict[str, str]) -> TokenGrant:
        body |= {
            "client_id": self._settings.atlassian_client_id,
            "client_secret": self._settings.atlassian_client_secret,
        }
        data = self._json(self._send("POST", TOKEN_URL, json=body), "Token request")
        try:
            return TokenGrant(
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token"),
                expires_in=int(data.get("expires_in", 3600)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AtlassianError("Atlassian returned an unexpected token response.") from exc

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """One HTTP call; network failures become AtlassianError."""
        try:
            return self._http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise AtlassianError(f"Could not reach Atlassian: {exc}") from exc

    @staticmethod
    def _json(response: httpx.Response, what: str) -> Any:
        """Decode a successful response, or raise AtlassianError with Atlassian's
        own error description (never a token)."""
        if response.status_code != 200:
            detail = ""
            try:
                body = response.json()
                detail = body.get("error_description") or body.get("error") or ""
            except ValueError:
                pass
            suffix = f": {detail}" if detail else ""
            raise AtlassianError(f"{what} failed ({response.status_code}){suffix}.")
        try:
            return response.json()
        except ValueError as exc:
            raise AtlassianError(f"{what} returned invalid JSON.") from exc

    def exchange_code(self, code: str) -> TokenGrant:
        return self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._settings.atlassian_redirect_uri,
            }
        )

    def refresh(self, refresh_token: str) -> TokenGrant:
        return self._token_request(
            {"grant_type": "refresh_token", "refresh_token": refresh_token}
        )

    def _get(self, url: str, access_token: str) -> Any:
        response = self._send(
            "GET",
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
        )
        return self._json(response, f"GET {url}")

    def get_me(self, access_token: str) -> dict[str, Any]:
        return self._get(ME_URL, access_token)

    def get_accessible_resources(self, access_token: str) -> list[dict[str, Any]]:
        return self._get(RESOURCES_URL, access_token)


# --------------------------------------------------------------------------- #
# Services
# --------------------------------------------------------------------------- #
class NoJiraSiteError(Exception):
    """The Atlassian account has no Jira site this deployment accepts."""


class UnknownJiraSiteError(Exception):
    """A request named a Jira site the user did not grant us at sign-in."""


class JiraAccessError(Exception):
    """The user has no usable Atlassian token and must sign in again."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_jira_resource(resource: dict[str, Any]) -> bool:
    """Atlassian lists every product the user granted; keep Jira sites only."""
    scopes = resource.get("scopes")
    return scopes is None or any("jira" in str(scope) for scope in scopes)


def select_jira_sites(
    resources: list[dict[str, Any]], allowed_sites: tuple[str, ...] = ()
) -> list[JiraSite]:
    """The Jira sites a user may work with.

    ``allowed_sites`` empty: every Jira site the user granted (open sign-in).
    Otherwise only those sites, and sign-in is refused if none match.
    """
    sites = [
        JiraSite(
            id=str(resource["id"]),
            url=str(resource.get("url", "")).rstrip("/"),
            name=str(resource.get("name", "")),
        )
        for resource in resources
        if resource.get("id") and _is_jira_resource(resource)
    ]
    if allowed_sites:
        sites = [site for site in sites if normalize_site_url(site.url) in allowed_sites]
        if not sites:
            raise NoJiraSiteError(
                "This Atlassian account has no access to "
                f"{' or '.join(allowed_sites)}. Ask the team to add you to that Jira site."
            )
    if not sites:
        raise NoJiraSiteError(
            "This Atlassian account has no Jira site. Create a free one at "
            "atlassian.com, then sign in again and grant access to it."
        )
    return sites


def _default_site_id(sites: list[JiraSite], current: str | None) -> str:
    """Keep the user's current default site while they still have it."""
    ids = [site.id for site in sites]
    return current if current in ids else ids[0]


class AuthService:
    """Completes a sign-in: tokens -> profile -> site -> stored user."""

    def __init__(
        self,
        users: UserRepository,
        client: AtlassianClient,
        settings: Settings,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._users = users
        self._client = client
        self._settings = settings
        self._clock = clock

    def _role_for(self, email: str | None, current: Role | None) -> Role:
        admin_email = self._settings.admin_email
        if admin_email and email and email.strip().lower() == admin_email:
            return Role.ADMIN
        return current or Role.TEAM_LEAD

    def sign_in(self, code: str) -> User:
        grant = self._client.exchange_code(code)
        profile = self._client.get_me(grant.access_token)
        sites = select_jira_sites(
            self._client.get_accessible_resources(grant.access_token),
            self._settings.allowed_jira_sites,
        )

        account_id = profile.get("account_id")
        if not account_id:
            raise AtlassianError("Atlassian did not return the account ID (scope read:me).")
        name = profile.get("name") or profile.get("nickname") or account_id
        email = profile.get("email")

        existing = self._users.get_by_account_id(account_id)
        if existing is None:
            user = self._users.add(
                User(
                    id=0,
                    atlassian_account_id=account_id,
                    name=name,
                    email=email,
                    role=self._role_for(email, None),
                    jira_site_id=_default_site_id(sites, None),
                    jira_sites=sites,
                )
            )
        else:
            user = self._users.update(
                existing.model_copy(
                    update={
                        "name": name,
                        "email": email,
                        "role": self._role_for(email, existing.role),
                        "jira_site_id": _default_site_id(sites, existing.jira_site_id),
                        "jira_sites": sites,
                    }
                )
            )

        self._users.save_tokens(user.id, grant.to_tokens(self._clock()))
        return user


class JiraAccessService:
    """Gives other parts a valid Atlassian token for a user's Jira site."""

    def __init__(
        self,
        users: UserRepository,
        client: AtlassianClient,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._users = users
        self._client = client
        self._clock = clock

    def get_jira_access(self, user: User, site_id: str | None = None) -> tuple[str, str]:
        """Return ``(access_token, cloud_id)``, refreshing an expired token.

        ``site_id`` picks one of the user's Jira sites; default: their default.
        """
        cloud_id = resolve_site_id(user, site_id)
        tokens = self._users.get_tokens(user.id)
        if tokens is None or not cloud_id:
            raise JiraAccessError("No Atlassian sign-in found for this user.")

        if tokens.expires_at - EXPIRY_MARGIN <= self._clock():
            if not tokens.refresh_token:
                raise JiraAccessError("Atlassian session expired. Sign in again.")
            try:
                grant = self._client.refresh(tokens.refresh_token)
            except AtlassianError as exc:
                raise JiraAccessError(
                    "Atlassian session expired. Sign in again."
                ) from exc
            refreshed = grant.to_tokens(self._clock())
            if refreshed.refresh_token is None:  # not rotated: keep the old one
                refreshed.refresh_token = tokens.refresh_token
            self._users.save_tokens(user.id, refreshed)
            tokens = refreshed

        return tokens.access_token, cloud_id


def resolve_site_id(user: User, site_id: str | None) -> str | None:
    """``site_id`` if the user granted it at sign-in, else their default site."""
    if site_id is None:
        return user.jira_site_id
    if site_id not in {site.id for site in user.jira_sites}:
        raise UnknownJiraSiteError(
            f"Jira site {site_id} is not one of yours. See GET /auth/me for your sites."
        )
    return site_id


# --------------------------------------------------------------------------- #
# FastAPI dependencies
# --------------------------------------------------------------------------- #
DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
_bearer = HTTPBearer(auto_error=False)


def get_token_cipher(settings: SettingsDep) -> TokenCipher:
    return FernetTokenCipher(settings.token_encryption_key)


def get_jwt_codec(settings: SettingsDep) -> JwtCodec:
    return JwtCodec(settings.jwt_secret, settings.jwt_algorithm)


def get_atlassian_client(settings: SettingsDep) -> AtlassianClient:
    return HttpAtlassianClient(settings)


def get_user_repository(
    db: DatabaseDep, cipher: Annotated[TokenCipher, Depends(get_token_cipher)]
) -> UserRepository:
    return UserRepository(db, cipher)


UsersDep = Annotated[UserRepository, Depends(get_user_repository)]
JwtDep = Annotated[JwtCodec, Depends(get_jwt_codec)]
ClientDep = Annotated[AtlassianClient, Depends(get_atlassian_client)]


def get_jira_access_service(users: UsersDep, client: ClientDep) -> JiraAccessService:
    return JiraAccessService(users, client)


def get_current_user(
    request: Request,
    users: UsersDep,
    codec: JwtDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """The user making this request, from the bearer token (API clients) or
    the session cookie set at sign-in (browsers). The role is always read
    from the database, so role changes apply at once."""
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Not signed in.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    token = credentials.credentials if credentials else request.cookies.get(SESSION_COOKIE)
    if not token:
        raise unauthorized
    try:
        payload = codec.decode(token, token_type="access")
        user = users.get(int(payload["sub"]))
    except (InvalidTokenError, KeyError, ValueError):
        raise unauthorized from None
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: Role) -> Callable[[User], User]:
    """Dependency factory: allow only users holding one of ``roles``."""

    def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed for your role.")
        return user

    return checker


AdminUser = Annotated[User, Depends(require_role(Role.ADMIN))]
ExpertUser = Annotated[User, Depends(require_role(Role.HUMAN_EXPERT, Role.ADMIN))]


def get_jira_access(
    user: User, db: Database | None = None, site_id: str | None = None
) -> tuple[str, str]:
    """Convenience entry point for code outside a request (e.g. scripts)."""
    settings = get_settings()
    users = UserRepository(
        get_database() if db is None else db,
        FernetTokenCipher(settings.token_encryption_key),
    )
    return JiraAccessService(users, HttpAtlassianClient(settings)).get_jira_access(
        user, site_id
    )


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["users"])


def _is_safe_next(path: str | None, settings: Settings) -> bool:
    """Same-site relative paths or our own front end: never an open redirect."""
    if not path:
        return False
    home = settings.frontend_url
    # "/?..." keeps the page that a link from Jira opens.
    if home and (path.rstrip("/") == home or path.startswith(f"{home}/?")):
        return True
    return path.startswith("/") and not path.startswith(("//", "/\\"))


def _cookie_secure(settings: Settings) -> bool:
    return settings.atlassian_redirect_uri.startswith("https://")


@router.get(
    "/atlassian/login",
    summary="Start Sign in with Atlassian",
    description=(
        "Open this in a browser. Each person signs in with their own Atlassian "
        "account. Pass `next` (a path such as `/docs`, or FRONTEND_URL) to come back to the app "
        "signed in; without it, the callback returns the login token as JSON."
    ),
)
def atlassian_login(
    client: ClientDep, codec: JwtDep, settings: SettingsDep, next: str | None = None
) -> RedirectResponse:
    if next is not None and not _is_safe_next(next, settings):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "`next` must be a relative path or the front end.")
    nonce = secrets.token_urlsafe(32)
    claims = {"nonce": nonce} | ({"next": next} if next else {})
    state = codec.encode(claims, token_type="oauth_state", ttl=STATE_TTL)
    response = RedirectResponse(client.authorization_url(state), status.HTTP_302_FOUND)
    response.set_cookie(
        STATE_COOKIE,
        nonce,
        max_age=int(STATE_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(settings),
    )
    return response


def _check_state(
    state: str | None, cookie_nonce: str | None, codec: JwtCodec
) -> dict[str, Any]:
    """Block forged callbacks: the state must be ours, fresh and bound to
    this browser via the nonce cookie. Returns the state's claims."""
    if not state or not cookie_nonce:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing OAuth state.")
    try:
        payload = codec.decode(state, token_type="oauth_state")
    except InvalidTokenError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid OAuth state.") from None
    if not secrets.compare_digest(str(payload.get("nonce", "")), cookie_nonce):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid OAuth state.")
    return payload


@router.get(
    "/atlassian/callback",
    response_model=TokenResponse,
    summary="Atlassian redirects here after the user allows our app",
)
def atlassian_callback(
    request: Request,
    users: UsersDep,
    client: ClientDep,
    codec: JwtDep,
    settings: SettingsDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> Response:
    claims = _check_state(state, request.cookies.get(STATE_COOKIE), codec)
    if error or not code:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"Atlassian sign-in failed: {error or 'no code'}."
        )

    try:
        user = AuthService(users, client, settings).sign_in(code)
    except NoJiraSiteError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    except AtlassianError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None

    ttl = timedelta(minutes=settings.jwt_expire_minutes)
    token = codec.encode(
        {"sub": str(user.id), "role": user.role.value}, token_type="access", ttl=ttl
    )

    next_path = claims.get("next")
    response: Response
    if _is_safe_next(next_path, settings):
        response = RedirectResponse(next_path, status.HTTP_303_SEE_OTHER)
    else:
        response = JSONResponse(
            TokenResponse(access_token=token, user=user).model_dump(mode="json")
        )
    # The browser stays signed in as this user; API clients use the bearer token.
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(settings),
    )
    response.delete_cookie(STATE_COOKIE)
    return response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out of this browser",
)
def logout() -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(SESSION_COOKIE)
    return response


@router.get("/me", response_model=User, summary="The signed-in user")
def read_me(user: CurrentUser) -> User:
    return user


@users_router.get("", response_model=list[User], summary="List users (admin)")
def list_users(_: AdminUser, users: UsersDep) -> list[User]:
    return users.list()


@users_router.put("/{user_id}/role", response_model=User, summary="Change a role (admin)")
def change_role(user_id: int, body: RoleUpdate, _: AdminUser, users: UsersDep) -> User:
    try:
        return users.set_role(user_id, body.role)
    except NotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.") from None
