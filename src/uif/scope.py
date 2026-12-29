"""Conservative scope and acceptance parsing for the supported source lane."""

import re

from .engine import Hold, require
from .worker import safe_path

_DENIED = re.compile(
    r"\b(?:on hold|hold off|paused?|defer(?:red)?|embargo|blocked until|"
    r"(?:draft|prepare|write|make|propose|outline) (?:a |an |the )?(?:plan|proposal)\b|"
    r"without (?:making (?:any )?(?:changes?|edits?)|modifying|changing|implementing|editing)|"
    r"not (?:yet )?(?:authori[sz]ed|approved|permitted|ready) (?:to|for)|"
    r"(?:implementation|execution|coding|delivery) (?:authority|permission):? (?:none|no|denied|withheld)|"
    r"wait (?:for|until)|pending approval|awaiting (?:approval|permission)|"
    r"(?:do not|don't|must not|never) (?:yet )?(?:start|proceed|implement|execute|"
    r"change|edit|modify|publish|push|merge|commit|ship|write|work on|"
    r"make (?:any )?(?:changes|edits)|take (?:any )?action)|"
    r"(?:no|without) (?:push(?:es|ing)?|pr[s]?|pull requests?|merg(?:e|es|ing)|publication|commits?|publishing)|"
    r"(?:local|offline|draft|proposal|advisory|evaluation)[ -]only|"
    r"no (?:implementation|automation|coding|changes?|edits?|writes?|code changes?|permission|authority)|"
    r"(?:implementation|execution|changes?|edits?|publication) (?:is |are )?(?:not (?:permitted|authori[sz]ed|approved)|forbidden)|"
    r"(?:analysis|planning|plan|triage|discussion|report|research|investigation|review|read)[ -]only|"
    r"only (?:analyse|analyze|investigate|discuss|review|plan|report))\b|"
    r"^(?:please )?(?:hold|stop|holds?: (?!none\b))\b|\b(?:hold|stop) (?:this|all|work|implementation|delivery|until)\b",
    re.IGNORECASE | re.MULTILINE,
)
_EXTERNAL = re.compile(
    r"\b(?:deploy|install|restart|activate|go live|roll ?out|upgrade|provision|"
    r"upload|announce|post to|publish (?:to|on) (?!github\b)|"
    r"release (?:a |the |this |to |on |v?\d)|running service|live site|website|"
    r"(?:installation|deployment|activation|rollout) (?:on|in|at|of|to|required|target|must)|"
    r"(?:required?|requires|verify|verified|confirm) (?:the )?(?:installation|deployment|activation|rollout)|"
    r"(?:installed|running|deployed) (?:to|at|in|on)|publish (?:a |the )?(?:package|release|site|artifact)|"
    r"(?:and|then|please|also) (?:send|e-?mail|notify|message|post)|"
    r"send (?:a |an |the )?(?:e-?mail|message|report|notification)|"
    r"(?:via|by|over|to|through|on|in|into) (?:e-?mail|slack|teams|discord|telegram)|"
    r"notify (?:the |our )?(?:team|owner|customer|users?|me)|"
    r"e-?mail (?:the|a|an|this|it|me|us|our|to|results?|summary|report))\b|"
    r"\S+@\S+\.\w+|^(?:please )?e-?mail\b|"
    r"^(?:deployment|delivery|publication)? ?destination:\s*(?!github\b|source\b|repository\b|develop\b)\S",
    re.IGNORECASE | re.MULTILINE,
)


# Keep acceptance and edit scope orthogonal. A delivery restriction must never
# disappear when a scoped prohibition on editing other files is interpreted.
_OTHER_FILES = re.compile(
    r"\b(?:"
    r"(?:do not|don't|must not|never|without) (?:edit\w*|modif\w*|chang\w*|touch\w*) "
    r"(?:any )?(?:other files|other paths|anything else)|"
    r"(?:make )?no (?:other (?:changes|edits)|(?:changes|edits) (?:to|outside) "
    r"(?:any )?(?:other files|other paths|anything else))"
    r")\b",
    re.IGNORECASE,
)
_NEGATIVE_EXTERNAL = re.compile(
    r"no (?:installation|deployment|activation|rollout) "
    r"(?:(?:is|will be) )?(?:required|needed|necessary|requested)",
    re.IGNORECASE,
)
_REFERENCE = re.compile(
    r"\b(?:as (?:an? )?(?:example|reference|guide)|for (?:reference|context|details)|"
    r"reference(?:d)? (?:only|files?)|read[ -]only|refer to|consult|based on|"
    r"(?:see|leave|keep|preserve)(?=\s)|unchanged|unmodified|untouched|"
    r"except|excluding|but not|other than|"
    r"(?:do not|don\x27t|must not|never|without) (?:edit\w*|modif\w*|chang\w*|touch\w*))\b",
    re.IGNORECASE,
)
_AUTHORITY = re.compile(
    r"\b(?:approv\w*|confirm\w*|authori[sz]\w*|consent|permission|sign[ -]?off|"
    r"go[ -]?ahead|green light|(?:human|manual|legal|owner|external) review)\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"\b(?:once|after|when|until|unless|if|pending|subject to|before|await\w*|"
    r"requir\w*|mandator\w*|must|only)\b",
    re.IGNORECASE,
)
_EXCLUSIVE_CONDITION = re.compile(
    r"\bonly (?:(?:proceed|start|continue|merge|publish|implement|deliver) )?"
    r"(?:after|before|if|once|when|unless|subject to)\b",
    re.IGNORECASE,
)
_ROUTINE_CHECK = re.compile(
    r"(?:after|if|once|when) (?:the )?(?:trusted |required )?"
    r"(?:ci|checks?|tests?) (?:pass(?:es)?|succeeds?|(?:is|are) green)\s*$",
    re.IGNORECASE,
)
_DELIVERY_RESTRICTION = re.compile(
    r"\b(?:"
    r"(?:do not|don't|must not|never) (?:open|create|submit|raise|file) "
    r"(?:(?:a|an|the|any) )?(?:draft )?(?:pr|pull request)s?|"
    r"(?:no|without) (?:remote (?:changes|writes|effects)|merg\w*)|"
    r"(?:branch|pr|pull request|commit|patch)[ -]only|draft (?:pr|pull request)"
    r")\b",
    re.IGNORECASE,
)
_EXTERNAL_REQUIREMENT = re.compile(
    r"\b(?:installation|deployment|activation|rollout)\b(?:\s+\w+){0,8}\s+"
    r"(?:requir\w*|mandator\w*|necessar\w*)\b",
    re.IGNORECASE,
)
_DELIVERY_TARGET = re.compile(
    r"\b(?:merge|push|integrate|promote)\b[^.;!?]*?\b(?:to|into|onto)\s+"
    r"(?:(?:the )?branch )?(?P<target>[\w./-]+)",
    re.IGNORECASE,
)
_DESTINATION = re.compile(
    r"^(?:(?:deployment|delivery|publication) )?destination:\s*(.*)$", re.IGNORECASE
)
_SOURCE_DESTINATION = re.compile(
    r"(?:github|source|repository|develop)(?:\s+(?:source|repository|develop))?",
    re.IGNORECASE,
)
_PATH_DECLARATION = re.compile(
    r"^(?:(?:requested|allowed|target|tracked|new)\s+)*(?:files?|paths?)\s*:",
    re.IGNORECASE,
)
_EXCLUSIVE_EDIT = re.compile(
    r"\bonly (?:edit|modify|change|touch|create|update|fix|write)\b", re.IGNORECASE
)
_CREATION = re.compile(r"\b(?:create|add|new|introduce|write)\b", re.IGNORECASE)
_SCOPE_JOIN = re.compile(
    r"\s+\b(?:and|then)\s+(?=(?:only\s+)?(?:create|add|introduce|write|"
    r"edit|update|modify|change|fix|see|leave|keep|preserve|do not)\b)",
    re.IGNORECASE,
)
_CLAUSE_SPLIT = re.compile(
    r"[.!?](?=\s|$)|;|\n[ \t]*\n|"
    r"\n(?=[ \t]*(?:[-#>*]+[ \t]+|[A-Za-z][\w -]{0,40}:))"
)
_REPOSITORY = re.compile(
    r"(?i)\brepository:\s*[\w.-]+/[\w.-]+|"
    r"https?://github\.com/[\w.-]+/[\w.-]+(?=\s|$)|"
    r"(?<![\w./-])maldous/uif(?![\w./-])"
)


def _clauses(text):
    cleaned = text.replace("’", "'").replace("**", "").replace("`", "")
    cleaned = re.sub(r"(?im)^\s*holds?:[ \t]*(?:none|no|n/a)\.?[ \t]*$", "", cleaned)
    for clause in _CLAUSE_SPLIT.split(cleaned):
        flattened = " ".join(clause.split()).lstrip("-#>* ").strip()
        if flattened:
            yield flattened


def _path_tokens(clause):
    clause = _REPOSITORY.sub("", clause)
    for token in re.findall(r"""[^\s,;:"'`()<>\[\]]+""", clause):
        token = token.rstrip(".!?")
        if token.casefold() in {"readme", "readme.md"}:
            yield "README.md"
            continue
        if token in {"and/or", "I/O", "CI/CD", "e.g", "i.e", "n/a", "N/A"}:
            continue
        if (
            "/" in token
            or "\\" in token
            or token in {"Makefile", "Dockerfile", "LICENSE", "CHANGELOG"}
            or re.search(r"\.[a-zA-Z][\w-]*$", token)
        ):
            yield token


def _named_paths(clauses):
    named = set()
    creatable = set()
    narrow = False
    for clause in clauses:
        if _OTHER_FILES.search(clause) or _EXCLUSIVE_EDIT.search(clause):
            narrow = True
        for part in _SCOPE_JOIN.split(_OTHER_FILES.sub("", clause)):
            paths = set(_path_tokens(part))
            require(paths or not _PATH_DECLARATION.match(part))
            if paths:
                # Names in references and exclusions are never editable. Hold
                # the request rather than silently dropping ambiguous intent.
                require(not _REFERENCE.search(part))
                require(all(safe_path(path) for path in paths))
                named.update(paths)
                if _CREATION.search(part):
                    creatable.update(paths)
    require(named or not narrow)
    return named, creatable


def _scope(work, files, text):
    named, creatable = _named_paths(_clauses(text))
    if not named:
        return {path for path in files if safe_path(path)}
    for path in named - set(files):
        require(path in creatable)
        require((work / path).parent.is_dir() and not (work / path).exists())
    return named


def _external(clause):
    if _NEGATIVE_EXTERNAL.fullmatch(clause):
        return False
    declared = _DESTINATION.fullmatch(clause)
    if declared:
        return not _SOURCE_DESTINATION.fullmatch(declared.group(1))
    targets = _DELIVERY_TARGET.finditer(clause)
    return bool(
        _EXTERNAL.search(clause) or _EXTERNAL_REQUIREMENT.search(clause)
    ) or any(match["target"].rstrip(".").lower() != "develop" for match in targets)


def request_hold(text):
    """Block unsafe edit scopes and delivery beyond the authority of this lane."""
    clauses = tuple(_clauses(text))
    for clause in clauses:
        instruction = _OTHER_FILES.sub("", clause)
        if (
            _DENIED.search(instruction)
            or (_AUTHORITY.search(instruction) and _CONDITION.search(instruction))
            or (
                _EXCLUSIVE_CONDITION.search(instruction)
                and not _ROUTINE_CHECK.search(instruction)
            )
            or _DELIVERY_RESTRICTION.search(instruction)
            or _external(instruction)
        ):
            return True
    try:
        named, _ = _named_paths(clauses)
    except Hold:
        return True
    return contract("", named) == "mixed"


def contract(text, changed):
    if any(_external(clause) for clause in _clauses(text)):
        return "external"
    service = False
    instructions = False
    for path in changed:
        service |= path.startswith("src/uif/")
        instructions |= path == "AGENTS.md" or path.startswith(
            ("docs/agents/", ".agents/")
        )
    if service and instructions:
        return "mixed"
    if service:
        return "service"
    if instructions:
        return "instructions"
    return "source"
