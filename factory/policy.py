"""Factory rules. The code enforces these; the model only proposes."""

# Every task becomes one small PR.
MAX_CHANGED_LINES = 200

# Anything touching these waits for the owner, even with green tests.
RISK_FLAGS = {
    "auth": "login, permissions, access control",
    "secrets": "API keys, tokens, credentials, env secrets",
    "payments": "billing, purchases, money movement",
    "data_deletion": "deletes or migrates stored data",
    "new_dependency": "adds a third-party package or service",
    "infra": "CI, deploy, cloud resources, anything that can cost money",
    "external_side_effects": "sends email/messages or posts to outside services",
}

# Hard spend cap per task, enforced by the platform on the build agent's
# session (US cents, as a string), so a runaway loop cannot eat the month.
TASK_BUDGET_CENTS = "500"  # $5.00
# How many grade-and-revise rounds the build agent gets per task (max 20).
TASK_MAX_ITERATIONS = 5
# How many times the build station tries a task before marking it failed.
TASK_MAX_ATTEMPTS = 2


def merge_policy(task: dict) -> str:
    """'auto' merges on green tests; 'review' waits for the owner."""
    if set(task.get("risk_flags", [])) & RISK_FLAGS.keys():
        return "review"
    if task.get("estimated_changed_lines", 0) > MAX_CHANGED_LINES:
        return "review"
    return "auto"
