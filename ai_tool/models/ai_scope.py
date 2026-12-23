# Copyright 2026 Dixmit
# Copyright 2026 ForgeFlow
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

ACCESS_SELECTION = [
    ("read", "Read"),
    ("write", "Write"),
    ("delete", "Write and delete"),
]
ACCESS_RANK = {code: rank for rank, (code, __) in enumerate(ACCESS_SELECTION)}
# What each need asks of the ceiling of a scope.
NEED_RANK = {"read": 0, "write": 1, "delete": 2}


class AiScope(models.Model):
    """
    It allows to limit the permissions of the AI when it acts for a person.

    Interesting to force that something is only accessible within the defined scope.
    """

    _name = "ai.scope"
    _description = "AI Scope"
    _order = "name, id"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(
        default=True,
        help="An archived scope stays in force where a call names it.",
    )
    mode = fields.Selection(
        [
            ("all", "All the person's groups"),
            ("groups", "Only these groups"),
        ],
        required=True,
        default="all",
    )
    group_ids = fields.Many2many(
        "res.groups",
        "ai_scope_group_rel",
        "scope_id",
        "group_id",
        help="The groups the AI may act with, among those of the person.",
    )
    max_access = fields.Selection(
        ACCESS_SELECTION,
        string="At Most",
        required=True,
        default="delete",
        help="The most a tool may do. 'Read' leaves out the tools that change data.",
    )
    allow_methods = fields.Boolean(
        default=True,
        help="Whether the AI may use the tools that run methods.",
    )

    @api.constrains("mode", "group_ids")
    def _check_group_ids(self):
        for scope in self:
            if scope.mode == "groups" and not scope.group_ids:
                raise ValidationError(
                    self.env._(
                        "'Only these groups' with no groups would leave the AI "
                        "with no rights at all. Pick the groups, or choose "
                        "another reach."
                    )
                )

    @api.model
    def _forced_ids(self):
        """
        The ids of the scopes the call names, as a tuple. The caller sends only
        ids, so anything else is ignored.
        """
        ids = self.env.context.get("ai_scope_ids")
        if not isinstance(ids, list | tuple):
            return ()
        return tuple(i for i in ids if isinstance(i, int) and not isinstance(i, bool))

    @api.model
    def _forced(self):
        """
        The scopes the call names, archived ones included; they can only narrow.
        """
        ids = self._forced_ids()
        if not ids:
            return self.browse()
        # Sudo: called from _get_group_ids(), where an access check would recurse.
        return self.sudo().with_context(active_test=False).browse(ids).exists()

    @api.model
    def _reduce_group_ids(self, group_ids):
        """Narrow ``group_ids`` by each bounding scope in turn."""
        for scope in self._forced():
            group_ids = scope._apply_groups(group_ids)
        return group_ids

    def _apply_groups(self, group_ids):
        """``group_ids`` among the groups of this scope and the ones they imply."""
        self.ensure_one()
        if self.mode != "groups":
            return group_ids
        allowed = set(self.group_ids.all_implied_ids.ids)
        return tuple(g for g in group_ids if g in allowed)

    @api.model
    def _ceiling(self):
        """``(access, methods)``: the lowest ceiling of the bounding scopes."""
        access, methods = "delete", True
        for scope in self._forced():
            if ACCESS_RANK[scope.max_access] < ACCESS_RANK[access]:
                access = scope.max_access
            methods = methods and scope.allow_methods
        return access, methods

    @api.model
    def _ceiling_refusal(self, need):
        """
        Checks if the current scope allows the action need.
        """
        if need is None:
            return None
        access, methods = self._ceiling()
        if need == "method":
            if methods:
                return None
            return self.env._("Your AI scope does not let it run methods.")
        if NEED_RANK[need] <= ACCESS_RANK[access]:
            return None
        return self.env._(
            "Your AI scope lets the tools %(access)s at most.",
            access=dict(ACCESS_SELECTION)[access].lower(),
        )

    def _may_assign_anything(self):
        return self.env.su or (
            not self.env.context.get("ai_call")
            and self.env.user.has_group("base.group_system")
        )

    def _check_within_reach(self):
        """
        Refuse a scope that gives more than the person who writes it has. Not a
        constraint: constraints run as sudo, and this depends on the real user.
        """
        if self._may_assign_anything():
            return
        held = set(self.env.user._get_group_ids())
        access, methods = self._ceiling()
        for scope in self:
            beyond = scope.group_ids.filtered(lambda g: g.id not in held)
            if scope.mode == "groups" and beyond:
                raise AccessError(
                    self.env._(
                        "You cannot choose groups you do not have yourself: %s.",
                        ", ".join(beyond.mapped("full_name")),
                    )
                )
            if ACCESS_RANK[scope.max_access] > ACCESS_RANK[access]:
                raise AccessError(
                    self.env._(
                        "Your own AI scope lets the tools %(access)s at most, so "
                        "this one cannot go further.",
                        access=dict(ACCESS_SELECTION)[access].lower(),
                    )
                )
            if scope.allow_methods and not methods:
                raise AccessError(
                    self.env._(
                        "Your own AI scope does not let it run methods, so this "
                        "one cannot either."
                    )
                )

    def _check_not_ai(self):
        """The AI may not change what limits it."""
        if self.env.context.get("ai_call") and not self.env.su:
            raise AccessError(self.env._("The AI may not change an AI scope."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_not_ai()
        # The check is on the record, once the defaults are in, and in a savepoint:
        # a caller that catches the error does not keep the scope.
        with self.env.cr.savepoint():
            scopes = super().create(vals_list)
            scopes._check_within_reach()
        self._clear_caches()
        return scopes

    def write(self, vals):
        self._check_not_ai()
        with self.env.cr.savepoint():
            result = super().write(vals)
            self._check_within_reach()
        self._clear_caches()
        return result

    def unlink(self):
        self._check_not_ai()
        result = super().unlink()
        self._clear_caches()
        return result

    @api.model
    def _clear_caches(self):
        """The caches of access are keyed on the ids of the scopes, not on what they
        say, so they do not follow a scope that changes."""
        self.env.invalidate_all()
        self.env.transaction.invalidate_access_cache()
        self.env.transaction.invalidate_ormcache()
