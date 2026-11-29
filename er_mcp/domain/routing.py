from .models import Action

ACTION_AGENT = {
    Action.DECOMPOSE_CLAIMS: "Agent04",
    Action.SEARCH_SUPPORT: "Agent02",
    Action.SEARCH_COUNTER: "Agent02",
    Action.VERIFY_EVIDENCE: "Agent04",
    Action.RUN_METHOD_AUDIT: "Agent03",
    Action.AUDIT_DATASET: "Agent05",
    Action.RESOLVE_CONFLICT: "Agent06",
    Action.FINAL_SYNTHESIS: "Agent07",
}
