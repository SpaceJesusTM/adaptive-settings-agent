"""Catalogue-backed path for unambiguous setting commands and targeted recovery."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..catalog.schema import Setting

from ..domain.db import loads
from ..domain.profile import ProfileService
from ..domain.values import ValueError_, availability_problem, display_value, normalize_value, values_equal
from .objective import SETTING_ALIASES, protected_setting_ids, protected_setting_spans
from .schemas import AssistantDraft, DraftExplanation, DraftRecommendation

_ALIASES = SETTING_ALIASES
_COMMAND = re.compile(r"^(?:set|change|adjust|switch|put|display|show)\s+(.+?)\s+(?:to|at|as)\s+(.+)$", re.I)
_TOGGLE = re.compile(r"^(enable|disable|turn on|turn off)\s+(.+)$", re.I)
_TOGGLE_TRAILING = re.compile(r"^(?:turn|switch) (.+?) (on|off)$", re.I)
_RESTORE = re.compile(
    r"^(?:restore|revert|reset)\s+(?:the |my )?(.+?)\s+to\s+(?:what it was before|its previous value)"
    r"(?:\s+(?:those|the|that|my)\s+(?:edits?|changes?))?$", re.I,
)
_RESTORE_INFORMAL = re.compile(
    r"^put\s+(.+?)\s+back\s+(?:to its previous value|where it was before(?: i touched it| those (?:edits|changes))?)$",
    re.I,
)
_TEMPORAL = r"(?:tonight|today|this (?:session|evening|match|game)|now|right now)"
_TEMPORAL_PREFIX = re.compile(rf"^(?:just\s+)?(?:for\s+)?{_TEMPORAL}(?:\s+only)?$", re.I)
_TEMPORAL_SUFFIX = re.compile(rf"\s+(?:just\s+)?(?:for\s+)?{_TEMPORAL}(?:\s+only)?$", re.I)
_PREFIX = re.compile(r"^(?:(?:and|but|then|also|please)\s+|(?:could|can|would) you\s+)+", re.I)
_PRESERVE_REST = re.compile(
    r"(?:keep|leave|preserve)\s+(?:everything else|anything else|the rest|all other settings|any other settings|the other (?:edits?|changes?))"
    r"(?:\s+(?:unchanged|alone|as (?:it is|they are)|exactly as (?:it is|they are)|the same))?"
    r"|(?:(?:don['’]t|do not|never)\s+(?:touch|change|adjust|modify)|without\s+(?:changing|touching|adjusting|modifying))\s+"
    r"(?:anything else|everything else|the rest|any other settings|all other settings)",
    re.I,
)
_CLAUSE_START = (
    r"set|change|adjust|switch|put|display|show|enable|disable|turn|restore|revert|reset"
    r"|keep|leave|preserve|don['’]t|do not|explain|tell me|let me know|remember"
)
_SPLIT = re.compile(
    rf"[;!?\n]+|(?<!\w)\(\d+\)\s*|\.(?=\s|$)|,(?=\s|$)|"
    rf"\s+(?:and|but|then)\s+(?=(?:(?:and|then|please)\s+)*(?:{_CLAUSE_START})\b)", re.I,
)
_VALUE_CONTRAST = re.compile(r"\s+(?:rather than|instead of)\s+.+$", re.I)
_EXTRA_REQUEST = re.compile(r"\b(?:and|then|but|also)\s+\w+\s+\w+", re.I)
_STATUS_REQUEST = re.compile(
    r"(?:let me know|tell me) which (?:ones|settings|controls) are (?:already )?set"
    r" and which (?:ones )?(?:still )?need to be set", re.I,
)
_DESIRE = re.compile(r"^i\s*(?:['’]d like|would like|want)\s+", re.I)
_ASSIGNMENT = re.compile(r"^(.+?)\s+(?:at|to|as|should be|on)\s+(.+)$", re.I)
_BARE_TOGGLE = re.compile(r"^(.+?)\s+(on|off)$", re.I)


@dataclass(frozen=True)
class ExactAction:
    setting_id: str
    value: str = ""
    operation: str = "set"


def exact_setting(store, game: str, term: str):
    name = re.sub(r"^(?:the|my)\s+|\s+settings?$", "", term.strip().lower())
    alias = _ALIASES[game].get(name)
    if alias:
        return store.registry.setting(game, alias)
    matches = [s for s in store.registry.settings(game) if name in (s.exactLabel.lower(), s.id)]
    return matches[0] if len(matches) == 1 else None


def exact_alias_ids(game: str, text: str) -> set[str]:
    return {
        sid for alias, sid in _ALIASES[game].items()
        if alias != "volume" and re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text, re.I)
    }


def _previous_value(store, conn, game: str, setting, current):
    row = conn.execute(
        "SELECT e.old_value_json, e.new_value_json FROM change_events e "
        "JOIN change_batches b ON b.id = e.batch_id "
        "WHERE e.game = ? AND e.setting_id = ? AND b.session_id = ? "
        "AND b.source NOT IN ('reset', 'system', 'study_fixture') AND b.undone_by_batch_id IS NULL "
        "ORDER BY b.created_at DESC, b.rowid DESC, e.rowid DESC LIMIT 1",
        (game, setting.id, store.session(conn)["sessionId"]),
    ).fetchone()
    return loads(row["old_value_json"]) if row and values_equal(loads(row["new_value_json"]), current) else None


def preservation_clause(text: str) -> bool:
    return bool(_PRESERVE_REST.fullmatch(_PREFIX.sub("", text.strip(" .,!"))))


def preserves_other_settings(message: str) -> bool:
    return any(preservation_clause(part) for part in _SPLIT.split(message))


def exact_actions(store, game: str, message: str) -> tuple[list[ExactAction], list[str]]:
    """Return catalogue-grounded commands and clauses that still need interpretation."""
    actions = []
    unresolved = []
    clauses = [_PREFIX.sub("", part.strip(" ,")).strip() for part in _SPLIT.split(message.strip())]
    reports_status = any(_STATUS_REQUEST.fullmatch(clause) for clause in clauses)
    desired_values = False
    for clause in clauses:
        if (
            not clause or clause.lower() in {"and", "then", "and then", "please", "thanks", "thank you"}
            or preservation_clause(clause) or _TEMPORAL_PREFIX.fullmatch(clause) or _STATUS_REQUEST.fullmatch(clause)
        ):
            desired_values = False
            continue
        clause = _TEMPORAL_SUFFIX.sub("", clause)
        if reports_status and (desire := _DESIRE.match(clause)):
            desired_values = True
            clause = clause[desire.end():]
        restore = _RESTORE.fullmatch(clause) or _RESTORE_INFORMAL.fullmatch(clause)
        command = _COMMAND.fullmatch(clause)
        toggle = _TOGGLE.fullmatch(clause)
        trailing = _TOGGLE_TRAILING.fullmatch(clause)
        term = restore[1] if restore else command[1] if command else toggle[2] if toggle else trailing[1] if trailing else ""
        setting = exact_setting(store, game, term) if term else None
        if desired_values and setting is None:
            for item in re.split(r"\s+and\s+", clause, flags=re.I):
                literal = _ASSIGNMENT.fullmatch(item)
                pair = literal or _BARE_TOGGLE.fullmatch(item)
                control = exact_setting(store, game, pair[1]) if pair else None
                if control:
                    action = ExactAction(control.id, pair[2] if literal else f"turn {pair[2].lower()}",
                                         "set" if literal else "toggle")
                    try:
                        _literal_value(control, action)
                    except ValueError_:
                        pass
                    else:
                        actions.append(action)
                        continue
                unresolved.append(item)
            continue
        if setting is None:
            # Consume only recognized named-exclusion spans; any leftover text forces interpretation.
            spans = protected_setting_spans(store, game, clause)
            if spans:
                chunks = []
                pos = 0
                for start, end, _ in spans:
                    chunks.append(clause[pos:start])
                    pos = end
                chunks.append(clause[pos:])
                remainder = _PREFIX.sub("", " ".join(chunks).strip(" ,;.")).strip()
                if remainder and remainder.lower() not in {"and", "then", "but", "also", "please"}:
                    unresolved.append(remainder)
            else:
                unresolved.append(clause)
            continue
        raw = command[2] if command else toggle[1].lower() if toggle else f"turn {trailing[2].lower()}" if trailing else ""
        if command and (contrast := _VALUE_CONTRAST.search(raw)):
            if re.search(r"[,;]|\b(?:and|then|but)\b", contrast[0], re.I):
                unresolved.append(clause)
                continue
            raw = raw[:contrast.start()]
        if command and (_EXTRA_REQUEST.search(raw) or len(raw) > 80):
            unresolved.append(clause)
            continue
        actions.append(ExactAction(setting.id, raw, "restore" if restore else "toggle" if toggle or trailing else "set"))
    return actions, unresolved


def exact_draft(store, game: str, message: str, *, allow_partial: bool = False) -> AssistantDraft | None:
    actions, unresolved = exact_actions(store, game, message)
    if not actions or (unresolved and not allow_partial):
        return None
    draft = resolve_exact_actions(store, game, message, actions)
    if unresolved:
        unknown = " ".join(f"“{clause}”" for clause in unresolved)
        draft.reply = f"Offline rules could only identify the catalogue commands below. I could not interpret {unknown}. {draft.reply}"
    return draft


def _literal_value(setting: Setting, action: ExactAction):
    raw = action.value
    if action.operation == "toggle":
        labels = {"on", "enabled", "yes"} if raw in ("enable", "turn on") else {"off", "disabled", "no"}
        opts = [o for o in (setting.validOptions or []) if o.label.lower() in labels]
        if len(opts) != 1:
            raise ValueError_(f"Which option should I use for {setting.exactLabel}?")
        raw = opts[0].value
    raw = re.sub(r"(?<=\d)\s+percent$", "%", raw, flags=re.I)
    raw = re.sub(r"(?<=\d)\s+%$", "%", raw)
    if raw.endswith("%") and setting.controlType == "slider" and setting.max == 1 and setting.display != "percent":
        if setting.unit != "%" and re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)%", raw):
            raw = str(float(raw[:-1]) / 100)
    if setting.id == "val.general.rotate" and raw.lower() in {"rotating", "rotate with me"}:
        raw = "rotate"
    return normalize_value(setting, raw, strict=True)


def equivalent_value_quote(setting: Setting, clause: str, raw: str) -> str:
    """Allow model-normalized values only when a unique literal in the clause has that value."""
    if setting.controlType == "slider":
        options = re.findall(
            r"(?<![\w.+-])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:\s*(?:%|percent\b))?(?!\w|\.\d|\s*(?:%|percent\b))",
            clause, re.I,
        )
    else:
        options = [
            option.label for option in setting.validOptions or []
            if re.search(rf"(?<!\w){re.escape(option.label)}(?!\w)", clause, re.I)
        ]
    if len(options) != 1:
        return ""
    try:
        target = _literal_value(setting, ExactAction(setting.id, raw))
        actual = _literal_value(setting, ExactAction(setting.id, options[0]))
    except ValueError_:
        return ""
    return options[0] if values_equal(target, actual) else ""


def resolve_exact_actions(
    store, game: str, message: str, actions: list[ExactAction], *, extra_protected: set[str] | None = None,
) -> AssistantDraft:
    """Use live catalogue, committed values and history to resolve explicit operations."""
    requested: dict[str, list[ExactAction]] = {}
    for action in actions:
        requested.setdefault(action.setting_id, []).append(action)
    recs = []
    explanations = []
    manual_steps = []
    reports_status = bool(_STATUS_REQUEST.search(message))
    conn = store.connect()
    try:
        values = store.flat_values(conn, game)
        pending: dict[str, list] = {}
        for row in conn.execute(
            "SELECT i.setting_id, COALESCE(i.edited_value_json, i.proposed_value_json) AS target "
            "FROM proposal_items i JOIN proposals p ON p.id = i.proposal_id "
            "WHERE p.game = ? AND p.status = 'pending' AND i.status = 'pending'", (game,),
        ):
            pending.setdefault(row["setting_id"], []).append(loads(row["target"]))
        hardware = store.hardware(conn)
        locked = set(store.locks(conn, game))
        turn_protected = protected_setting_ids(store, game, message) | (extra_protected or set())
        saved_protected = ProfileService(store).objective_protections(conn, game)
        questions = []
        for setting_id, commands in requested.items():
            setting = store.require_setting(game, setting_id)
            current = values.get(setting_id)
            restore = commands[0].operation == "restore"
            try:
                if len({c.operation == "restore" for c in commands}) > 1:
                    raise ValueError_(f"Which instruction should I follow for {setting.exactLabel}? You requested both a restore and a new value.")
                if restore:
                    value = _previous_value(store, conn, game, setting, current)
                    if value is None:
                        raise ValueError_(f"I could not verify an earlier value for {setting.exactLabel}.")
                    value = normalize_value(setting, value, strict=True)
                else:
                    targets = [_literal_value(setting, action) for action in commands]
                    value = targets[0]
                    if any(not values_equal(value, target) for target in targets[1:]):
                        raise ValueError_(f"Which value should I use for {setting.exactLabel}? You requested different values.")
            except ValueError_ as exc:
                guidance = str(exc)
                questions.append(guidance)
                manual_steps.append(guidance)
                explanations.append(DraftExplanation(setting_id=setting.id, explanation=guidance))
                continue
            shown = display_value(setting, value)
            problem = availability_problem(store.registry, setting, {**values, setting.id: value}, hardware)
            if values_equal(current, value):
                guidance = f"{setting.exactLabel} is already {shown}."
            elif setting.id in turn_protected:
                guidance = f"Should I change {setting.exactLabel} or keep it unchanged? Your request both changes it and asks to keep it protected."
                questions.append(guidance)
            elif setting.id in saved_protected:
                guidance = f"{setting.exactLabel} is protected by your instructions to keep it unchanged."
            elif setting.id in locked:
                guidance = f"{setting.exactLabel} is locked for assistant changes."
            elif problem:
                guidance = f"{setting.exactLabel} is unavailable. {problem}"
            elif not setting.aiProposable or setting.controlType in ("keybind", "preset", "color"):
                guidance = f"Open {setting.canonicalPath} and set {setting.exactLabel} to {shown}."
                if setting.section == "HUD Edge Positions":
                    guidance += " Select Done in HUD Edge Positions."
                elif setting.applyMode == "explicit":
                    guidance += " Select Apply Changes in the Video menu."
            elif setting_id in pending:
                if any(values_equal(target, value) for target in pending[setting_id]):
                    guidance = f"{setting.exactLabel} is already pending at {shown} in Changes."
                else:
                    guidance = f"{setting.exactLabel} has a different pending value. Edit its draft in Changes to {shown}."
            else:
                recs.append(DraftRecommendation(
                    setting_id=setting.id, proposed_value=str(value), confidence="high",
                    why_for_goal="This restores the value immediately before the last recorded change." if restore else
                    "You requested this exact setting value.",
                ))
                if reports_status:
                    manual_steps.append(f"Prepared {setting.exactLabel} at {shown} for review in Changes.")
                continue
            manual_steps.append(guidance)
            explanations.append(DraftExplanation(setting_id=setting.id, explanation=guidance))
    finally:
        conn.close()

    if recs:
        manual_steps.insert(0, "Check the requested values in Changes before applying.")
    return AssistantDraft(
        intent="recommend" if recs else "clarify" if questions else "navigate",
        reply=" ".join(manual_steps),
        recommendations=recs,
        explanations=explanations,
        clarifying_question=" ".join(questions) if questions else None,
        navigate_to=explanations[0].setting_id if explanations else next(iter(requested)),
    )
