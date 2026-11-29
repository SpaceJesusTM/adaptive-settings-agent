"""Catalogue-backed path for unambiguous setting commands and targeted recovery."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..catalog.schema import Setting

from ..domain.cross_game import PERSONAL_TRANSFER_IDS, keybind_problem
from ..domain.db import loads
from ..domain.profile import ProfileService
from ..domain.values import ValueError_, availability_problem, display_value, normalize_value, values_equal
from .explain import named_controls
from .objective import SETTING_ALIASES, protected_setting_ids, protected_setting_spans
from .schemas import AssistantDraft, DraftExplanation, DraftRecommendation

_ALIASES = SETTING_ALIASES
_COMMAND = re.compile(r"^(?:set|change|adjust|switch|put|display|show)\s+(.+?)\s+(?:to|at|as)\s+(.+)$", re.I)
_BIND = re.compile(r"^(?:bind|rebind|map|assign)\s+(.+)$", re.I)
_BIND_PAIR = re.compile(r"^(.+?)\s+(?:to|on)\s+(?:the\s+)?(\S+?)(?:\s+key)?$", re.I)
_BARE_PAIR = re.compile(r"^(.+?)\s+(?:to\s+|at\s+|as\s+|=\s*)?([#\w.+-]+(?:\s*%)?)$", re.I)
_COLOR_NAMES = {"white": "#FFFFFF", "red": "#FF0000", "green": "#00FF00", "blue": "#0000FF", "yellow": "#FFFF00",
                "cyan": "#00FFFF", "magenta": "#FF00FF", "pink": "#FF69B4", "purple": "#800080", "orange": "#FFA500"}
_TOGGLE = re.compile(r"^(enable|disable|turn on|turn off)\s+(.+)$", re.I)
_TOGGLE_TRAILING = re.compile(r"^(?:turn|switch) (.+?) (on|off)$", re.I)
_RESTORE_REFERENCE = (
    r"(?:i\s+(?:changed|touched|edited|adjusted|modified)\s+(?:it|them|that)"
    r"|i\s+(?:did|made|started|began)\s+(?:those|these|the|that|my)\s+(?:[\w-]+\s+){0,2}(?:edits?|changes?|tasks?|steps?)"
    r"|(?:those|these|the|that|my|all\s+(?:of\s+)?(?:those|the|my))\s+(?:[\w-]+\s+){0,2}"
    r"(?:edits?|changes?|adjustments?|tasks?|steps?))"
)
_RESTORE = re.compile(
    r"^(?:restore|revert|reset|return|set|put)\s+(?:the |my )?(.+?)\s+(?:back\s+)?to\s+"
    r"(?:its previous value"
    rf"|(?:what it was|where it was|its (?:value|level)|the (?:value|level) it had)\s+(?:(?:immediately|just|right)\s+)?before"
    rf"(?:\s+{_RESTORE_REFERENCE})?)$", re.I,
)
_RESTORE_PASSIVE = re.compile(
    r"^(?:the |my )?(.+?)\s+(?:should|must|needs? to|has to)\s+(?:go|be (?:put|set|restored|returned))\s+back\s+to\s+"
    r"(?:what(?:ever)? it was|where it was|its (?:previous )?(?:value|level))"
    rf"(?:\s+(?:(?:immediately|just|right)\s+)?before(?:\s+{_RESTORE_REFERENCE})?)?$", re.I,
)
_RESTORE_INFORMAL = re.compile(
    r"^put\s+(.+?)\s+back\s+(?:to its previous value|where it was before(?: i touched it| those (?:edits|changes))?)$",
    re.I,
)
_RESTORE_CUE = re.compile(
    r"\b(?:restore|revert|undo|roll ?back|go(?:es)? back|(?:put|set|change|bring|turn|switch|move)\b.{0,40}?\bback"
    r"|back to (?:the |my |its |how it was|what it was)|(?:old|previous|original|earlier|prior)\s+(?:\w+\s+){0,2}?(?:value|level|setting|volume))\b",
    re.I,
)
_UNDO_LAST = re.compile(r"^undo\s+(?:my |the )?(?:last|latest|most recent)\s+(.+?)\s+(?:change|edit)$", re.I)
# The user means one step back, not the start of a copied task-boundary group.
_LAST_CHANGE = re.compile(
    r"\b(?:undo\s+(?:my |the )?(?:last|latest|most recent)|(?:last|latest|most recent)\s+(?:[\w-]+\s+)?(?:change|edit))\b",
    re.I,
)
_TEMPORAL = r"(?:tonight|today|this (?:session|evening|match|game)|now|right now)"
_TEMPORAL_PREFIX = re.compile(rf"^(?:just\s+)?(?:for\s+)?{_TEMPORAL}(?:\s+only)?$", re.I)
_TEMPORAL_SUFFIX = re.compile(rf"\s+(?:just\s+)?(?:for\s+)?{_TEMPORAL}(?:\s+only)?$", re.I)
_PREFIX = re.compile(r"^(?:(?:and|but|then|also|please)\s+|(?:could|can|would) you\s+)+", re.I)
_PRESERVE_REST = re.compile(
    r"(?:keep(?:ing)?|leav(?:e|ing)|preserv(?:e|ing))\s+(?:everything else|anything else|the rest|all other settings|any other settings"
    r"|(?:the|my|your|all (?:of )?(?:the|my|your)) other (?:settings|edits?|changes?)"
    r"|the rest of (?:your|my|the) (?:configuration|config|settings|setup))"
    r"(?:\s+(?:unchanged|alone|in place|as (?:it is|they are)|exactly as (?:it is|they are)|the same))?"
    r"|(?:(?:and|but)\s+)?(?:nothing else|no other changes)|(?:and|but)\s+nothing more"
    r"|(?:(?:don['’]t|do not|never)\s+(?:touch|change|adjust|modify)|without\s+(?:changing|touching|adjusting|modifying))\s+"
    r"(?:anything else|everything else|the rest|any other settings|all other settings)",
    re.I,
)
_CLAUSE_START = (
    r"set|change|adjust|switch|put|display|show|enable|disable|turn|restore|revert|reset|bind|rebind"
    r"|keep|leave|preserve|don['’]t|do not|explain|tell me|let me know|remember"
)
_SPLIT = re.compile(
    rf"[;!?\n]+|(?<!\w)\(\d+\)\s*|\.(?=\s|$)|,(?=\s|$)|"
    rf"\s+(?:and|but|then)\s+(?=(?:(?:and|then|please)\s+)*(?:{_CLAUSE_START})\b)"
    r"|\s+while\s+(?=(?:keeping|leaving|preserving)\b)", re.I,
)
_VALUE_CONTRAST = re.compile(r"\s+(?:rather than|instead of)\s+.+$", re.I)
_EXTRA_REQUEST = re.compile(r"\b(?:and|then|but|also)\s+\w+\s+\w+", re.I)
_STATUS_REQUEST = re.compile(
    r"(?:let me know|tell me) which (?:ones|settings|controls) are (?:already )?set"
    r" and which (?:ones )?(?:still )?need to be set"
    r"|(?:let me know|tell me) when (?:all (?:four|three|two|\d+|of them)|they|it|everything|these|those)(?: \w+)?"
    r" (?:are|is) (?:complete|done|finished|set)", re.I,
)
# Task boilerplate around a list of literal changes adds no instruction of its own.
_PREAMBLE = re.compile(r"(?:please\s+)?(?:make|apply|do) (?:the following|these|this|the)(?: \w+)? changes?(?: for me)?", re.I)
_ON_WORDS = re.compile(r"\b(?:turn(?:ed)?\s+(?:\w+\s+){0,3}?on|switch(?:ed)?\s+on|enabled?|on)\b", re.I)
_OFF_WORDS = re.compile(r"\b(?:turn(?:ed)?\s+(?:\w+\s+){0,3}?off|switch(?:ed)?\s+off|disabled?|off)\b", re.I)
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


def _named_setting_ids(store, game: str, text: str) -> set[str]:
    aliases = {sid for alias, sid in _ALIASES[game].items() if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text, re.I)}
    return aliases | {s.id for s in named_controls(store, game, text)}


def exact_alias_ids(game: str, text: str) -> set[str]:
    return {
        sid for alias, sid in _ALIASES[game].items()
        if alias != "volume" and re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text, re.I)
    }


def _setting_history(store, conn, game: str, setting) -> list[dict]:
    """Return recorded player and assistant changes to one setting in this session, oldest first."""
    return [dict(row) for row in conn.execute(
        "SELECT e.batch_id, e.old_value_json, e.new_value_json, b.undone_by_batch_id FROM change_events e "
        "JOIN change_batches b ON b.id = e.batch_id "
        "WHERE e.game = ? AND e.setting_id = ? AND b.session_id = ? "
        "AND b.source NOT IN ('reset', 'system', 'study_fixture') "
        "ORDER BY b.created_at, b.rowid, e.rowid",
        (game, setting.id, store.session(conn)["sessionId"]),
    )]


def _task_boundary_batches(conn) -> set[str]:
    row = conn.execute("SELECT value FROM meta WHERE key = 'study_task_boundary'").fetchone()
    return set(loads(row["value"]).get("batchIds", [])) if row else set()


def _previous_value(store, conn, game: str, setting, current, message: str = ""):
    """Resolve a restore target and say which recorded change it refers to.

    A study workspace may carry a copied group of changes from the preceding task. A restore that does not ask
    for only the last change refers to that whole group, so the target is the value before its first change.
    """
    history = _setting_history(store, conn, game, setting)
    group = [e for e in history if e["batch_id"] in _task_boundary_batches(conn)]
    if group and not _LAST_CHANGE.search(message):
        chain = [loads(group[0]["old_value_json"]), *(loads(e["new_value_json"]) for e in group)]
        steps = " → ".join(display_value(setting, value) for value in chain)
        note = (f"{setting.exactLabel} was {display_value(setting, chain[0])} before the previous task's changes ({steps})."
                if len(group) > 1 else "")
        return chain[0], "This restores the value from before the previous task's changes.", note
    live = [e for e in history if e["undone_by_batch_id"] is None]
    if live and values_equal(loads(live[-1]["new_value_json"]), current):
        note = (f"Before the previous task's changes it was {display_value(setting, loads(group[0]['old_value_json']))}."
                if len(group) > 1 else "")
        return loads(live[-1]["old_value_json"]), "This restores the value immediately before the last recorded change.", note
    return None, "", ""


def preservation_clause(text: str) -> bool:
    return bool(_PRESERVE_REST.fullmatch(_PREFIX.sub("", text.strip(" .,!"))))


def preserves_other_settings(message: str) -> bool:
    return any(preservation_clause(part) for part in _SPLIT.split(message))


def exact_actions(store, game: str, message: str) -> tuple[list[ExactAction], list[str]]:
    """Return catalogue-grounded commands and clauses that still need interpretation."""
    actions = []
    unresolved = []
    clauses = [_PREFIX.sub("", part.strip(" ,:")).strip(" :") for part in _SPLIT.split(message.strip())]
    reports_status = any(_STATUS_REQUEST.fullmatch(clause) for clause in clauses)
    desired_values = False
    for clause in clauses:
        if (
            not clause or clause.lower() in {"and", "then", "and then", "please", "thanks", "thank you"}
            or preservation_clause(clause) or _TEMPORAL_PREFIX.fullmatch(clause) or _STATUS_REQUEST.fullmatch(clause)
            or _PREAMBLE.fullmatch(clause)
        ):
            desired_values = False
            continue
        clause = _TEMPORAL_SUFFIX.sub("", clause)
        if reports_status and (desire := _DESIRE.match(clause)):
            desired_values = True
            clause = clause[desire.end():]
        if bind := _BIND.fullmatch(clause):
            # "Bind Duck to C and Player Ping to Z" lists several keys after one verb.
            for item in re.split(r"\s*,\s*|\s+and\s+", bind[1]):
                pair = _BIND_PAIR.fullmatch(item.strip())
                control = exact_setting(store, game, pair[1]) if pair else None
                if control is not None and control.controlType == "keybind":
                    key = pair[2].upper() if len(pair[2]) == 1 else pair[2]
                    actions.append(ExactAction(control.id, key))
                else:
                    unresolved.append(item)
            continue
        restore = (_RESTORE.fullmatch(clause) or _RESTORE_PASSIVE.fullmatch(clause)
                   or _RESTORE_INFORMAL.fullmatch(clause) or _UNDO_LAST.fullmatch(clause))
        command = _COMMAND.fullmatch(clause)
        toggle = _TOGGLE.fullmatch(clause)
        trailing = _TOGGLE_TRAILING.fullmatch(clause)
        term = restore[1] if restore else command[1] if command else toggle[2] if toggle else trailing[1] if trailing else ""
        setting = exact_setting(store, game, term) if term else None
        if (setting is None and not command and _RESTORE_CUE.search(clause) and not re.search(r"\d", clause)
                and not re.search(r"\b(?:on|off)$", clause, re.I)):
            # "Go back to the old volume", "put the volume back": one named control and no literal value.
            named = _named_setting_ids(store, game, clause)
            if len(named) == 1:
                actions.append(ExactAction(named.pop(), "", "restore"))
                continue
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
    if actions and unresolved:
        # Within a list of commands, "Master Volume 70%" or "crosshair cyan" is a terse literal assignment.
        still = []
        for clause in unresolved:
            action = _bare_assignment(store, game, clause)
            if action is None:
                still.append(clause)
            else:
                actions.append(action)
        unresolved = still
    return actions, unresolved


def _bare_assignment(store, game: str, clause: str) -> ExactAction | None:
    pair = _BARE_PAIR.fullmatch(clause.strip())
    if pair is None:
        return None
    for term in (pair[1], f"{pair[1]} color"):
        setting = exact_setting(store, game, term)
        if setting is not None:
            action = ExactAction(setting.id, pair[2])
            try:
                _literal_value(setting, action)
            except ValueError_:
                return None
            return action
    return None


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
    if setting.controlType == "color":
        raw = _COLOR_NAMES.get(raw.strip().lower(), raw)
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
        on, off = _ON_WORDS.search(clause), _OFF_WORDS.search(clause)
        if not options and bool(on) != bool(off):
            # "Turn on the rotating radar" names no option label, but it selects the unique on/off option.
            try:
                toggled = _literal_value(setting, ExactAction(setting.id, "turn on" if on else "turn off", "toggle"))
            except ValueError_:
                return ""
            options = [o.label for o in setting.validOptions or [] if values_equal(o.value, toggled)]
    if len(options) != 1:
        return ""
    toggle = re.fullmatch(r"(?:turn(?:ed)?\s+)?(on|off)|(enable|disable)d?", raw.strip(), re.I)
    try:
        target = _literal_value(setting, ExactAction(
            setting.id, f"turn {'on' if (toggle[1] or toggle[2]).lower() in ('on', 'enable') else 'off'}", "toggle",
        ) if toggle else ExactAction(setting.id, raw))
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
    targets_out = []
    explicit_keybinds = []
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
        # Requested keys are checked against each other as well as the committed bindings.
        requested_keys = {}
        for sid, commands in requested.items():
            control = store.registry.setting(game, sid)
            if control is not None and control.controlType == "keybind" and commands[0].operation == "set":
                try:
                    requested_keys[sid] = _literal_value(control, commands[0])
                except ValueError_:
                    pass
        for setting_id, commands in requested.items():
            setting = store.require_setting(game, setting_id)
            current = values.get(setting_id)
            restore = commands[0].operation == "restore"
            try:
                if len({c.operation == "restore" for c in commands}) > 1:
                    raise ValueError_(f"Which instruction should I follow for {setting.exactLabel}? You requested both a restore and a new value.")
                if restore:
                    value, restore_why, restore_note = _previous_value(store, conn, game, setting, current, message)
                    if restore_note:
                        manual_steps.append(restore_note)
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
            targets_out.append({"settingId": setting.id, "value": value})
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
            elif setting.controlType == "keybind" and setting.id in PERSONAL_TRANSFER_IDS and (
                collision := keybind_problem(store, game, setting.id, value, {**values, **requested_keys})
            ):
                guidance = f"{setting.exactLabel}: {collision}"
                questions.append(guidance)
            elif setting.controlType == "keybind" and setting.id in PERSONAL_TRANSFER_IDS and setting_id not in pending:
                recs.append(DraftRecommendation(
                    setting_id=setting.id, proposed_value=str(value), confidence="high",
                    why_for_goal="You requested this exact key binding.",
                ))
                explicit_keybinds.append(setting.id)
                continue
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
                    why_for_goal=restore_why if restore else "You requested this exact setting value.",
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
    draft = AssistantDraft(
        intent="recommend" if recs else "clarify" if questions else "navigate",
        reply=" ".join(manual_steps),
        recommendations=recs,
        explanations=explanations,
        clarifying_question=" ".join(questions) if questions else None,
        navigate_to=explanations[0].setting_id if explanations else next(iter(requested)),
    )
    draft._exact_targets = targets_out
    draft._explicit_keybinds = explicit_keybinds
    return draft


_STATUS_FOLLOWUP = re.compile(
    r"\b(?:done|left|remaining|complete[d]?|finished|applied|outstanding|missing|pending|worked|took effect"
    r"|still (?:need|to do|to be)|need(?:s)? to be (?:set|done)|set (?:now|yet|correctly))\b", re.I,
)
_REFERS_BACK = re.compile(
    r"\b(?:those|these|them|they|it|everything|the rest|all (?:four|three|two|\d+|of them)"
    r"|the (?:four|three|two|\d+|(?:(?:requested|staged|proposed|previous) )?(?:changes|settings|items|ones))"
    r"|my (?:changes|request))\b", re.I,
)


def task_status_draft(store, game: str, message: str) -> AssistantDraft | None:
    """Answer "which of those are done?" from committed values and live drafts, not from an earlier reply."""
    if len(message) > 240 or not (_STATUS_FOLLOWUP.search(message) and _REFERS_BACK.search(message)):
        return None
    if exact_actions(store, game, message)[0]:
        return None
    conn = store.connect()
    try:
        session_id = store.session(conn)["sessionId"]
        targets = next((
            loads(row["result_json"])["exactTargets"] for row in conn.execute(
                "SELECT result_json FROM agent_runs WHERE game = ? AND session_id = ? AND result_json IS NOT NULL "
                "ORDER BY started_at DESC, rowid DESC LIMIT 20", (game, session_id))
            if (loads(row["result_json"]) or {}).get("exactTargets")
        ), None)
        if not targets:
            return None
        values = store.flat_values(conn, game)
        pending: dict[str, list] = {}
        for row in conn.execute(
            "SELECT i.setting_id, COALESCE(i.edited_value_json, i.proposed_value_json) AS target "
            "FROM proposal_items i JOIN proposals p ON p.id = i.proposal_id "
            "WHERE p.game = ? AND p.status = 'pending' AND i.status = 'pending'", (game,),
        ):
            pending.setdefault(row["setting_id"], []).append(loads(row["target"]))
    finally:
        conn.close()
    done, waiting, todo = [], [], []
    for target in targets:
        setting = store.registry.setting(game, target["settingId"])
        if setting is None:
            continue
        shown = f"{setting.exactLabel} {display_value(setting, target['value'])}"
        if values_equal(values.get(setting.id), target["value"]):
            done.append(shown)
        elif any(values_equal(v, target["value"]) for v in pending.get(setting.id, [])):
            waiting.append(shown)
        else:
            step = f"open {setting.canonicalPath} and set it to {display_value(setting, target['value'])}"
            if setting.section == "HUD Edge Positions":
                step += ", then select Done"
            elif setting.applyMode == "explicit":
                step += ", then select Apply Changes"
            todo.append(f"{setting.exactLabel} is {display_value(setting, values.get(setting.id))}; {step}")
    parts = [f"Done: {', '.join(done)}." if done else "",
             f"Waiting in Changes until you select Apply: {', '.join(waiting)}." if waiting else "",
             ("Still to do: " + "; ".join(todo) + ".") if todo else "",
             "All requested values are now set." if done and not waiting and not todo else ""]
    return AssistantDraft(intent="explain", reply=" ".join(p for p in parts if p),
                          navigate_to=next((t["settingId"] for t in targets), None))
