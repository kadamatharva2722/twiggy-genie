from app.errors import ErrorCode

# Helpful recovery hints paired with canonical error codes for MCP clients.
ERROR_HINTS: dict[ErrorCode, str] = {
    ErrorCode.ALLERGEN_BLOCKED: (
        "Choose a different dish without blocked allergens. Call get_menu to see safe dishes."
    ),
    ErrorCode.DIET_BLOCKED: (
        "Choose a dish that matches the user's diet (and tighter constraints). Call get_menu for safe options."
    ),
    ErrorCode.RESTAURANT_CLOSED: (
        "This restaurant is closed and cannot take orders. Search for an open restaurant instead."
    ),
    ErrorCode.OUT_OF_CITY: (
        "You can only order from restaurants in the user's profile city. Call search_restaurants."
    ),
    ErrorCode.BUDGET_EXCEEDED: (
        "Reduce quantities, choose cheaper dishes, or ask the user before changing the budget limit."
    ),
    ErrorCode.CART_CONFLICT: (
        "Your cart holds items from another restaurant. Ask the user, then pass replace_cart=true to switch."
    ),
    ErrorCode.CONFIRMATION_INVALID: (
        "Call preview_order again to get a fresh confirmation_id, show the preview, and get the user's yes."
    ),
    ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED: (
        "This order exceeds the high-value threshold (Rs 2000). The confirmation_id was NOT consumed. "
        "Ask the user for a second explicit yes, then retry place_order with confirm_high_value=true."
    ),
    ErrorCode.NOT_FOUND: (
        "Verify the exact ID using search_restaurants, get_menu, or track_order."
    ),
    ErrorCode.CANCEL_NOT_ALLOWED: (
        "Orders can only be cancelled while PLACED or ACCEPTED."
    ),
    ErrorCode.INVALID_INPUT: (
        "Check argument names and strict types (integer quantities/budgets, boolean flags). No unknown fields."
    ),
    ErrorCode.UNAUTHENTICATED: (
        "Provide a valid, unexpired 'mcp' or 'eval' bearer token in the Authorization header."
    ),
    ErrorCode.RATE_LIMITED: (
        "Wait briefly and retry the request."
    ),
    ErrorCode.INTERNAL_ERROR: (
        "An unexpected error occurred on the server. Please retry."
    ),
}


def hint_for_error(code: ErrorCode) -> str:
    return ERROR_HINTS.get(code, "Review the error message and adjust the tool call.")
