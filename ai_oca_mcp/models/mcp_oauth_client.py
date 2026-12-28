# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

MAX_PENDING_CLIENTS = 50
MAX_PENDING_PER_SOURCE = 5
PENDING_DAYS = 7
MAX_NAME_SIZE = 100
MAX_REDIRECT_URIS = 10
MAX_URI_SIZE = 512
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
# Private-use schemes of well known desktop clients. Any other one must be a
# reverse domain name, with a dot, as RFC 8252 asks.
KNOWN_SCHEMES = {"cursor", "vscode", "vscode-insiders", "windsurf", "claude", "zed"}


def _split_uri(uri):
    """The parts of ``uri``, or None when it is not valid."""
    if "\\" in uri:
        # Not allowed in a URI, and browsers read it as a slash.
        return None
    try:
        return urlsplit(uri)
    except ValueError:
        return None


def redirect_uri_error(uri):
    """Why ``uri`` cannot be a redirect URI, or None when it can."""
    if not isinstance(uri, str) or not uri or len(uri) > MAX_URI_SIZE:
        return "Not a valid URI."
    parts = _split_uri(uri)
    if parts is None:
        return "Not a valid URI."
    if not parts.scheme:
        return "A redirect URI must be absolute."
    if parts.fragment:
        return "A redirect URI cannot have a fragment."
    scheme = parts.scheme.lower()
    if scheme == "https":
        return None if parts.hostname else "A redirect URI needs a host."
    if scheme == "http":
        if parts.hostname not in LOOPBACK_HOSTS:
            return "http is only allowed for localhost."
        return None
    if scheme in KNOWN_SCHEMES or "." in scheme:
        return None
    return "This scheme is not allowed."


class McpOauthClient(models.Model):
    """A program that asked to connect to the MCP servers with OAuth.

    Clients register themselves, so each one waits for an administrator to approve
    it before anybody can connect it.
    """

    _name = "mcp.oauth.client"
    _description = "Mcp OAuth Client"
    _order = "id desc"

    name = fields.Char(required=True, readonly=True)
    client_id = fields.Char(
        required=True,
        readonly=True,
        copy=False,
        index=True,
        default=lambda self: "mcpc_" + secrets.token_urlsafe(16),
    )
    redirect_uris = fields.Text(required=True, readonly=True)
    state = fields.Selection(
        [
            ("pending", "Waiting for approval"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        required=True,
        default="pending",
        readonly=True,
    )
    source = fields.Char(readonly=True, help="The address the client registered from.")
    token_ids = fields.One2many("mcp.oauth.token", "client_id", string="Connections")

    _client_id_uniq = models.Constraint(
        "unique(client_id)", "The client id must be unique"
    )

    @api.constrains("redirect_uris")
    def _check_redirect_uris(self):
        for client in self:
            for uri in client._redirect_uri_list():
                error = redirect_uri_error(uri)
                if error:
                    raise ValidationError(
                        self.env._(
                            "Redirect URI %(uri)s: %(error)s", uri=uri, error=error
                        )
                    )

    def action_approve(self):
        self._check_admin()
        self.sudo().write({"state": "approved"})

    def action_reject(self):
        """Reject the client and end every connection it holds."""
        self._check_admin()
        self.sudo().write({"state": "rejected"})
        self.sudo().token_ids.action_revoke()

    def _check_admin(self):
        if not self.env.is_system():
            raise AccessError(
                self.env._("Only an administrator decides which clients may connect.")
            )

    def _redirect_uri_list(self):
        self.ensure_one()
        return [
            line.strip()
            for line in (self.redirect_uris or "").splitlines()
            if line.strip()
        ]

    def _redirect_uri_allowed(self, uri):
        """Whether ``uri`` is one of the registered. The port of a loopback address
        may change, as its programs take a free one (RFC 8252)."""
        self.ensure_one()
        if uri in self._redirect_uri_list():
            return True
        parts = _split_uri(uri or "")
        if (
            parts is None
            or parts.scheme != "http"
            or parts.hostname not in LOOPBACK_HOSTS
        ):
            return False
        for registered in self._redirect_uri_list():
            other = _split_uri(registered)
            if (
                other is not None
                and other.scheme == "http"
                and other.hostname == parts.hostname
                and other.path == parts.path
                and other.query == parts.query
            ):
                return True
        return False

    @api.model
    def _find(self, client_id):
        return self.sudo().search([("client_id", "=", client_id or "")], limit=1)

    @api.model
    def _register_client(self, name, redirect_uris, source=None):
        """The client for a registration. Registering the same name and redirect URIs
        again gives the same client back, with its approval and connections, as
        claude.ai does on every reconnection.

        Raises ``ValueError`` for what the client sent and ``OverflowError`` when too
        many clients are waiting for approval, in all or from ``source``.
        """
        name = (name or "").strip()
        if not name or len(name) > MAX_NAME_SIZE:
            raise ValueError("client_name is required, and at most 100 characters.")
        if (
            not isinstance(redirect_uris, list)
            or not redirect_uris
            or len(redirect_uris) > MAX_REDIRECT_URIS
        ):
            raise ValueError("redirect_uris must be a list of up to 10 URIs.")
        for uri in redirect_uris:
            error = redirect_uri_error(uri)
            if error:
                raise ValueError(f"{uri}: {error}")
        text = "\n".join(redirect_uris)
        clients = self.sudo()
        client = clients.search(
            [("name", "=", name), ("redirect_uris", "=", text)], limit=1
        )
        if client:
            return client
        pending = [("state", "=", "pending")]
        if clients.search_count(pending) >= MAX_PENDING_CLIENTS or (
            source
            and clients.search_count(pending + [("source", "=", source)])
            >= MAX_PENDING_PER_SOURCE
        ):
            raise OverflowError("Too many clients are waiting for approval.")
        return clients.create({"name": name, "redirect_uris": text, "source": source})

    @api.autovacuum
    def _gc_pending(self):
        """Drop the clients nobody approved in a week, that never connected."""
        limit = fields.Datetime.now() - timedelta(days=PENDING_DAYS)
        self.sudo().search(
            [("state", "=", "pending"), ("create_date", "<", limit)]
        ).unlink()
