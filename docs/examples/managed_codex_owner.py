"""Owner-filled source for the immutable managed Codex archive member."""

from .stock_codex import StockCodexBinding, StockCodexRoute


# Fill from the existing protected Foo profile before independent review.
AUTH_SCOPE_ID = None
MODEL = None
CHATGPT_USER_ID = None
PLAN_TYPE = 'pro'
SOCKET_PATH = None
INCLUDED_ONLY = False


def build_binding(*, path, unit, stage):
    return StockCodexBinding(
        auth_scope_id=AUTH_SCOPE_ID,
        route=StockCodexRoute(model=MODEL, user_id=CHATGPT_USER_ID, plan_type=PLAN_TYPE),
        socket_path=SOCKET_PATH,
        included_only=INCLUDED_ONLY,
    )
