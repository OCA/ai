# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import hashlib
import ipaddress
import logging
import secrets

from passlib.context import CryptContext

_logger = logging.getLogger(__name__)

# Characters of the secret's digest kept in clear to find the row.
INDEX_SIZE = 8

# Few rounds: the secrets are uniformly random, there is no dictionary to resist.
SECRET_CRYPT_CONTEXT = CryptContext(["pbkdf2_sha512"], pbkdf2_sha512__rounds=6000)

KEY_PREFIX = "mcpk_"
ACCESS_TOKEN_PREFIX = "mcpa_"
REFRESH_TOKEN_PREFIX = "mcpr_"

# Settings, stored as ir.config_parameter, with their defaults.
ALLOWED_NETWORKS_PARAM = "ai_oca_mcp.allowed_networks"
CALLS_PER_MINUTE_PARAM = "ai_oca_mcp.calls_per_minute"
CALLS_PER_MINUTE = 60
MAX_RESULT_CHARS_PARAM = "ai_oca_mcp.max_result_chars"
MAX_RESULT_CHARS = 20000
LOG_RETENTION_DAYS_PARAM = "ai_oca_mcp.log_retention_days"
LOG_RETENTION_DAYS = 90

# The most a request may weigh, read before anyone is known.
MAX_BODY_SIZE = 1024 * 1024


def generate_secret(prefix=""):
    return prefix + secrets.token_urlsafe(32)


def index_of(secret):
    """What is stored in clear to find a secret: a digest, never the secret."""
    return hashlib.sha256(secret.encode()).hexdigest()[:INDEX_SIZE]


def hash_secret(secret):
    return SECRET_CRYPT_CONTEXT.hash(secret)


def verify_secret(secret, hashed):
    try:
        return SECRET_CRYPT_CONTEXT.verify(secret, hashed)
    except ValueError:
        return False


def get_param_int(env, name, default):
    value = env["ir.config_parameter"].sudo().get_param(name)
    try:
        return int(value) if value not in (None, False, "") else default
    except ValueError:
        return default


def parse_networks(text):
    """The networks of a comma or space separated list.

    Returns ``(networks, invalid)``: the valid ones, and the entries that are not.
    """
    networks, invalid = [], []
    for item in (text or "").replace(",", " ").split():
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            invalid.append(item)
    return networks, invalid


def network_allowed(env, address):
    """Whether ``address`` may reach the MCP endpoints. No list means everybody;
    a list without a single valid entry means nobody."""
    text = env["ir.config_parameter"].sudo().get_param(ALLOWED_NETWORKS_PARAM)
    if not (text or "").strip():
        return True
    networks, invalid = parse_networks(text)
    if invalid:
        _logger.warning("Ignoring invalid MCP allowed networks: %s", invalid)
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)
