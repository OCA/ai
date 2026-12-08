# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models
from odoo.fields import Domain
from odoo.tools import SQL

from .mcp_utils import hash_secret, index_of, verify_secret


class McpSecretMixin(models.AbstractModel):
    """Secrets kept only as a hash, in columns outside the ORM.

    For each name in ``_secret_names`` the table gets ``<name>_index`` (a digest
    prefix, to find the row) and ``<name>_hash`` (pbkdf2). No field, export or
    AI tool can read them.
    """

    _name = "mcp.secret.mixin"
    _description = "Mcp Secret Mixin"

    _secret_names = ()

    def init(self):
        result = super().init()
        table = SQL.identifier(self._table)
        for name in self._secret_names:
            self.env.cr.execute(
                SQL(
                    "ALTER TABLE %s ADD COLUMN IF NOT EXISTS %s varchar(8), "
                    "ADD COLUMN IF NOT EXISTS %s varchar",
                    table,
                    SQL.identifier(f"{name}_index"),
                    SQL.identifier(f"{name}_hash"),
                )
            )
            self.env.cr.execute(
                SQL(
                    "CREATE INDEX IF NOT EXISTS %s ON %s (%s)",
                    SQL.identifier(f"{self._table}_{name}_index_idx"),
                    table,
                    SQL.identifier(f"{name}_index"),
                )
            )
        return result

    def _store_secret(self, name, secret):
        """Keep the hash of ``secret`` as the ``name`` secret of the record."""
        self.ensure_one()
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET %s = %s, %s = %s WHERE id = %s",
                SQL.identifier(self._table),
                SQL.identifier(f"{name}_index"),
                index_of(secret),
                SQL.identifier(f"{name}_hash"),
                hash_secret(secret),
                self.id,
            )
        )

    def _rotate_secret(self, name, previous_name):
        """Move the ``name`` secret to ``previous_name``."""
        self.ensure_one()
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET %s = %s, %s = %s WHERE id = %s",
                SQL.identifier(self._table),
                SQL.identifier(f"{previous_name}_index"),
                SQL.identifier(f"{name}_index"),
                SQL.identifier(f"{previous_name}_hash"),
                SQL.identifier(f"{name}_hash"),
                self.id,
            )
        )

    @api.model
    def _find_by_secret(self, name, secret, domain=None):
        """The record whose ``name`` secret is ``secret`` and matches ``domain``.

        A sudo recordset, empty when there is none.
        """
        records = self.sudo().browse()
        if not secret:
            return records
        self.env.cr.execute(
            SQL(
                "SELECT id, %s FROM %s WHERE %s = %s",
                SQL.identifier(f"{name}_hash"),
                SQL.identifier(self._table),
                SQL.identifier(f"{name}_index"),
                index_of(secret),
            )
        )
        hashes = dict(self.env.cr.fetchall())
        if not hashes:
            return records
        candidates = self.sudo().search(
            Domain("id", "in", list(hashes)) & Domain(domain or [])
        )
        for record in candidates:
            hashed = hashes.get(record.id)
            if hashed and verify_secret(secret, hashed):
                return record
        return records
