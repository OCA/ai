from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    # Add your migration code here
    env.ref("ai_tool.ai_menu_root").write(
        {
            "parent_id": False,
        }
    )
