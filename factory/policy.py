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

# Per-task spend cap the build station will enforce, so a runaway loop
# cannot eat the month's budget.
TASK_TOKEN_BUDGET = 200_000
TASK_MAX_ITERATIONS = 30


def merge_policy(task: dict) -> str:
    """'auto' merges on green tests; 'review' waits for the owner."""
    if set(task.get("risk_flags", [])) & RISK_FLAGS.keys():
        return "review"
    if task.get("estimated_changed_lines", 0) > MAX_CHANGED_LINES:
        return "review"
    return "auto"
