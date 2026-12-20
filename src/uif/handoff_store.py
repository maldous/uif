class Hold(ValueError):
    """A bounded refusal; callers retain original operation identity."""


def require(condition, reason):
    if not condition:
        raise Hold(reason)
