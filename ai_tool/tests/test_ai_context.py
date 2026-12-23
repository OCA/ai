# Copyright 2026 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import inspect
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user, users


class TestAiContext(TransactionCase):
    """What an AI call sees must not leak into what the person sees, nor the
    other way round: several caches are keyed by the user alone."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.group = cls.env.ref("base.group_system")
        cls.user = new_test_user(
            cls.env, login="ai_context_user", groups="base.group_user,base.group_system"
        )
        cls.partner = cls.env["res.partner"].create({"name": "Context Partner"})

    def _restricting(self, drop):
        """The hook, narrowed as a scope would: every group but ``drop``."""

        def restrict(users_self, group_ids):
            return tuple(g for g in group_ids if g not in drop)

        return patch.object(
            type(self.env["res.users"]), "_ai_restrict_group_ids", restrict
        )

    def _env(self, ai=False):
        env = self.env(user=self.user)
        env.invalidate_all()
        return env(context=dict(env.context, ai_call=True)) if ai else env

    def test_groups_untouched_without_the_hook(self):
        human = self._env().user._get_group_ids()
        self.assertEqual(self._env(ai=True).user._get_group_ids(), human)

    def test_groups_reduced_only_in_an_ai_call(self):
        with self._restricting({self.group.id}):
            ai_first = self._env(ai=True).user._get_group_ids()
            human = self._env().user._get_group_ids()
            ai_after = self._env(ai=True).user._get_group_ids()
        self.assertNotIn(self.group.id, ai_first)
        self.assertIn(self.group.id, human)
        self.assertEqual(ai_first, ai_after)

    def test_context_key_alone_gives_nothing_more(self):
        """A caller that sends the key itself only gets the hook, which narrows."""
        human = self._env().user._get_group_ids()
        sent = self._env(ai=True).user._get_group_ids()
        self.assertTrue(set(sent) <= set(human))

    def test_access_domains_kept_apart_human_first(self):
        human_env, ai_env = self._env(), self._env(ai=True)
        with self._restricting(set(human_env.user._get_group_ids())):
            human = human_env["res.users"]._access_domain("write")
            ai = ai_env["res.users"]._access_domain("write")
        # The person has a permission, but restrictions (multi-company) narrow it to a
        # condition: neither true nor false. Not false means some access.
        self.assertFalse(human.is_false())
        # No groups leave no permission, so the domain is false: no access at all.
        self.assertTrue(ai.is_false())

    def test_access_domains_kept_apart_ai_first(self):
        human_env, ai_env = self._env(), self._env(ai=True)
        with self._restricting(set(human_env.user._get_group_ids())):
            ai = ai_env["res.users"]._access_domain("write")
            human = human_env["res.users"]._access_domain("write")
        # No groups leave no permission, so the domain is false: no access at all.
        self.assertTrue(ai.is_false())
        # The person has a permission, but restrictions (multi-company) narrow it to a
        # condition: neither true nor false. Not false means some access.
        self.assertFalse(human.is_false())

    def test_readable_records_kept_apart(self):
        """The cache of the records the user can read is not shared either."""
        human_env, ai_env = self._env(), self._env(ai=True)
        with self._restricting(set(human_env.user._get_group_ids())):
            self.assertTrue(self.partner.with_env(human_env).has_access("read"))
            self.assertFalse(self.partner.with_env(ai_env).has_access("read"))
            self.assertTrue(self.partner.with_env(human_env).has_access("read"))

    def test_has_access_follows_the_reduced_groups(self):
        human_env, ai_env = self._env(), self._env(ai=True)
        with self._restricting(set(human_env.user._get_group_ids())):
            self.assertFalse(ai_env["res.users"].has_access("write"))
            self.assertTrue(human_env["res.users"].has_access("write"))

    def test_access_keyed_by_the_ai_call(self):
        def key(**context):
            return self.env(context=context)._access_context

        human = key()
        self.assertEqual(key(ai_call=None, ai_scope_ids=None), human)
        # The scopes alone do nothing.
        self.assertEqual(key(ai_scope_ids=[1]), human)
        self.assertNotEqual(key(ai_call=True), human)
        self.assertNotEqual(key(ai_call=True, ai_scope_ids=[1]), key(ai_call=True))
        self.assertNotEqual(
            key(ai_call=True, ai_scope_ids=[1]), key(ai_call=True, ai_scope_ids=[2])
        )
        self.assertNotEqual(
            key(ai_call=True, allowed_company_ids=[1]), key(ai_call=True)
        )

    def test_tool_runs_in_an_ai_call(self):
        seen = []

        def probe(tool):
            seen.append(tool.env.context.get("ai_call"))
            return {}

        tool = self.env.ref("ai_tool.current_date")
        with patch.object(type(tool), "_ai_get_date", probe):
            tool._execute_tool()
        self.assertEqual(seen, [True])
        self.assertFalse(self.env.context.get("ai_call"))

    def test_record_of_a_tool_runs_in_an_ai_call(self):
        seen = []

        def probe(tool, message=None, record=None, **kwargs):
            seen.append(record.env.context.get("ai_call"))
            return {}

        tool = self.env.ref("ai_tool.post_message")
        with patch.object(type(tool), "_ai_post_message", probe):
            tool._execute_tool(message="x", record=self.partner)
        self.assertEqual(seen, [True])
        self.assertFalse(self.partner.env.context.get("ai_call"))

    def test_definition_is_made_in_an_ai_call(self):
        seen = []
        tool = self.env.ref("ai_tool.current_date")

        def schema(tool):
            seen.append(tool.env.context.get("ai_call"))
            return {"input": {}, "output": {}}

        function = type(tool)._ai_get_date
        with patch.object(function, "_ai_tool", schema):
            tool._get_tool_definition()
        self.assertEqual(seen, [True])

    @users("ai_context_user")
    def test_restricted_user_keeps_the_refusal(self):
        """Test with the lowest rights: the refusal is an AccessError."""
        env = self.env(context=dict(self.env.context, ai_call=True))
        with (
            self._restricting(set(env.user._get_group_ids())),
            self.assertRaises(AccessError),
        ):
            env["res.users"].check_access("write")

    def test_ormcache_keyed_by_user_does_not_read_the_groups(self):
        """A cache keyed by the user alone that reads the groups of the user would
        serve one answer to the person and to an AI call. Fail on a new one, so it
        gets its own key. The one of the access domains is keyed by the access
        context, where ``ai_tool`` adds the key of an AI call."""
        keyed_by_user = []
        for model in self.env.registry.values():
            for name in dir(model):
                method = getattr(model, name, None)
                cache = getattr(method, "__cache__", None)
                if cache is None:
                    continue
                key = " ".join(cache.args)
                if "uid" not in key or "group" in key or "context" in key:
                    continue
                try:
                    source = inspect.getsource(cache.method)
                except (OSError, TypeError):
                    continue
                if "_get_group_ids" in source or "all_group_ids" in source:
                    keyed_by_user.append(f"{model._name}.{name}")
        self.assertEqual(sorted(set(keyed_by_user)), [])
